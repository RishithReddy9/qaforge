"""End-to-end workflows with the test-only fake model."""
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


def _approve_comment(run_id):
    """The analysis comment is a write to Jira, so it waits for its own approval before anything else."""
    pend = _pending(run_id)
    if pend and pend[0][1] == "analysis_comment":
        assert pend[0][2]["comment"]
        engine.resume(run_id, pend[0][0], {"status": "approved"}, wait=True)


def test_rag_finds_past_bugs():
    ids = [h.source_id for h in retriever.search("PAY", "refund after chargeback", k=5).hits]
    assert "BUG-231" in ids


def test_story_to_tests_end_to_end():
    rid = engine.start("story_to_tests", "PAY", "PAY-412", {"story_key": "PAY-412"}, wait=True)
    assert _pending(rid)[0][1] == "analysis_comment"
    _approve_comment(rid)
    (apr, gate, payload), = _pending(rid)
    assert gate == "clarify" and payload["questions"]
    assert payload["mismatches"] == []      # no code of the story's own yet: comparing with old code would mislead
    assert payload["injection_warnings"], "the injected Jira comment must be flagged"
    engine.resume(rid, apr, {"status": "answered", "answers": [{"id": q["id"], "answer": "ok"} for q in payload["questions"]]}, wait=True)
    (apr, gate, payload), = _pending(rid)
    assert gate == "review" and payload["critique"]["verdict"] == "pass"
    keys = payload["case_keys"]
    engine.resume(rid, apr, {"status": "approved", "default": "approve",        # unlisted cases would otherwise stay pending
                                 "decisions": [{"case_key": keys[0], "decision": "reject", "reason": "dup"}]}, wait=True)
    assert _status(rid)[0] == "completed", _status(rid)
    with session_scope() as s:
        cases = s.scalars(select(TestCase).where(TestCase.run_id == rid)).all()
        assert sum(c.status == "published" for c in cases) == len(keys) - 1
        assert all(c.external_id for c in cases if c.status == "published")


def test_triage_routes_each_failure():
    expected = {"test_partial_refund_rounding": ("product_bug", "bug"),
                "test_submit_refund_button": ("script_locator", "heal"),
                "test_refund_history_pagination": ("flaky", "quarantine")}       # quarantining commits to the repository: approval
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
