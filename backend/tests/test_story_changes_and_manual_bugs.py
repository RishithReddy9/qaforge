"""W8: a changed story flags its test cases for review. W7: a failed manual result offers a bug draft, filed only when approved."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app.db.models import CaseReview, Defect, Requirement, TestCase, TestExecution
from app.db.session import session_scope
from app.main import app
from app.rag.ingest import sync_issue
from app.services import my_work
from app.testing import library
from app.workflows import engine
from tests.support.decide import pending

KEY = "PAY-9100"
WS = {"X-QAForge-Workspace": "PAY"}


def story(description="Customers can pay with a gift card.", ac="The balance goes down."):
    return {"key": KEY, "type": "Story", "summary": "Gift cards", "status": "Ready for QA", "description": description,
            "acceptance_criteria": [{"id": "AC-1", "text": ac}], "assignee": {}, "done": False}


@pytest.fixture()
def case():
    sync_issue("PAY", story())
    with session_scope() as s:
        req = s.scalar(select(Requirement.id).where(Requirement.external_id == KEY))
        c = TestCase(project="PAY", case_key="TC-GIFT-1", external_id="C99001", requirement_id=req, title="Pay with a gift card",
                     steps=["Add an item", "Pay with the card"], expected="The balance goes down", status="published", source="ai")
        s.add(c)
        s.flush()
        cid = c.id
    yield cid
    with session_scope() as s:
        s.execute(delete(CaseReview).where(CaseReview.case_id == cid))
        s.execute(delete(TestExecution).where(TestExecution.case_id == cid))
        s.execute(delete(TestCase).where(TestCase.id == cid))
        s.execute(delete(Requirement).where(Requirement.external_id == KEY))


def row(cid):
    return next(c for c in library.cases("PAY") if c["case_id"] == cid)


def test_a_sync_that_changes_nothing_flags_nothing(case):
    sync_issue("PAY", story(description="Customers can pay  with a gift card.\n"))      # only spacing differs
    assert row(case)["needs_review"] == ""


@pytest.mark.parametrize("changed", [story(description="Customers can pay with two gift cards."), story(ac="The balance goes to zero.")])
def test_a_changed_story_flags_its_cases_until_someone_checks_them(case, changed):
    sync_issue("PAY", changed)
    assert "changed" in row(case)["needs_review"]
    assert [i for i in my_work.items("PAY", "anyone") if i["kind"] == "recheck" and KEY in i["detail"]]
    web = TestClient(app)
    assert web.post(f"/api/tests/{case}/reviewed", headers=WS).status_code == 200
    assert row(case)["needs_review"] == ""


def test_a_bug_draft_is_offered_only_for_a_failed_manual_result(case):
    web = TestClient(app)
    assert web.post(f"/api/tests/{case}/bug", headers=WS).status_code == 409
    library.record("PAY", [case], "passed", "", "tina")
    assert web.post(f"/api/tests/{case}/bug", headers=WS).status_code == 409


def test_the_bug_is_filed_only_after_approval(case):
    library.record("PAY", [case], "failed", "The balance did not change after paying", "tina")
    web = TestClient(app)
    r = web.post(f"/api/tests/{case}/bug", headers=WS)
    assert r.status_code == 200, r.text
    run_id = r.json()["run_id"]
    for _ in range(200):
        if pending(run_id):
            break
        __import__("time").sleep(0.1)
    (approval, gate, payload), = pending(run_id)
    assert gate == "bug" and payload["story_key"] == KEY and "did not change" in payload["triage"]["explanation"]
    with session_scope() as s:
        assert not s.scalar(select(Defect.external_id).where(Defect.id == payload["bug"]["defect_id"]))     # nothing filed yet
    assert web.post(f"/api/tests/{case}/bug", headers=WS).json()["run_id"] == run_id            # asking again does not draft twice
    engine.resume(run_id, approval, {"status": "approved"}, user="lee", wait=True)
    with session_scope() as s:
        d = s.get(Defect, payload["bug"]["defect_id"])
        assert d.status == "filed" and d.external_id
