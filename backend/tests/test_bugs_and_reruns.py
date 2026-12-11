"""N1, N2, N3, N5: when a bug counts as fixed, what is re-run, and which workspaces are polled."""
import base64
import socket
import sys
import threading
import time
from pathlib import Path

import pytest
import uvicorn
from sqlalchemy import select

from app.db.models import Defect, Failure
from app.db.session import session_scope
from app.rag.graph import link
from app.rag.ingest import sync_issue
from app.services import ops
from app.sync import service as sync
from tests.support import workspace

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "mcp-servers"))
sys.path.insert(0, str(Path(__file__).parent))

import atlassian_cloud  # noqa: E402
import fake_real_tools  # noqa: E402
import github_actions_ci  # noqa: E402


def bug(key, status, done):
    return {"key": key, "type": "Bug", "summary": "Totals are wrong", "status": status, "done": done, "priority": "P2"}


@pytest.mark.parametrize("category,done", [("done", True), ("indeterminate", False), ("new", False)])
def test_done_is_jiras_status_category_whatever_the_status_is_called(category, done):
    issue = {"key": "LIB-1", "fields": {"summary": "s", "issuetype": {"name": "Bug"},
                                        "status": {"name": "Released", "statusCategory": {"key": category}}}}
    assert atlassian_cloud.normalize(issue)["done"] is done


def test_a_bug_that_moves_to_done_is_closed_and_reported_once():
    fixed: list = []
    sync_issue("PAY", bug("PAY-N1", "In Progress", False), fixed)
    assert fixed == []
    sync_issue("PAY", bug("PAY-N1", "Released", True), fixed)          # not called "Closed"
    sync_issue("PAY", bug("PAY-N1", "Released", True), fixed)
    assert fixed == ["PAY-N1"]
    with session_scope() as s:
        assert s.scalar(select(Defect.status).where(Defect.external_id == "PAY-N1")) == "closed"
    sync_issue("PAY", bug("PAY-N2", "Done", True), fixed)              # already done the first time it is seen
    assert fixed == ["PAY-N1"]


def test_a_sync_that_sees_the_bug_done_retests_its_linked_tests(monkeypatch):
    with session_scope() as s:
        s.add(Failure(id="fail_n2", project="PAY", ci_run_id="RUN-5521", test_name="test_partial_refund_rounding"))
    link("PAY", "failure", "fail_n2", "reported_as", "defect", "PAY-N3")
    retested = []
    monkeypatch.setattr(ops, "retest_on_fix", lambda project, key: retested.append((project, key)))
    rounds = [["PAY-N3"], []]                                          # the first sync sees it move, the next does not
    monkeypatch.setattr("app.rag.ingest.ingest_all", lambda key, since=0: {"errors": [], "fixed_bugs": rounds.pop(0)})
    monkeypatch.setattr("app.services.ops.sync_ci", lambda key: {"runs": 0})
    sync.run_sync("PAY")
    sync.run_sync("PAY")
    assert retested == [("PAY", "PAY-N3")]


def test_polling_follows_the_workspaces_as_they_are_now(monkeypatch, library_ws):
    monkeypatch.delenv("GITHUB_ACTIONS_TOKEN", raising=False)
    assert ops.poll_targets() == []                                    # GitHub not connected
    monkeypatch.setenv("GITHUB_ACTIONS_TOKEN", "t")
    assert "LIB" not in ops.poll_targets()                             # no repository yet
    workspace.ensure("LIB", github_repo="acme/library")                # connected while running
    assert "LIB" in ops.poll_targets()


@pytest.fixture(scope="module")
def github():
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
def workflow(github, monkeypatch):
    for name, value in (("GITHUB_API_URL", github), ("GITHUB_ACTIONS_TOKEN", "t"), ("GITHUB_REPO", "demo/shop"),
                        ("GITHUB_WORKFLOW", "ui-tests.yml")):
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(github_actions_ci, "_api", None)

    def put(text: str, conftest: str = "QUARANTINE = 'quarantine.json'") -> None:
        fake_real_tools.GH["files"] = {path: base64.b64encode(body.encode()).decode() for path, body in
                                       ((".github/workflows/ui-tests.yml", text), ("tests/conftest.py", conftest))}
    yield put
    fake_real_tools.GH.update(files={}, dispatched=0)
    github_actions_ci._api = None


WITH_INPUT = "on:\n  workflow_dispatch:\n    inputs:\n      tests:\n        type: string\njobs: {}\n"


def test_only_the_linked_tests_run_when_the_workflow_accepts_them(workflow):
    workflow(WITH_INPUT)
    out = github_actions_ci.ci_rerun_job("ui-tests#4", tests=["test_a[chromium]", "test_b"])
    assert out["scope"] == "selected" and "test_a, test_b" in out["detail"], out
    assert fake_real_tools.GH["last_dispatch"]["inputs"] == {"tests": "test_a or test_b"}


@pytest.mark.parametrize("text,tests", [("on:\n  workflow_dispatch:\njobs: {}\n", ["test_a"]),      # no input
                                        (WITH_INPUT, ["test_a; rm -rf /"])])                      # not a test name
def test_otherwise_everything_runs_and_it_says_so(workflow, text, tests):
    workflow(text)
    out = github_actions_ci.ci_rerun_job("ui-tests#4", tests=tests)
    assert out["scope"] == "all" and "every test" in out["detail"].lower(), out
    assert "inputs" not in fake_real_tools.GH["last_dispatch"]


def test_the_sample_workflow_accepts_a_list_of_tests():
    assert github_actions_ci.takes_test_list((ROOT / "sample-app" / ".github" / "workflows" / "ui-tests.yml").read_text(encoding="utf-8"))


# ------------------------------------------------------------------------------------- N6: the set-up check
def check(**changes):
    from app.connections import discover
    return {c["title"]: c for c in discover.check_repo(**{"repo": "demo/shop", "workflow": "ui-tests.yml", "branch": "main", **changes})}


def test_a_repository_that_has_everything_passes(workflow):
    workflow(WITH_INPUT)
    result = check()
    assert all(c["ok"] for c in result.values()), result
    assert "junit.xml" in result["A run uploads the test results"]["detail"]


def test_the_check_says_exactly_what_is_missing(workflow, monkeypatch):
    workflow("on: [push]\njobs: {}\n")
    started = check()["QAForge can start the workflow"]
    assert not started["ok"] and "workflow_dispatch" in started["detail"] and "ui-tests.yml" in started["detail"]
    absent = check(workflow="nightly.yml")["QAForge can start the workflow"]
    assert not absent["ok"] and absent["detail"].startswith("There is no file .github/workflows/nightly.yml on branch main"), absent

    from app.connections import discover
    real = discover._get

    def no_reports(url, **kw):
        if url.endswith("/artifacts"):
            return {"artifacts": [{"name": "coverage"}]}
        return real(url, **kw)

    monkeypatch.setattr(discover, "_get", no_reports)
    results = check()["A run uploads the test results"]
    assert not results["ok"] and "`reports`" in results["detail"] and "coverage" in results["detail"]


def test_without_a_token_or_repository_it_says_so(monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS_TOKEN", raising=False)
    assert "token" in check()["GitHub is connected"]["detail"]
    monkeypatch.setenv("GITHUB_ACTIONS_TOKEN", "t")
    assert not check(repo="")["A repository is chosen"]["ok"]



def test_setup_says_when_quarantine_would_do_nothing(workflow):
    workflow(WITH_INPUT, conftest="import pytest\n")
    reads = check()["Your tests read the quarantine list"]
    assert not reads["ok"] and "would not skip it" in reads["detail"]
