"""Flaky, environment and data failures are reported in the web app, not in a chat tool."""
from fastapi.testclient import TestClient

from app.main import app
from app.mcp_client.gateway import registry
from app.services import notices
from app.workflows import engine, failure_triage  # noqa: F401  (registers the workflow)
from tests.support.decide import approve_quarantine


def test_a_quarantined_test_leaves_a_notice():
    rid = engine.start("failure_triage", "PAY", "test_refund_history_pagination",
                       {"ci_run_id": "RUN-5521", "test": "test_refund_history_pagination"}, wait=True)
    approve_quarantine(rid)
    mine = [n for n in notices.recent("PAY") if n["run_id"] == rid]
    assert len(mine) == 1 and mine[0]["kind"] == "flaky test" and "test_refund_history_pagination" in mine[0]["title"]
    shown = TestClient(app).get("/api/notices").json()
    assert any(n["run_id"] == rid for n in shown)


def test_a_notice_is_not_repeated_for_the_same_run():
    for _ in range(2):
        notices.add("PAY", "environment", "Server down", run_id="run_notice_twice")
    assert sum(n["run_id"] == "run_notice_twice" for n in notices.recent("PAY", 200)) == 1


def test_no_chat_tool_is_registered():
    assert not any("slack" in cfg.get("namespaces", []) for cfg in registry()["servers"].values())
    assert all(not t.startswith("slack.") for t in registry()["auto_allowed_writes"] + registry()["approval_required"])
