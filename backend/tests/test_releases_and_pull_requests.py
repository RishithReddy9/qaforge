"""RG4: a release-level view over test cycles. C6: pull requests are checked automatically; nothing is posted to GitHub."""
import subprocess

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from app.db.models import CycleCase, GateRun, PullRequestCheck, TestCase, TestCycle
from app.db.session import session_scope
from app.main import app
from app.mcp_client.gateway import mcp_gateway
from app.services import my_work, pr_checks
from app.testing import cycles
from tests.support import workspace

WS = {"X-QAForge-Workspace": "LIB"}


def git(repo, *args):
    return subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=T", "-c", "commit.gpgsign=false", *args],
                          cwd=repo, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture()
def lib(library_ws):
    yield library_ws
    with session_scope() as s:
        for model, col in ((PullRequestCheck, PullRequestCheck.project), (GateRun, GateRun.project), (TestCase, TestCase.project),
                           (TestCycle, TestCycle.project)):
            s.execute(delete(model).where(col == "LIB"))
        s.execute(delete(CycleCase))


@pytest.fixture()
def github(lib, monkeypatch):
    """A repository with one branch, and a GitHub that lists it as pull request #7."""
    git(lib, "init", "-q", "-b", "main")
    (lib / "loans.py").write_text("DAYS = 14\n", encoding="utf-8")
    git(lib, "add", "-A")
    git(lib, "commit", "-qm", "first")
    git(lib, "checkout", "-q", "-b", "renewals")
    (lib / "loans.py").write_text("DAYS = 21\n", encoding="utf-8")
    git(lib, "commit", "-qam", "LIB-1 longer renewals")
    git(lib, "checkout", "-q", "main")
    workspace.ensure("LIB", source_path=str(lib))
    state = {"commit": git(lib, "rev-parse", "renewals"), "ci": None, "open": True}
    calls = []

    def call(actor, tool, args=None, **kw):
        calls.append(tool)
        if tool == "code.list_pull_requests":
            return {"pulls": [{"number": 7, "title": "LIB-1 renewals", "ref": "renewals", "base": "main", "commit": state["commit"], "fork": False},
                              {"number": 8, "title": "from a fork", "ref": "x", "base": "main", "commit": "f" * 40, "fork": True}] if state["open"] else []}
        if tool == "ci.get_commit_results":
            return {"results": state["ci"]}
        raise AssertionError(f"unexpected tool: {tool}")

    monkeypatch.setattr(mcp_gateway, "call", call)
    return lib, state, calls


def items():
    return [i for i in my_work.items("LIB", "anyone") if i["kind"] == "pull_request"]


def test_a_new_pull_request_is_checked_once_and_again_when_something_changes(github):
    lib, state, calls = github
    assert pr_checks.check("LIB") == [7]
    (item,) = items()
    assert item["title"].startswith("Pull request #7") and "warning" in item["title"] and item["href"].startswith("/release-gate?check=")
    assert pr_checks.check("LIB") == []                                        # nothing new
    state["ci"] = {"test_x": "passed"}
    assert pr_checks.check("LIB") == [7]                                       # CI finished
    assert pr_checks.check("LIB") == []
    git(lib, "checkout", "-q", "renewals")
    (lib / "loans.py").write_text("DAYS = 28\n", encoding="utf-8")
    git(lib, "commit", "-qam", "more")
    state["commit"] = git(lib, "rev-parse", "HEAD")
    git(lib, "checkout", "-q", "main")
    assert pr_checks.check("LIB") == [7]                                       # new commits
    assert set(calls) == {"code.list_pull_requests", "ci.get_commit_results"}   # reads only: nothing goes to GitHub
    assert git(lib, "branch", "--show-current") == "main"
    state["open"] = False
    pr_checks.check("LIB")
    assert items() == []


def test_the_ci_result_of_the_pull_request_is_used(github):
    _, state, _ = github
    state["ci"] = {"test_x": "failed"}
    pr_checks.check("LIB")
    run = TestClient(app).get(items()[0]["href"].replace("/release-gate?check=", "/api/gate/runs/"), headers=WS).json()
    checks = {e["id"]: e for e in run["assessment"]["evidence"]}
    assert checks["ci"]["ok"] and "test_x" in checks["other_tests"]["items"] and run["pr"] == "7"


def test_a_release_gathers_its_cycles(lib):
    with session_scope() as s:
        for n in (1, 2):
            s.add(TestCase(id=f"tc_rel{n}", project="LIB", case_key=f"TC-{n}", external_id=f"C6000{n}", title=f"case {n}", status="published", priority="P1"))
    first = cycles.create("LIB", "Smoke", "3.0", ["tc_rel1"], "", "lee")
    cycles.create("LIB", "Regression", "3.0", ["tc_rel2"], "", "lee")
    cycles.record("LIB", first["id"], ["tc_rel1"], "passed", "", "tina")
    cycles.sign_off("LIB", first["id"], "", "lee")
    (r,) = TestClient(app).get("/api/gate/releases", headers=WS).json()
    assert r["release"] == "3.0" and r["total"] == 2 and r["counts"]["passed"] == 1 and r["counts"]["not_run"] == 1
    assert [c["signed_by"] for c in sorted(r["cycles"], key=lambda c: c["name"])] == ["", "lee"]
    assert any("Not signed off: Regression" in w for w in r["warnings"]) and r["not_passed"][0]["id"] == "C60002"
