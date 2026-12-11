"""End-to-end test of the REAL-system MCP servers (Atlassian Cloud, GitHub Actions) against local fakes of
their REST APIs: seed-real → ingestion → story workflow → publish to the test library → CI triage → Jira bug →
self-healing branch. Runs in a subprocess because modes are read from the environment at start-up."""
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


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def fake_url():
    sys.path.insert(0, str(Path(__file__).parent))
    from fake_real_tools import app
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    for _ in range(50):
        if server.started:
            break
        time.sleep(0.1)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True


FLOW = textwrap.dedent('''
    from tests.support import fake_llm; fake_llm.install()
    import json, subprocess, sys
    from pathlib import Path
    ROOT = Path(sys.argv[1])
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "seed_real.py")], capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert "story PAY-412 →" in r.stdout and "run(s) started" in r.stdout, r.stdout + r.stderr
    from app.db.session import init_db, session_scope
    from app.rag.ingest import ingest_all
    from app.services.ops import sync_ci
    from app.workflows import engine, story_to_tests, failure_triage
    from app.db.models import Approval, TestCase, Failure, Defect, Requirement
    from sqlalchemy import select
    from tests.support import sample_repo, workspace
    import os
    init_db()
    code = sample_repo.make(Path(os.environ["QAFORGE_DATA_DIR"]) / "repos" / "sample")
    workspace.ensure("PAY", confluence_space="QA", github_repo="demo/shoppay-ui-tests", github_workflow="ui-tests.yml",
                     github_branch="main", source_path=str(code))
    st = ingest_all("PAY"); print("INGEST", st)
    assert st["issues"] == 20 and st["pages"] == 3 and st["test_cases"] == 0      # a real project starts with an empty library
    ci = sync_ci("PAY"); print("CI", ci)
    with session_scope() as s:
        story = s.scalar(select(Requirement).where(Requirement.title == "Partial refunds"))
        key = story.external_id; print("STORY", key, story.status, len(story.acceptance_criteria))
        assert story.status == "Ready for QA" and len(story.acceptance_criteria) == 5
    def pending(rid):
        with session_scope() as s:
            return [(a.id, a.gate, a.payload) for a in s.scalars(select(Approval).where(Approval.run_id == rid, Approval.status == "pending"))]
    rid = engine.start("story_to_tests", "PAY", key, {"story_key": key}, wait=True)
    (a, g, p), = pending(rid); assert g == "clarify" and p["injection_warnings"], p
    engine.resume(rid, a, {"status": "answered", "answers": [{"id": q["id"], "answer": "ok"} for q in p["questions"]]}, wait=True)
    (a, g, p), = pending(rid); assert g == "review"
    from tests.support.decide import approve_all
    engine.resume(rid, a, approve_all(p), wait=True)
    with session_scope() as s:
        pub = [c.external_id for c in s.scalars(select(TestCase).where(TestCase.run_id == rid, TestCase.status == "published"))]
    print("PUBLISHED", len(pub), pub[:3]); assert pub and all(x.startswith("C") for x in pub)
    run_id = "ui-tests#4"
    cats = {}
    for test in ["test_partial_refund_rounding", "test_submit_refund_button", "test_refund_history_pagination"]:
        r = engine.start("failure_triage", "PAY", test, {"ci_run_id": run_id, "test": test}, wait=True)
        with session_scope() as s:
            f = s.scalar(select(Failure).where(Failure.workflow_run_id == r)); cats[test] = f.category
            ev = f.evidence
        if test == "test_submit_refund_button":
            assert ev.get("dom_before") and "refund-btn" in ev["dom_before"], ev
        for a, g, p in pending(r):
            if g == "heal":
                assert p["proposal"]["new_locator"] == "[data-testid='submit-refund']"
            engine.resume(r, a, {"status": "approved"}, wait=True)
    print("TRIAGE", cats)
    assert cats == {"test_partial_refund_rounding": "product_bug", "test_submit_refund_button": "script_locator",
                    "test_refund_history_pagination": "flaky"}, cats
    with session_scope() as s:
        filed = [d.external_id for d in s.scalars(select(Defect).where(Defect.source == "ai", Defect.status == "filed"))]
    print("FILED", filed); assert filed and filed[0].startswith("PAY-")
    from app.mcp_client.gateway import mcp_gateway; mcp_gateway.shutdown()
    print("REAL-CONNECTORS-OK")
''')


