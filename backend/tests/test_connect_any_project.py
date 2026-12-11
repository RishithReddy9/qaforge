"""A new installation, a project that has nothing to do with payments, everything set from the web without a restart:
it syncs stories, bugs and CI runs, passes the GitHub check, sorts a new failure and files the bug after approval.

The real Jira/Confluence/GitHub connectors run against local fakes; only the model is the test fake."""
import base64
import os
import socket
import subprocess
import sys
import textwrap
import threading
import time
from pathlib import Path

import pytest
import uvicorn

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).parent))

import fake_real_tools as fake  # noqa: E402

WORKFLOW = "on:\n  workflow_dispatch:\n    inputs:\n      tests:\n        type: string\njobs: {}\n"
FAILURE = "AssertionError: assert '14 days' == '21 days' expected"


def issue(key, kind, summary, description):
    return {"key": key, "status": "To Do", "comments": [], "fields": {
        "summary": summary, "description": description, "issuetype": {"name": kind}, "labels": ["library.loans"],
        "priority": {"name": "High"}, "components": []}}


@pytest.fixture()
def systems():
    """A library team's Jira project, Confluence space, GitHub repository and two CI runs."""
    saved = (dict(fake.J), dict(fake.C), dict(fake.GH), dict(fake.BUILDS))
    fake.J.update(seq=2, projects=[{"key": "LIB", "name": "City Library"}], issues={
        "LIB-1": issue("LIB-1", "Story", "Renew a loan", "A member can renew a loan once.\n\nh3. Acceptance criteria\n* AC-1: A renewed loan lasts 21 days."),
        "LIB-2": issue("LIB-2", "Bug", "Renewal ignores holds", "A held book can still be renewed.")})
    fake.J["issues"]["LIB-1"]["fields"].update(assignee={"displayName": "Maya R", "emailAddress": "maya@library.test"}, duedate="2030-01-31")
    fake.C.update(spaces={"LIB": {"id": "200", "key": "LIB"}}, pages={})
    fake.GH.update(files={".github/workflows/ui-tests.yml": base64.b64encode(WORKFLOW.encode()).decode(),
                          "tests/conftest.py": base64.b64encode(b"QUARANTINE = 'quarantine.json'").decode()}, dispatched=0,
                   repos=[{"full_name": "acme/library", "private": True, "default_branch": "main", "permissions": {"push": True}}])
    fake.BUILDS.clear()
    fake.BUILDS.update({1: [fake.case("test_renew_loan", "PASSED")],
                        2: [fake.case("test_renew_loan", "REGRESSION", FAILURE, f"tests/test_loans.py:12: {FAILURE}")]})
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(fake.app, host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    for _ in range(50):
        if server.started:
            break
        time.sleep(0.1)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    for target, before in zip((fake.J, fake.C, fake.GH, fake.BUILDS), saved):
        target.clear()
        target.update(before)


def repository(hub: Path) -> None:
    """The team's repository, as a local bare repository QAForge can clone."""
    def git(cwd, *args):
        subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=T", *args], cwd=cwd, check=True, capture_output=True)
    bare = hub / "acme" / "library.git"
    bare.mkdir(parents=True)
    git(bare, "init", "-q", "--bare", "-b", "main")
    work = hub / "work"
    git(hub, "clone", "-q", str(bare), str(work))
    (work / "app").mkdir()
    (work / "app" / "loans.py").write_text("LOAN_DAYS = 14\n\ndef renew(loan):\n    return LOAN_DAYS\n", encoding="utf-8")
    (work / "qaforge_map.yaml").write_text("modules:\n  library.loans:\n    paths: [app/loans.py]\n    tests: [test_renew_loan]\n", encoding="utf-8")
    git(work, "checkout", "-q", "-B", "main")
    git(work, "add", "-A")
    git(work, "commit", "-qm", "loans")
    git(work, "push", "-q", "-u", "origin", "main")


FLOW = textwrap.dedent("""
    from tests.support import fake_llm; fake_llm.install()
    import os, sys, time
    from fastapi.testclient import TestClient
    from sqlalchemy import select
    from app.main import app
    from app.sync import service as sync
    from app.db.models import Approval, Defect, Failure, WorkflowRun
    from app.db.session import session_scope

    # This test starts triage by hand: the background poller must not get there first.
    sys.modules["app.main"]._ci_poller = lambda: None

    def wait(run_id, *statuses):
        for _ in range(300):
            with session_scope() as s:
                status = s.get(WorkflowRun, run_id).status
            if status in statuses:
                return status
            time.sleep(0.2)
        raise AssertionError(f"run stayed {status}")

    with TestClient(app) as web:
        assert web.get("/api/workspaces").json()["workspaces"] == []
        url = os.environ["FAKE"]
        r = web.put("/api/connections", json={"values": {"ATLASSIAN_SITE_URL": url, "ATLASSIAN_EMAIL": "a@b.c",
                                                         "ATLASSIAN_API_TOKEN": "t", "GITHUB_ACTIONS_TOKEN": "t"}})
        assert r.status_code == 200, r.text
        choices = web.get("/api/workspaces/choices").json()
        assert [p["key"] for p in choices["jira_projects"]] == ["LIB"], choices
        r = web.post("/api/workspaces", json={"jira_project": "LIB", "name": "City Library", "confluence_space": "LIB",
                     "github_repo": "acme/library", "github_workflow": "ui-tests.yml", "github_branch": "main",
                     "app_url": "https://library.example.test", "critical_modules": ["library.loans"]})
        assert r.status_code == 200, r.text
        assert sync.wait_idle("LIB", 180)
        ws = {"X-QAForge-Workspace": "LIB"}
        last = web.get("/api/sync", headers=ws).json()["last"]
        assert last["status"] == "ok", last
        assert [s["title"] for s in web.get("/api/stories", headers=ws).json()] == ["Renew a loan"]
        assert [d["title"] for d in web.get("/api/defects", headers=ws).json()] == ["Renewal ignores holds"]
        assert len(web.get("/api/ci/runs", headers=ws).json()) == 2
        assigned = web.get("/api/stories", headers=ws).json()[0]["assignment"]
        assert assigned["jira_name"] == "Maya R" and assigned["due"] == "2030-01-31", assigned
        print("SYNCED")

        check = web.get("/api/workspaces/LIB/github-check").json()
        assert check and all(c["ok"] for c in check), check
        print("CHECKED")

        r = web.post("/api/ci/triage", json={"ci_run_id": "ui-tests#2", "test": "test_renew_loan"}, headers=ws)
        run_id = r.json()["run_ids"][0]
        assert wait(run_id, "waiting_approval", "failed", "completed") == "waiting_approval"
        with session_scope() as s:
            assert s.scalar(select(Failure.category).where(Failure.workflow_run_id == run_id)) == "product_bug"
            approval = s.scalar(select(Approval.id).where(Approval.run_id == run_id, Approval.status == "pending"))
        print("SORTED")
        r = web.post(f"/api/approvals/{approval}/decide", json={"status": "approved"}, headers=ws)
        assert r.status_code == 200, r.text
        assert wait(run_id, "completed", "failed") == "completed"
        with session_scope() as s:
            filed = [d.external_id for d in s.scalars(select(Defect).where(Defect.project == "LIB", Defect.source == "ai"))]
        assert filed and filed[0].startswith("LIB-"), filed
        print("FILED", filed[0])
    from app.mcp_client.gateway import mcp_gateway
    mcp_gateway.shutdown()
    print("ANY-PROJECT-OK")
""")


def test_a_non_payments_project_works_end_to_end_from_the_web(systems, tmp_path):
    hub = tmp_path / "hub"
    hub.mkdir()
    repository(hub)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ATLASSIAN_", "GITHUB_", "JIRA_", "CONFLUENCE_", "CODE_REPO"))}
    env.update(QAFORGE_DATA_DIR=str(tmp_path / "data"), QAFORGE_SKIP_DOTENV="1", QAFORGE_AUTH="off", PYTHONUTF8="1",
               PYTHONPATH=str(ROOT / "backend"), FAKE=systems, GITHUB_API_URL=systems, GITHUB_CLONE_URL=str(hub), CI_POLL_SECONDS="3600")
    r = subprocess.run([sys.executable, "-c", FLOW], cwd=ROOT / "backend", env=env, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=600)
    assert "ANY-PROJECT-OK" in r.stdout, (r.stdout + "\n" + r.stderr)[-6000:]
    bug = fake.J["issues"][next(k for k in fake.J["issues"] if k not in ("LIB-1", "LIB-2"))]
    assert "library.loans" in bug["fields"]["labels"]            # the module of the failed test, from the repository's map
