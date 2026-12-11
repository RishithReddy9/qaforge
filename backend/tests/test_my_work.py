"""W1, U3: stories are assigned from Jira (by email), a lead can change that, and "My work" lists what waits for a person."""
import pytest
from fastapi.testclient import TestClient

from app.db.models import Assignment, Requirement, User, WorkspaceMember
from app.db.session import session_scope
from app.main import app
from app.rag.ingest import sync_issue
from app.services import assignments, my_work

KEY = "PAY-9001"


def story(email="", due="", key=KEY):
    return {"key": key, "type": "Story", "summary": "Gift cards", "status": "Ready for QA", "acceptance_criteria": [],
            "assignee": {"name": "Tina T", "email": email}, "due": due, "done": False}


@pytest.fixture()
def tina():
    with session_scope() as s:
        s.add(User(username="tina-w", display_name="Tina", email="Tina@Example.com"))
        s.add(WorkspaceMember(workspace_key="PAY", username="tina-w"))
    yield "tina-w"
    with session_scope() as s:
        for model, ident in ((User, None), (WorkspaceMember, ("PAY", "tina-w")), (Assignment, ("PAY", KEY))):
            row = s.query(User).filter_by(username="tina-w").first() if model is User else s.get(model, ident)
            if row:
                s.delete(row)
        for r in s.query(Requirement).filter_by(external_id=KEY):
            s.delete(r)


def mine(user):
    return [i for i in my_work.items("PAY", user) if KEY in i["detail"]]


def test_the_jira_assignee_gets_the_story(tina):
    sync_issue("PAY", story("tina@example.com", due="2020-01-02"))
    a = assignments.public(assignments.for_project("PAY")[KEY])
    assert a["assignee"] == "tina-w" and a["due"] == "2020-01-02"
    (item,) = mine("tina-w")
    assert item["kind"] == "write_tests" and item["href"] == f"/stories/{KEY}" and item["overdue"]


def test_an_unknown_or_hidden_email_leaves_it_unassigned_for_a_lead(tina):
    sync_issue("PAY", story(""))                                   # Jira hid the address
    assert assignments.for_project("PAY")[KEY]["assignee"] == ""
    (item,) = mine("somebody")                                      # roles are off here, so anyone counts as a lead
    assert item["kind"] == "assign"


def test_a_leads_choice_survives_the_next_sync(tina):
    sync_issue("PAY", story(""))
    assignments.change("PAY", KEY, "tina-w", "2030-05-05", "lee")
    sync_issue("PAY", story("someone.else@example.com", due="2029-01-01"))
    a = assignments.for_project("PAY")[KEY]
    assert a["assignee"] == "tina-w" and a["due"] == "2030-05-05"


def test_only_members_can_be_chosen_and_dates_are_checked(tina):
    sync_issue("PAY", story(""))
    web = TestClient(app)
    ws = {"X-QAForge-Workspace": "PAY"}
    assert web.put(f"/api/stories/{KEY}/assignment", json={"assignee": "stranger"}, headers=ws).status_code == 422
    assert web.put(f"/api/stories/{KEY}/assignment", json={"due": "next week"}, headers=ws).status_code == 422
    assert web.put("/api/stories/PAY-NOPE/assignment", json={"assignee": ""}, headers=ws).status_code == 404
    r = web.put(f"/api/stories/{KEY}/assignment", json={"assignee": "tina-w"}, headers=ws)
    assert r.status_code == 200 and r.json()["assignee"] == "tina-w"
    assert [i["kind"] for i in web.get("/api/my-work", headers={**ws, "X-QAForge-User": "tina-w"}).json()
            if KEY in i["detail"]] == ["write_tests"]


def test_a_waiting_approval_shows_up_oldest_first(tina):
    from app.workflows import engine, story_to_tests  # noqa: F401
    rid = engine.start("story_to_tests", "PAY", "PAY-412", {"story_key": "PAY-412"}, user="tina-w", wait=True)
    rows = my_work.items("PAY", "tina-w")
    assert [r for r in rows if r["href"] == f"/runs/{rid}"][0]["title"] == "Answer the questions"
    assert [r["since"] for r in rows] == sorted(r["since"] for r in rows)