@pytest.fixture(autouse=True)
def empty_github(fake_url):
    """Both end-to-end tests upload to the fake repository and count its runs, so each starts with an empty one."""
    from fake_real_tools import GH
    GH.update(files={}, dispatched=0)


def test_real_connectors_end_to_end(fake_url, tmp_path):
    data = tmp_path / "data"
    env = {**os.environ, "QAFORGE_DATA_DIR": str(data), "LLM_CACHE_ENABLED": "false",
           "ATLASSIAN_SITE_URL": fake_url, "ATLASSIAN_EMAIL": "demo@example.com",
           "ATLASSIAN_API_TOKEN": "x", "JIRA_PROJECT_KEY": "PAY", "CONFLUENCE_SPACE_KEY": "QA",
           "GITHUB_REPO": "demo/shoppay-ui-tests", "GITHUB_ACTIONS_TOKEN": "x", "GITHUB_API_URL": fake_url,
           "GITHUB_WORKFLOW": "ui-tests.yml", "GITHUB_BRANCH": "main", "PLAYWRIGHT_MCP_ENABLED": "false",
           "PYTHONPATH": str(ROOT / "backend"), "PYTHONUTF8": "1", "QAFORGE_SKIP_DOTENV": "1"}
    r = subprocess.run([sys.executable, "-c", FLOW, str(ROOT)], cwd=ROOT / "backend", env=env, capture_output=True,
                       text=True, encoding="utf-8", errors="replace", timeout=600)
    out = r.stdout + r.stderr
    assert "REAL-CONNECTORS-OK" in r.stdout, out[-6000:]


GH_FLOW = textwrap.dedent('''
    from tests.support import fake_llm; fake_llm.install()
    import json, subprocess, sys, time, urllib.request
    from pathlib import Path
    ROOT = Path(sys.argv[1]); BASE = sys.argv[2]
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "seed_real.py"), "github"], capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert "file(s) uploaded" in r.stdout and "run(s) started" in r.stdout, r.stdout + r.stderr
    state = json.load(urllib.request.urlopen(BASE + "/_gh_state"))
    assert ".github/workflows/ui-tests.yml" in state["files"] and "requirements.txt" in state["files"] and "tests/conftest.py" in state["files"], state
    assert not any(f.startswith("_history") or "__pycache__" in f or ".playwright-mcp" in f for f in state["files"]), state["files"]
    assert state["dispatched"] == 2

    from app.db.session import init_db, session_scope
    from app.services.ops import sync_ci, poll_ci_once
    from app.mcp_client.gateway import mcp_gateway
    from app.db.models import Failure, TestRun
    from sqlalchemy import select
    from app.workspaces import context
    from tests.support import workspace
    init_db()
    workspace.ensure("PAY", github_repo="demo/shoppay-ui-tests", github_workflow="ui-tests.yml", github_branch="main")
    entered = context.use("PAY"); entered.__enter__()
    ci = sync_ci("PAY"); print("CI", ci)
    with session_scope() as s:
        ids = sorted(r.external_id for r in s.scalars(select(TestRun)))
    assert ids == ["ui-tests#1", "ui-tests#2", "ui-tests#3", "ui-tests#4"], ids

    ev = mcp_gateway.call("failure_triage", "ci.get_test_evidence", {"run_id": "ui-tests#4", "test": "test_submit_refund_button"})
    assert "refund-btn" in ev["dom_before"] and "submit-refund-btn" in ev["dom_after"], ev
    assert "waiting for locator" in ev["error"], ev
    hist = mcp_gateway.call("failure_triage", "ci.get_test_history", {"test": "test_partial_refund_rounding"})["history"]
    assert hist == ["passed", "failed", "failed", "failed"], hist

    # the poller starts triage for failures of fresh runs exactly once (CI_AUTO_TRIAGE_HOURS=2 -> runs 3 and 4)
    first = poll_ci_once("PAY"); second = poll_ci_once("PAY")
    print("POLL", first, second)
    assert first["triage_started"] == 5 and second["triage_started"] == 0, (first, second)
    with session_scope() as s:
        claimed = [f.workflow_run_id for f in s.scalars(select(Failure).where(Failure.workflow_run_id.is_not(None)))]
    assert len(claimed) >= 5

    from app.workflows import engine, failure_triage
    from tests.support.decide import approve_quarantine
    flaky = engine.start("failure_triage", "PAY", "test_refund_history_pagination",
                         {"ci_run_id": "ui-tests#4", "test": "test_refund_history_pagination"}, wait=True)
    approve_quarantine(flaky)
    mcp_gateway.call("failure_triage", "ci.rerun_job", {"run_id": "ui-tests#4"})
    state = json.load(urllib.request.urlopen(BASE + "/_gh_state"))
    assert "test_refund_history_pagination" in state["quarantine"] and state["dispatched"] == 3, state
    time.sleep(1)
    mcp_gateway.shutdown()
    print("GITHUB-ACTIONS-OK")
''')


