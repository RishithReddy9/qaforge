"""Connections page and test drive, against fake Jira/Confluence/TestRail/GitHub servers running on localhost."""
from __future__ import annotations

import base64
import json
import socket
import threading
import time

import pytest
import uvicorn
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from app.connections import store, testdrive
from app.core.config import connections_file, settings
from app.main import app

client = TestClient(app)


def _serve(fake: FastAPI) -> tuple[str, uvicorn.Server]:
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
    server = uvicorn.Server(uvicorn.Config(fake, host="127.0.0.1", port=port, log_level="error"))
    threading.Thread(target=server.run, daemon=True).start()
    for _ in range(60):
        if server.started:
            break
        time.sleep(0.1)
    return f"http://127.0.0.1:{port}", server


def fake_atlassian() -> FastAPI:
    f = FastAPI()
    f.state.issues = {}
    f.state.n = 0

    @f.get("/rest/api/2/myself")
    def me():
        return {"displayName": "Demo Tester"}

    @f.get("/rest/api/3/project/search")
    def projects():
        return {"values": [{"key": "PAY", "name": "Payments", "projectTypeKey": "software"}, {"key": "OPS", "name": "Ops"}], "isLast": True}

    @f.get("/wiki/api/v2/spaces")
    def spaces():
        return {"results": [{"key": "QA", "name": "QA space", "type": "global", "status": "current"}], "_links": {}}

    @f.get("/rest/api/2/issue/createmeta/{key}/issuetypes")
    def types(key: str):
        return {"issueTypes": [{"name": "Story"}, {"name": "Bug"}]}

    @f.post("/rest/api/2/search/jql")
    def search(body: dict):
        return {"issues": [{"key": k, "fields": {"summary": v}} for k, v in f.state.issues.items()]}

    @f.post("/rest/api/2/issue")
    def create(body: dict):
        f.state.n += 1
        key = f"PAY-{100 + f.state.n}"
        f.state.issues[key] = body["fields"]["summary"]
        return {"key": key}

    @f.post("/rest/api/2/issue/{key}/comment")
    def comment(key: str, body: dict):
        return {"id": "1"}

    @f.get("/index.php")
    def testrail(request: Request):
        return {"projects": [{"id": 1, "name": "ShopPay", "is_completed": False}, {"id": 2, "name": "Old", "is_completed": True}]}
    return f


def fake_github() -> FastAPI:
    f = FastAPI()
    f.state.commits = 0
    f.state.dispatched = 0
    f.state.tree = {}

    @f.get("/user/repos")
    def repos():
        return [{"full_name": "me/shop-tests", "private": True, "default_branch": "main", "permissions": {"push": True}}]

    @f.get("/repos/me/shop-tests")
    def repo():
        return {"full_name": "me/shop-tests", "default_branch": "main", "permissions": {"push": True}}

    @f.get("/repos/me/shop-tests/git/trees/main")
    def tree():
        return {"tree": [{"path": p, "type": "blob", "sha": s} for p, s in f.state.tree.items()]}

    @f.get("/repos/me/shop-tests/git/ref/heads/main")
    def ref():
        return {"object": {"sha": "h" * 40}}

    @f.get("/repos/me/shop-tests/git/commits/{sha}")
    def commit_get(sha: str):
        return {"tree": {"sha": "t" * 40}}

    @f.post("/repos/me/shop-tests/git/blobs")
    def blob(body: dict):
        import hashlib
        data = base64.b64decode(body["content"])
        return {"sha": hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()}

    @f.post("/repos/me/shop-tests/git/trees")
    def trees(body: dict):
        for e in body["tree"]:
            f.state.tree[e["path"]] = e["sha"]
        return {"sha": "n" * 40}

    @f.post("/repos/me/shop-tests/git/commits")
    def commits(body: dict):
        f.state.commits += 1
        return {"sha": "c" * 40}

    @f.patch("/repos/me/shop-tests/git/refs/heads/main")
    def update_ref(body: dict):
        return {}

    @f.get("/repos/me/shop-tests/actions/workflows")
    def workflows():
        return {"workflows": [{"name": "ui-tests", "path": ".github/workflows/ui-tests.yml", "state": "active"}]}

    @f.get("/repos/me/shop-tests/branches")
    def branches():
        return [{"name": "main"}]

    @f.post("/repos/me/shop-tests/actions/workflows/ui-tests.yml/dispatches")
    def dispatch(body: dict):
        f.state.dispatched += 1
        return {}
    return f


