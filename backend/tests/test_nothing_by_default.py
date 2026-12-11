"""G3: an empty decision is refused, and a case nobody decided on is not approved."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api.routes import Decision
from app.db.models import Approval, TestCase
from app.db.session import session_scope
from app.main import app
from app.workflows import engine, story_to_tests  # noqa: F401  (registers the workflow)


def pending(run_id):
    with session_scope() as s:
        return [(a.id, a.gate, a.payload) for a in s.scalars(select(Approval).where(Approval.run_id == run_id, Approval.status == "pending"))]


def to_review():
    rid = engine.start("story_to_tests", "PAY", "PAY-412", {"story_key": "PAY-412"}, wait=True)
    (apr, gate, payload), = pending(rid)
    assert gate == "clarify"
    engine.resume(rid, apr, {"status": "answered", "answers": []}, wait=True)
    (apr, gate, payload), = pending(rid)
    assert gate == "review"
    return rid, apr, payload


@pytest.mark.parametrize("body", [{}, {"user": "x"}, {"decisions": []}, {"comment": "fine"}])
def test_an_empty_decision_is_not_an_approval(body):
    with pytest.raises(ValueError, match="approve or reject"):
        Decision(**body)


def test_the_api_and_the_engine_both_refuse_it():
    rid, apr, payload = to_review()
    web = TestClient(app)
    assert web.post(f"/api/approvals/{apr}/decide", json={}).status_code == 422
    r = web.post(f"/api/approvals/{apr}/decide", json={"status": "approved"})
    assert r.status_code == 422 and "at least one test case" in r.json()["detail"]
    with pytest.raises(ValueError, match="does not say"):
        engine.resume(rid, apr, {}, wait=True)
    assert [a for a, _, _ in pending(rid)] == [apr]                     # still waiting


def test_a_case_nobody_decided_on_stays_a_draft():
    rid, apr, payload = to_review()
    first, second, *rest = payload["case_keys"]
    engine.resume(rid, apr, {"status": "approved", "decisions": [{"case_key": first, "decision": "approve"},
                                                                 {"case_key": second, "decision": "reject"}]}, wait=True)
    with session_scope() as s:
        status = {c.case_key: c.status for c in s.scalars(select(TestCase).where(TestCase.run_id == rid))}
    assert status[first] == "published" and status[second] == "rejected"
    assert rest and all(status[k] == "draft" for k in rest), status
