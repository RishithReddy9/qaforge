"""W6: a test cycle has cases, assignees, results and a lead's sign-off, and shows up in My work and the sign-off report."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from app.db.models import CycleCase, TestCycle, User, WorkspaceMember
from app.db.session import session_scope
from app.main import app
from app.reporting import detail
from app.services import my_work
from app.testing import library

WS = {"X-QAForge-Workspace": "PAY"}


@pytest.fixture()
def tina():
    with session_scope() as s:
        s.add(User(username="tina-c", display_name="Tina"))
        s.add(WorkspaceMember(workspace_key="PAY", username="tina-c"))
    yield "tina-c"
    with session_scope() as s:
        s.execute(delete(User).where(User.username == "tina-c"))
        s.execute(delete(WorkspaceMember).where(WorkspaceMember.username == "tina-c"))
        s.execute(delete(CycleCase))
        s.execute(delete(TestCycle))


def two_manual_cases():
    return [c["case_id"] for c in library.cases("PAY") if c["automation"] == "manual"][:2]


def test_from_creation_to_sign_off(tina):
    web = TestClient(app)
    ids = two_manual_cases()
    r = web.post("/api/cycles", json={"name": "Regression", "release": "2.4", "case_ids": ids, "assignee": tina}, headers=WS)
    assert r.status_code == 200, r.text
    cid = r.json()["id"]
    assert r.json()["counts"]["not_run"] == 2
    assert [i["title"] for i in my_work.items("PAY", tina) if i["kind"] == "cycle"] == ["Run 2 test cases for Regression"]

    assert web.post(f"/api/cycles/{cid}/results", json={"case_ids": ids[:1], "status": "passed"}, headers=WS).status_code == 200
    r = web.post(f"/api/cycles/{cid}/results", json={"case_ids": ids[1:], "status": "failed", "notes": "The total was wrong"}, headers=WS)
    assert r.json()["counts"] == {"passed": 1, "failed": 1, "blocked": 0, "not_run": 0}
    assert next(c for c in library.cases("PAY") if c["case_id"] == ids[1])["result"] == "failed"       # the library knows too
    assert [i["kind"] for i in my_work.items("PAY", "lee") if "Regression" in i["title"]] == ["sign_off"]

    r = web.post(f"/api/cycles/{cid}/signoff", json={"note": ""}, headers=WS)
    assert r.status_code == 422 and "not passed" in r.json()["detail"]
    r = web.post(f"/api/cycles/{cid}/signoff", json={"note": "Known rounding bug, fix ships next week"}, headers=WS)
    assert r.status_code == 200 and r.json()["signed_by"]
    # signed means frozen
    assert web.post(f"/api/cycles/{cid}/results", json={"case_ids": ids[:1], "status": "passed"}, headers=WS).status_code == 409
    assert web.put(f"/api/cycles/{cid}/assign", json={"case_ids": ids[:1], "assignee": ""}, headers=WS).status_code == 409

    report = detail.build("signoff", project="PAY")
    assert any("Regression" in str(row) and "rounding bug" in str(row) for sec in report["sections"] for row in sec["rows"])


def test_bad_input_is_refused(tina):
    web = TestClient(app)
    ids = two_manual_cases()
    assert web.post("/api/cycles", json={"name": " ", "case_ids": ids}, headers=WS).status_code == 422
    assert web.post("/api/cycles", json={"name": "x", "case_ids": ["nope"]}, headers=WS).status_code == 404
    assert web.post("/api/cycles", json={"name": "x", "case_ids": ids, "assignee": "stranger"}, headers=WS).status_code == 422
