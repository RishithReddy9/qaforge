"""code.publish_branch_pr: a real temporary git repo with a bare remote, a fake GitHub API, and the real approval gates."""
from __future__ import annotations

import logging
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
import uvicorn
from fastapi.testclient import TestClient
from sqlalchemy import select

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "mcp-servers"))
sys.path.insert(0, str(Path(__file__).parent))

import code_local  # noqa: E402
import fake_real_tools  # noqa: E402

from app.db.models import Approval, WorkflowRun  # noqa: E402
from app.db.session import session_scope  # noqa: E402
from app.main import app as api_app  # noqa: E402
from app.mcp_client.gateway import mcp_gateway  # noqa: E402
from app.testing import library  # noqa: E402
from app.workflows import automation, engine, story_to_tests, failure_triage  # noqa: E402,F401

TOKEN = "ghp_SECRETTOKEN1234567890abcdef"
SLUG = "demo/shoppay-ui-tests"


def sh(cwd: Path, *args: str) -> str:
    r = subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=T", *args], cwd=cwd, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


@pytest.fixture(scope="module")
def fake_url():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(fake_real_tools.app, host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    for _ in range(50):
        if server.started:
            break
        time.sleep(0.1)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True


@pytest.fixture()
def env(tmp_path, fake_url, monkeypatch):
    remote = tmp_path / "remote" / "demo" / "shoppay-ui-tests.git"      # path contains owner/name, like a GitHub URL does
    remote.mkdir(parents=True)
    sh(remote, "init", "-q", "--bare", "-b", "main")
    work = tmp_path / "work"
    sh(tmp_path, "clone", "-q", str(remote), str(work))
    (work / "tests").mkdir()
    (work / "tests" / "test_a.py").write_text("def test_a():\n    pass\n")
    sh(work, "checkout", "-q", "-b", "main")
    sh(work, "add", "-A"); sh(work, "commit", "-qm", "init"); sh(work, "push", "-q", "-u", "origin", "main")
    monkeypatch.setenv("GITHUB_REPO", SLUG)
    monkeypatch.setenv("GITHUB_BRANCH", "main")               # direct calls: the base a workspace would have saved
    monkeypatch.setenv("GITHUB_ACTIONS_TOKEN", TOKEN)
    monkeypatch.setenv("GITHUB_API_URL", fake_url)
    monkeypatch.setenv("CODE_REPO_PATH", str(work))
    fake_real_tools.PRS.update(list=[], seen_auth=[], fail_create=0)
    return type("E", (), {"work": work, "remote": remote})


def branch(env, name="qaforge/pay-1-tests", path="tests/test_new.py"):
    r = code_local.code_create_branch_with_patch(name, [{"path": path, "content": "def test_new():\n    pass\n"}], "QAForge: tests")
    assert r.get("ok"), r
    return name


def remote_branches(env) -> str:
    return sh(env.remote, "branch", "--list")


# ---------------------------------------------------------------------------------------------------------- the tool
def test_create_branch_supports_utf8_characters(env):
    r = code_local.code_create_branch_with_patch(
        "qaforge/pay-utf8",
        [{"path": "tests/test_currency.py", "content": "# Total: \u20b91,200 — pass\ndef test_rupee():\n    assert '\u20b9' == '\\u20b9'\n"}],
        "QAForge: UTF-8 test",
    )
    assert r.get("ok"), r
    assert "\u20b9" in r["patch"]


def test_push_and_pr_created(env):
    b = branch(env)
    r = code_local.code_publish_branch_pr(b, "QAForge: tests for PAY-1", "body text", "main")
    assert r["ok"] and r["pr_number"] == 1 and r["pr_url"].endswith("/pull/1") and r["pushed"] and not r["existing"], r
    assert "tests/test_new.py" in r["files"]
    assert b in remote_branches(env)                                     # really pushed to the bare remote
    assert fake_real_tools.PRS["list"][0]["base"] == "main" and fake_real_tools.PRS["list"][0]["head"] == b


def test_existing_pr_is_returned_not_duplicated(env):
    b = branch(env)
    first = code_local.code_publish_branch_pr(b, "t", "", "main")
    again = code_local.code_publish_branch_pr(b, "t", "", "main")
    assert again["ok"] and again["existing"] and again["pr_number"] == first["pr_number"]
    assert len(fake_real_tools.PRS["list"]) == 1


def test_refusals_push_nothing(env):
    b = branch(env)
    for args, why in [(("main", "t"), "qaforge/"), (("feature/x", "t"), "qaforge/"), (("qaforge/../main", "t"), "invalid"),
                      (("qaforge/missing", "t"), "does not exist"), ((b, "  "), "title")]:
        r = code_local.code_publish_branch_pr(*args)
        assert not r["ok"] and why in r["error"], (args, r)
    assert remote_branches(env).strip().lstrip("* ") == "main"
    r = code_local.code_publish_branch_pr(b, "t", "", "qaforge/pay-1-tests")
    assert not r["ok"] and "same" in r["error"]
    assert not fake_real_tools.PRS["list"]


def test_workflow_files_are_refused(env):
    b = branch(env, "qaforge/ci-change", ".github/workflows/x.yml")
    r = code_local.code_publish_branch_pr(b, "t", "", "main")
    assert not r["ok"] and ".github/workflows" in r["error"]
    assert "qaforge/ci-change" not in remote_branches(env) and not fake_real_tools.PRS["list"]


def test_wrong_remote_and_missing_config_are_refused(env, monkeypatch):
    b = branch(env)
    monkeypatch.setenv("GITHUB_REPO", "someone/else")
    r = code_local.code_publish_branch_pr(b, "t", "", "main")
    assert not r["ok"] and "not GITHUB_REPO" in r["error"] and b not in remote_branches(env)
    monkeypatch.setenv("GITHUB_REPO", SLUG)
    monkeypatch.delenv("GITHUB_ACTIONS_TOKEN")
    assert "GITHUB_ACTIONS_TOKEN" in code_local.code_publish_branch_pr(b, "t", "", "main")["error"]


def test_token_never_lands_on_disk_or_in_output(env, caplog):
    b = branch(env)
    with caplog.at_level(logging.DEBUG):
        r = code_local.code_publish_branch_pr(b, "t", "", "main")
    assert r["ok"]
    assert TOKEN not in str(r) and TOKEN not in caplog.text
    assert TOKEN not in (env.work / ".git" / "config").read_text()
    assert all(TOKEN not in p.read_text(errors="ignore") for p in (env.work / ".git").rglob("*") if p.is_file() and p.stat().st_size < 1_000_000)
    assert fake_real_tools.PRS["seen_auth"] and all(a == f"Bearer {TOKEN}" for a in fake_real_tools.PRS["seen_auth"])
    # a failure message is scrubbed too
    fake_real_tools.PRS["fail_create"] = 1
    b2 = branch(env, "qaforge/pay-2-tests", "tests/test_two.py")
    bad = code_local.code_publish_branch_pr(b2, "t", "", "main")
    assert not bad["ok"] and "pushed but the pull request could not be created" in bad["error"] and TOKEN not in bad["error"]


def test_scrub_hides_credentials_in_urls(monkeypatch):
    monkeypatch.setenv("GITHUB_ACTIONS_TOKEN", TOKEN)
    assert TOKEN not in code_local._scrub(f"fatal: unable to access 'https://x-access-token:{TOKEN}@github.com/o/r.git/' {TOKEN}")


# ---------------------------------------------------------------------------------------------------- the real gates
from typing import TypedDict  # noqa: E402

from langgraph.graph import END, START, StateGraph  # noqa: E402

from app.workflows import publish  # noqa: E402
from tests.support.workspaces import make_workspace  # noqa: E402


class ProbeState(TypedDict, total=False):
    run_id: str
    project: str
    branch: str
    gate_counts: dict
    pull_request: dict


@engine.register("publish_probe")
def _build_probe():
    """The real publish gate on its own: same gate(), same gateway, same roles, without running a whole LLM workflow."""
    def node(state):
        return publish.publish_pr(state, "automation_engineer", state["branch"], ["tests/test_new.py"], "QAForge: probe",
                                  "probe body", "Push branch and open pull request (probe)")
    g = StateGraph(ProbeState)
    g.add_node("publish", node)
    g.add_edge(START, "publish")
    g.add_edge("publish", END)
    return g


def _pending(run_id):
    with session_scope() as s:
        return [(a.id, a.gate, a.payload) for a in s.scalars(select(Approval).where(Approval.run_id == run_id, Approval.status == "pending"))]


def _result(run_id):
    with session_scope() as s:
        return dict(s.get(WorkflowRun, run_id).result or {})


@pytest.fixture()
def gateway_on_env(env):
    """Calls through the gateway use the workspace's saved settings, so PAY points at the test repository meanwhile."""
    make_workspace("PAY", github_repo=SLUG, github_branch="main", source_path=str(env.work))
    mcp_gateway.reset()            # MCP server processes restart with the test's GITHUB_* variables
    yield
    mcp_gateway.reset()
    make_workspace("PAY")


def probe(env, user="dev1", name="qaforge/probe"):
    b = branch(env, name)
    rid = engine.start("publish_probe", "PAY", name, {"branch": b}, user=user, wait=True)
    return rid, b


def test_approved_gate_pushes_and_opens_pr(env, gateway_on_env):
    rid, b = probe(env)
    (apr, gate, payload), = _pending(rid)
    assert gate == "publish_pr" and payload["branch"] == b and payload["base"] == "main"
    assert payload["files"] and payload["title"] and payload["tools"] == ["code.publish_branch_pr"]
    assert b not in remote_branches(env) and not fake_real_tools.PRS["list"]                 # nothing happens before approval
    engine.resume(rid, apr, {"status": "approved"}, user="lead2", wait=True)
    pr = _result(rid)["pull_request"]
    assert pr["status"] == "opened" and pr["pr_number"] == 1 and pr["pr_url"].endswith("/pull/1")
    assert b in remote_branches(env)
    assert "approval by lead2" in fake_real_tools.PRS["list"][0]["body"]
    with session_scope() as s:                                                                # audited
        from app.db.models import AuditEvent
        acts = [e.action for e in s.scalars(select(AuditEvent).where(AuditEvent.run_id == rid))]
    assert "pr_opened" in acts and "tool_call" in acts


def test_rejected_gate_pushes_nothing_and_gateway_refuses_wrong_approvals(env, gateway_on_env):
    from app.mcp_client.gateway import ApprovalRequired
    rid, b = probe(env)
    (apr, gate, _), = _pending(rid)
    with pytest.raises(ApprovalRequired):                                                    # no approval id
        mcp_gateway.call("automation_engineer", "code.publish_branch_pr", {"branch": b, "title": "t"})
    with pytest.raises(ApprovalRequired):                                                    # still pending: not an approval yet
        mcp_gateway.call("automation_engineer", "code.publish_branch_pr", {"branch": b, "title": "t"}, approval_id=apr)
    engine.resume(rid, apr, {"status": "rejected", "approve": False}, user="lead2", wait=True)
    assert _result(rid)["pull_request"]["status"] == "rejected"
    assert b not in remote_branches(env)
    assert b in sh(env.work, "branch", "--list")                                                                   # the local branch is left alone


def test_automation_approval_does_not_authorise_publishing(env, gateway_on_env):
    """An approval whose payload names only code.create_branch_with_patch cannot be reused to publish."""
    from app.mcp_client.gateway import ApprovalRequired
    b = branch(env)
    with session_scope() as s:
        s.add(Approval(id="apr_probe_automation_0", run_id="none", gate="automation", title="t", status="approved",
                       payload={"tools": ["code.create_branch_with_patch"]}))
    with pytest.raises(ApprovalRequired):
        mcp_gateway.call("automation_engineer", "code.publish_branch_pr", {"branch": b, "title": "t"}, approval_id="apr_probe_automation_0")
    assert not fake_real_tools.PRS["list"] and b not in remote_branches(env)


def test_no_gate_when_github_is_not_configured(env, gateway_on_env, monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS_TOKEN")
    rid, b = probe(env)
    assert not _pending(rid) and _result(rid)["pull_request"]["status"] == "not_configured"
    assert b not in remote_branches(env)


def test_same_person_and_wrong_role_cannot_approve(env, gateway_on_env, monkeypatch):
    from app.governance import roles
    from app.core.config import settings
    monkeypatch.setattr(roles, "role_of", lambda u: {"dev1": "lead", "lead2": "lead"}.get(u, "tester"))
    monkeypatch.setattr(settings, "gov_enforce_roles", True)
    rid, b = probe(env, user="dev1")
    (apr, gate, _), = _pending(rid)
    c = TestClient(api_app)
    same = c.post(f"/api/approvals/{apr}/decide", json={"status": "approved", "user": "dev1"})
    assert same.status_code == 403 and "second person" in same.text
    tester = c.post(f"/api/approvals/{apr}/decide", json={"status": "approved", "user": "tina"})
    assert tester.status_code == 403 and "may not decide 'publish_pr'" in tester.text
    assert not fake_real_tools.PRS["list"] and _pending(rid)                                  # still waiting, nothing pushed
    ok = c.post(f"/api/approvals/{apr}/decide", json={"status": "approved", "user": "lead2"})
    assert ok.status_code == 200
    for _ in range(100):                                    # the API resumes the workflow in the background
        if "pull_request" in _result(rid):
            break
        time.sleep(0.2)
    assert _result(rid)["pull_request"]["status"] == "opened"


def test_failed_push_is_reported_in_the_result(env, gateway_on_env):
    rid, b = probe(env)
    (apr, _, _), = _pending(rid)
    sh(env.work, "remote", "set-url", "origin", "/nonexistent/demo/shoppay-ui-tests.git")
    engine.resume(rid, apr, {"status": "approved"}, user="lead2", wait=True)
    pr = _result(rid)["pull_request"]
    assert pr["status"] == "failed" and "push failed" in pr["error"] and TOKEN not in pr["error"]


@pytest.fixture()
def sample_env(env, tmp_path, gateway_on_env):          # after gateway_on_env, so PAY points at the sample app
    """The bundled sample app (a git repo with test code) cloned next to a bare remote, for the two complete workflows."""
    import shutil
    w = tmp_path / "sample"
    shutil.copytree(ROOT / "sample-app", w, ignore=shutil.ignore_patterns("node_modules", "__pycache__", ".pytest_cache", "reports", ".git"))
    sh(w, "init", "-q", "-b", "sample")                  # the sample app ships inside QAForge's repository, not as its own
    sh(w, "add", "-A"); sh(w, "commit", "-qm", "sample app")
    cur = sh(w, "branch", "--show-current")
    sh(w, "remote", "add", "origin", str(env.remote))
    sh(w, "push", "-q", "origin", f"{cur}:{cur}")
    import os
    os.environ["CODE_REPO_PATH"] = str(w)
    os.environ["GITHUB_BRANCH"] = cur
    make_workspace("PAY", github_repo=SLUG, github_branch=cur, source_path=str(w))
    mcp_gateway.reset()
    yield type("S", (), {"work": w, "remote": env.remote, "base": cur})
    os.environ.pop("GITHUB_BRANCH", None)


def test_heal_workflow_opens_a_pr_after_its_own_approval(sample_env, gateway_on_env):
    rid = engine.start("failure_triage", "PAY", "test_submit_refund_button", {"ci_run_id": "RUN-5521", "test": "test_submit_refund_button"}, user="dev1", wait=True)
    (apr, gate, _), = _pending(rid)
    assert gate == "heal"
    engine.resume(rid, apr, {"status": "approved"}, user="lead2", wait=True)
    (apr, gate, payload), = _pending(rid)
    assert gate == "publish_pr" and payload["branch"].startswith("qaforge/heal-") and payload["base"] == sample_env.base
    assert not fake_real_tools.PRS["list"]
    engine.resume(rid, apr, {"status": "approved"}, user="lead3", wait=True)
    pr = _result(rid)["pull_request"]
    assert pr["status"] == "opened" and payload["branch"] in remote_branches(sample_env)
    assert fake_real_tools.PRS["list"][0]["base"] == sample_env.base


def test_publish_then_automate_opens_a_pr_and_the_cases_show_as_automated(sample_env, gateway_on_env):
    rid = engine.start("story_to_tests", "PAY", "PAY-450", {"story_key": "PAY-450"}, user="dev1", wait=True)
    for _ in range(6):
        pend = _pending(rid)
        if not pend:
            break
        (apr, gate, payload), = pend
        if gate == "clarify":
            engine.resume(rid, apr, {"status": "answered", "answers": [{"id": q["id"], "answer": "ok"} for q in payload["questions"]]}, wait=True)
        else:
            engine.resume(rid, apr, {"status": "approved", "decisions": [], "default": "approve"}, wait=True)
    assert not _pending(rid) and "automation" not in _result(rid)          # publishing never starts automation by itself

    mine = automation.candidates("PAY", "PAY-450")
    assert mine and all(c["automation"] == "manual" for c in mine)
    from app.agents.ops_agents import AutomationEngineer
    from app.workspaces import context as wsx
    with wsx.use("PAY"):                                     # the repository is read through the workspace's tools
        targets = AutomationEngineer("PAY").targets()       # test types and frameworks detected in the repository
    assert targets, "the sample app's tests must be detected"
    target = next(t["id"] for t in targets if t["kind"] == "browser")   # the fake model writes Playwright tests
    with wsx.use("PAY"):                                     # as the API does: inside the person's workspace
        run, n = automation.begin("PAY", "PAY-450", "dev1", wait=True, target_id=target)
    (apr, gate, payload), = _pending(run)
    assert gate == "automation" and payload["covers"] and n == len(payload["covers"])
    waiting = {c["id"]: c["automation"] for c in library.cases("PAY")}
    assert {waiting[x] for x in payload["covers"]} == {"awaiting_approval"}
    with pytest.raises(library.LibraryError, match="already in progress"), wsx.use("PAY"):
        automation.begin("PAY", "PAY-450", "dev1", target_id=target)

    engine.resume(run, apr, {"status": "approved"}, user="lead1", wait=True)
    done = {c["id"]: c for c in library.cases("PAY")}
    # "automated" only once the tests are merged and have passed in CI: an approved branch is not that yet
    assert all(done[x]["automation"] == "manual" for x in payload["covers"])

    (apr, gate, publish), = _pending(run)
    assert gate == "publish_pr" and publish["branch"].startswith("qaforge/pay-450-tests-") and publish["files"]   # one branch per run
    engine.resume(run, apr, {"status": "approved"}, user="lead2", wait=True)
    res = _result(run)
    assert res["automation"]["branch"] == publish["branch"]
    assert res["pull_request"]["status"] == "opened" and res["pull_request"]["pr_url"].endswith("/pull/1"), res


def test_policy_keeps_publishing_behind_approval():
    from app.mcp_client.gateway import needs_approval, registry
    from app.governance.policy import policy
    assert needs_approval("code.publish_branch_pr")
    assert "code.publish_branch_pr" not in registry().get("auto_allowed_writes", [])
    r = policy()["roles"]
    assert "publish_pr" in r["four_eyes_gates"] and r["gate_permissions"]["publish_pr"] == ["lead", "admin"]
    assert "code.publish_branch_pr" in policy()["approvals"]["must_require_approval"]