@pytest.fixture(scope="module")
def servers():
    atl, s1 = _serve(fake_atlassian())
    gh, s2 = _serve(fake_github())
    yield atl, gh, s1.config.app, s2.config.app
    s1.should_exit = s2.should_exit = True


@pytest.fixture(autouse=True)
def _clean():
    yield
    f = connections_file()
    if f.exists():
        f.unlink()
    import os
    for k in list(store.ALL_KEYS):
        os.environ.pop(k, None)             # not monkeypatch: it would "restore" the values this test saved
    store.apply_live()


def test_secrets_are_write_only_and_saved_values_apply_live():
    r = client.put("/api/connections", json={"values": {"ATLASSIAN_MODE": "cloud", "ATLASSIAN_SITE_URL": "https://t.atlassian.net/",
                                                          "ATLASSIAN_EMAIL": "a@b.c", "ATLASSIAN_API_TOKEN": "TOPSECRET", "JIRA_PROJECT_KEY": "pay"}})
    assert r.status_code == 200
    st = client.get("/api/connections").json()
    assert "TOPSECRET" not in json.dumps(st)
    assert st["jira"]["ATLASSIAN_API_TOKEN"] == {"kind": "secret", "set": True, "source": "saved"}
    assert st["jira"]["ATLASSIAN_SITE_URL"]["value"] == "https://t.atlassian.net"       # trailing slash removed
    assert st["jira"]["JIRA_PROJECT_KEY"]["value"] == "PAY"
    assert settings.atlassian_mode == "cloud"
    assert "TOPSECRET" in connections_file().read_text()                                # on the server only
    client.put("/api/connections", json={"values": {"ATLASSIAN_API_TOKEN": ""}})        # blank = keep
    assert client.get("/api/connections").json()["jira"]["ATLASSIAN_API_TOKEN"]["set"]
    client.put("/api/connections", json={"values": {"ATLASSIAN_API_TOKEN": "__clear__"}})
    assert not client.get("/api/connections").json()["jira"]["ATLASSIAN_API_TOKEN"]["set"]


def test_validation_rejects_bad_values():
    assert client.put("/api/connections", json={"values": {"CI_MODE": "bogus"}}).status_code == 422
    assert client.put("/api/connections", json={"values": {"GITHUB_REPO": "not a repo"}}).status_code == 422
    assert client.put("/api/connections", json={"values": {"NOT_A_KEY": "x"}}).status_code == 422
    assert client.put("/api/connections", json={"values": {"ATLASSIAN_SITE_URL": "ftp://x"}}).status_code == 422