def test_github_actions_cloud_ci(fake_url, tmp_path):
    env = {**os.environ, "QAFORGE_DATA_DIR": str(tmp_path / "data"), "LLM_CACHE_ENABLED": "false",
           "GITHUB_REPO": "demo/shoppay-ui-tests", "GITHUB_ACTIONS_TOKEN": "x", "GITHUB_API_URL": fake_url,
           "GITHUB_WORKFLOW": "ui-tests.yml", "GITHUB_BRANCH": "main", "CI_AUTO_TRIAGE_HOURS": "2",
           "PYTHONPATH": str(ROOT / "backend"), "PYTHONUTF8": "1", "QAFORGE_SKIP_DOTENV": "1"}
    r = subprocess.run([sys.executable, "-c", GH_FLOW, str(ROOT), fake_url], cwd=ROOT / "backend", env=env, capture_output=True,
                       text=True, encoding="utf-8", errors="replace", timeout=600)
    assert "GITHUB-ACTIONS-OK" in r.stdout, (r.stdout + r.stderr)[-6000:]


def test_network_failures_name_the_cause(tmp_path):
    """A blocked/unreachable server must produce a readable reason, not the MCP layer's bare 'Error executing tool'."""
    flow = textwrap.dedent('''
        from app.db.session import init_db
        init_db()
        from app.mcp_client.gateway import mcp_gateway
        from app.workspaces import context
        from tests.support import workspace
        workspace.ensure("PAY", github_repo="o/r")
        entered = context.use("PAY"); entered.__enter__()
        r = mcp_gateway.call("connect_check", "ci.list_runs", {})
        print("RESULT", r)
        assert "error" in r and "cannot connect" in r["error"], r
        j = mcp_gateway.call("connect_check", "jira.search", {"limit": 1})
        assert "error" in j and "cannot connect" in j["error"], j
        mcp_gateway.shutdown(); print("ERRORS-OK")
    ''')
    env = {**os.environ, "QAFORGE_DATA_DIR": str(tmp_path / "d"), "CI_MODE": "github",
           "GITHUB_REPO": "o/r", "GITHUB_ACTIONS_TOKEN": "x", "GITHUB_API_URL": "https://127.0.0.1:9",
           "ATLASSIAN_SITE_URL": "https://127.0.0.1:9", "ATLASSIAN_EMAIL": "a@b.c",
           "ATLASSIAN_API_TOKEN": "x", "JIRA_PROJECT_KEY": "PAY", "PYTHONPATH": str(ROOT / "backend"), "PYTHONUTF8": "1", "QAFORGE_SKIP_DOTENV": "1"}
    r = subprocess.run([sys.executable, "-c", flow], cwd=ROOT / "backend", env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
    assert "ERRORS-OK" in r.stdout, (r.stdout + r.stderr)[-3000:]


def test_explain_tls_error_gives_the_fix():
    sys.path.insert(0, str(ROOT / "mcp-servers"))
    from _http import explain
    msg = explain(Exception("[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: unable to get local issuer certificate"))
    assert "truststore" in msg and "REAL_TOOLS_CA_BUNDLE" in msg
