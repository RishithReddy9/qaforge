"""End-to-end workflows in mock mode."""
from sqlalchemy import select

from app.db.models import Approval, Failure, TestCase, WorkflowRun
from app.db.session import session_scope
from app.rag.retriever import retriever
from app.workflows import engine, failure_triage, story_to_tests  # noqa: F401


def _pending(run_id):
    with session_scope() as s:
        return [(a.id, a.gate, a.payload) for a in s.scalars(select(Approval).where(Approval.run_id == run_id, Approval.status == "pending"))]


def _status(run_id):
    with session_scope() as s:
        r = s.get(WorkflowRun, run_id)
        return r.status, r.error


def test_rag_finds_past_bugs():
    ids = [h.source_id for h in retriever.search("PAY", "refund after chargeback", k=5).hits]
    assert "BUG-231" in ids


def test_story_to_tests_end_to_end():
    rid = engine.start("story_to_tests", "PAY", "PAY-412", {"story_key": "PAY-412"}, wait=True)
    (apr, gate, payload), = _pending(rid)
    assert gate == "clarify" and payload["questions"] and payload["mismatches"]
    assert payload["injection_warnings"], "the injected Jira comment must be flagged"
    engine.resume(rid, apr, {"status": "answered", "answers": [{"id": q["id"], "answer": "ok"} for q in payload["questions"]]}, wait=True)
    (apr, gate, payload), = _pending(rid)
    assert gate == "review" and payload["critique"]["verdict"] == "pass"
    keys = payload["case_keys"]
    decisions = [{"case_key": keys[0], "decision": "reject", "reason": "dup"}] + [{"case_key": k, "decision": "approve"} for k in keys[1:]]
    engine.resume(rid, apr, {"status": "approved", "decisions": decisions}, wait=True)
    assert _status(rid)[0] == "completed", _status(rid)
    with session_scope() as s:
        cases = s.scalars(select(TestCase).where(TestCase.run_id == rid)).all()
        assert sum(c.status == "published" for c in cases) == len(keys) - 1
        assert all(c.external_id for c in cases if c.status == "published")


def test_triage_routes_each_failure():
    expected = {"test_partial_refund_rounding": ("product_bug", "bug"),
                "test_submit_refund_button": ("script_locator", "heal"),
                "test_refund_history_pagination": ("flaky", "quarantine")}
    for test, (cat, gate) in expected.items():
        rid = engine.start("failure_triage", "PAY", test, {"ci_run_id": "RUN-5521", "test": test}, wait=True)
        with session_scope() as s:
            f = s.scalar(select(Failure).where(Failure.workflow_run_id == rid))
            assert f.category == cat, (test, f.category)
        pend = _pending(rid)
        if gate:
            assert pend and pend[0][1] == gate
        else:
            assert not pend and _status(rid)[0] == "completed"