def test_discovery_lists_projects_spaces_testrail_and_github(servers):
    atl, gh, *_ = servers
    jira = {"ATLASSIAN_SITE_URL": atl, "ATLASSIAN_EMAIL": "a@b.c", "ATLASSIAN_API_TOKEN": "t"}
    assert [p["key"] for p in client.post("/api/connections/discover/jira_projects", json={"values": jira}).json()] == ["PAY", "OPS"]
    assert client.post("/api/connections/discover/confluence_spaces", json={"values": jira}).json()[0]["key"] == "QA"
    tr = client.post("/api/connections/discover/testrail_projects", json={"values": {"TESTRAIL_URL": atl, "TESTRAIL_USER": "u", "TESTRAIL_API_KEY": "k"}}).json()
    assert [p["key"] for p in tr] == ["ShopPay"]                                          # completed projects hidden
    import os
    os.environ["GITHUB_API_URL"] = gh
    try:
        g = {"GITHUB_ACTIONS_TOKEN": "tok"}
        assert client.post("/api/connections/discover/github_repos", json={"values": g}).json()[0]["key"] == "me/shop-tests"
        assert client.post("/api/connections/discover/github_workflows", json={"values": g, "repo": "me/shop-tests"}).json()[0]["key"] == "ui-tests.yml"
        assert client.post("/api/connections/test/github", json={"values": {**g, "GITHUB_REPO": "me/shop-tests"}}).json()["ok"]
        bad = client.post("/api/connections/test/github", json={"values": {**g, "GITHUB_REPO": "me/other"}}).json()
        assert "WARNING" in bad["detail"]
    finally:
        os.environ.pop("GITHUB_API_URL", None)
    assert client.post("/api/connections/test/jira", json={"values": jira}).json()["ok"]
    assert not client.post("/api/connections/test/jira", json={"values": {}}).json()["ok"]


def test_metadata_address_is_refused():
    r = client.post("/api/connections/test/jira", json={"values": {"ATLASSIAN_SITE_URL": "http://169.254.169.254", "ATLASSIAN_EMAIL": "a", "ATLASSIAN_API_TOKEN": "b"}}).json()
    assert not r["ok"] and "link-local" in r["detail"]


def test_test_drive_needs_real_connections_and_a_confirmation():
    assert client.get("/api/test-drive/preview/jira").status_code == 409                 # still in demo mode
    assert client.post("/api/test-drive/apply/jira", json={"confirm": False}).status_code == 422


def test_test_drive_creates_tickets_once_and_pushes_code_in_one_commit(servers, monkeypatch):
    atl, gh, atl_app, gh_app = servers
    monkeypatch.setenv("GITHUB_API_URL", gh)
    client.put("/api/connections", json={"values": {
        "ATLASSIAN_MODE": "cloud", "ATLASSIAN_SITE_URL": atl, "ATLASSIAN_EMAIL": "a@b.c", "ATLASSIAN_API_TOKEN": "t",
        "JIRA_PROJECT_KEY": "PAY", "CI_MODE": "github", "GITHUB_REPO": "me/shop-tests", "GITHUB_ACTIONS_TOKEN": "tok"}})
    pv = client.get("/api/test-drive/preview/jira").json()
    assert len(pv["items"]) == 6 and all(i["action"] == "create" for i in pv["items"])
    r1 = client.post("/api/test-drive/apply/jira", json={"confirm": True}).json()
    assert sum(i["status"] == "created" for i in r1["issues"]) == 6
    assert len(atl_app.state.issues) == 6
    r2 = client.post("/api/test-drive/apply/jira", json={"confirm": True}).json()           # idempotent
    assert all(i["status"] == "already existed" for i in r2["issues"]) and len(atl_app.state.issues) == 6

    gp = client.get("/api/test-drive/preview/github").json()
    assert any(i["path"] == ".github/workflows/ui-tests.yml" and i["action"] == "add" for i in gp["items"])
    g1 = client.post("/api/test-drive/apply/github", json={"confirm": True}).json()
    assert g1["commit"] and gh_app.state.commits == 1 and ".github/workflows/ui-tests.yml" in gh_app.state.tree
    g2 = client.post("/api/test-drive/apply/github", json={"confirm": True}).json()           # nothing changed: no new commit
    assert g2["files_changed"] == 0 and gh_app.state.commits == 1

    steps = {s["id"]: s["done"] for s in client.get("/api/test-drive").json()["steps"]}
    assert steps["jira"] and steps["github"] and steps["tickets"] and steps["code"] and not steps["generate"]


def test_changed_selection_restarts_connectors_without_a_restart():
    client.put("/api/connections", json={"values": {"CI_MODE": "github"}})
    assert settings.ci_mode == "github"
    client.post("/api/connections/reset", json={"keys": ["CI_MODE"]})
    assert settings.ci_mode == "mock"
