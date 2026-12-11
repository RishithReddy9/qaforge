"""What the screen says happened is what happened (H2, H4, O1, O2)."""
import pytest
from sqlalchemy import select

from app.agents.ops_agents import CannotHeal, SelfHealing
from app.db.models import Approval, Defect, Failure, QuarantinedTest, Span, WorkflowRun
from app.db.session import session_scope
from app.mcp_client.gateway import mcp_gateway
from app.rag.ingest import module_of_test
from app.services import notices, ops
from app.workflows import engine, failure_triage  # noqa: F401  (registers the workflow)
from tests.support.decide import approve_quarantine

REFUSED = "403 Resource not accessible by personal access token"


def refuse(monkeypatch, tool):
    """The outside system refuses one tool; everything else works."""
    real = mcp_gateway.call
    seen = []

    def call(actor, logical, args=None, **kw):
        if logical == tool:
            seen.append(args)
            return {"error": REFUSED}
        return real(actor, logical, args, **kw)

    monkeypatch.setattr(mcp_gateway, "call", call)
    return seen


def triage(test):
    return engine.start("failure_triage", "PAY", test, {"ci_run_id": "RUN-5521", "test": test}, wait=True)


def state_of(run_id):
    with session_scope() as s:
        run = s.get(WorkflowRun, run_id)
        failure = s.scalar(select(Failure).where(Failure.workflow_run_id == run_id))
        return run.status, run.error, failure.status, failure.action


def test_a_refused_quarantine_is_shown_as_failed(monkeypatch):
    with session_scope() as s:
        if (q := s.get(QuarantinedTest, "test_refund_history_pagination")) is not None:
            s.delete(q)
    refuse(monkeypatch, "ci.quarantine_test")
    rid = triage("test_refund_history_pagination")
    approve_quarantine(rid)
    status, error, failure_status, action = state_of(rid)
    assert status == "failed" and "403" in error
    assert failure_status == "failed" and action.startswith("Quarantine failed")
    with session_scope() as s:
        assert s.get(QuarantinedTest, "test_refund_history_pagination") is None
    mine = [n for n in notices.recent("PAY", 100) if n["run_id"] == rid]
    assert mine and mine[0]["title"].startswith("Could not quarantine")


def test_a_bug_jira_refuses_is_not_recorded_as_filed(monkeypatch):
    seen = refuse(monkeypatch, "jira.create_issue")
    with session_scope() as s:
        earlier = set(s.scalars(select(Defect.id)))                      # other tests draft bugs for the same failure
    rid = triage("test_partial_refund_rounding")
    with session_scope() as s:
        apr = s.scalar(select(Approval.id).where(Approval.run_id == rid, Approval.status == "pending"))
    engine.resume(rid, apr, {"status": "approved"}, user="lead1", wait=True)
    status, error, failure_status, _ = state_of(rid)
    assert status == "failed" and "Jira did not create the bug" in error and failure_status == "failed"
    with session_scope() as s:
        mine = [d.status for d in s.scalars(select(Defect)) if d.id not in earlier]
        assert mine == ["draft"]
    assert seen[0]["module"] == "payments.refunds"          # from the sample repository's module map, not a constant


def test_the_bug_module_comes_from_the_module_map(library_ws):
    assert module_of_test("PAY", "test_refund_history_pagination[chromium]") == "payments.refunds.history"
    assert module_of_test("PAY", "test_nobody_mapped") == ""
    (library_ws / "qaforge_map.yaml").write_text("modules:\n  library.loans:\n    tests: [test_renew_loan]\n", encoding="utf-8")
    assert module_of_test("LIB", "test_renew_loan") == "library.loans"


def test_a_refused_retest_is_reported(monkeypatch):
    with session_scope() as s:
        s.add(Failure(id="fail_retest_1", project="PAY", ci_run_id="RUN-5521", test_name="test_partial_refund_rounding"))
    from app.rag.graph import link
    link("PAY", "failure", "fail_retest_1", "reported_as", "defect", "BUG-RETEST")
    refuse(monkeypatch, "ci.rerun_job")
    out = ops.retest_on_fix("PAY", "BUG-RETEST")
    assert out["failed"] and "403" in out["failed"][0] and out["rerun_tests"] == []


def test_no_locator_is_guessed():
    with pytest.raises(CannotHeal, match="does not name the locator"):
        SelfHealing("PAY").propose({"error": "TimeoutError: the page never loaded", "log_tail": ""})


def test_a_tool_that_answers_with_an_error_is_traced_as_an_error():
    assert "error" in mcp_gateway.call("api", "jira.get_issue", {"key": "PAY-999999"})
    with session_scope() as s:
        last = s.scalar(select(Span).where(Span.name == "jira.get_issue").order_by(Span.start.desc()).limit(1))
        assert last.status == "error" and last.attributes["error"]
