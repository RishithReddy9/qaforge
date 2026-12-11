"""A1, A3: test data is designed from the real cases and reaches automation.
A8: coverage and duplicates are checked against what the cases say, not only their tags and titles."""
import pytest
from sqlalchemy import delete, select, update

from app.agents.design_agents import Critic, TestDataAgent
from app.agents.ops_agents import AutomationEngineer
from app.db.models import Approval, Script, TestCase, TestDataSet, WorkflowRun
from app.db.session import session_scope
from app.testing import library
from app.workflows import automation, engine, story_to_tests  # noqa: F401
from tests.support.decide import approve_all, pending

AC = {"id": "AC-1", "text": "A refund larger than the remaining balance is rejected with an error."}
STORY = {"key": "PAY-1", "acceptance_criteria": [AC]}


@pytest.fixture(autouse=True)
def leave_the_library_as_it_was():
    """Cases published here would count as duplicates in every later run of the same story."""
    with session_scope() as s:
        before = set(s.scalars(select(TestCase.id)))
        runs = set(s.scalars(select(WorkflowRun.id)))
    yield
    with session_scope() as s:
        s.execute(delete(TestCase).where(TestCase.id.not_in(before)))
        # a run left waiting would block the next automation of the same story
        new = set(s.scalars(select(WorkflowRun.id))) - runs
        s.execute(delete(Approval).where(Approval.run_id.in_(new)))
        s.execute(delete(Script).where(Script.run_id.in_(new)))
        s.execute(update(WorkflowRun).where(WorkflowRun.id.in_(new)).values(status="completed"))


def case(cid, title, steps, expected, covers=("AC-1",), priority="P1"):
    return {"id": cid, "title": title, "covers": list(covers), "steps": steps, "expected": expected, "priority": priority,
            "preconditions": [], "sources": ["PAY-1 AC-1"], "technique": "boundary"}


def checks(cases, existing=()):
    return Critic("PAY").deterministic_checks(STORY, [], cases, list(existing), {"PAY-1 AC-1"})


def run_to_published(key="PAY-412"):
    rid = engine.start("story_to_tests", "PAY", key, {"story_key": key}, wait=True)
    for _ in range(6):
        if not (rows := pending(rid)):
            break
        (apr, gate, payload), = rows
        engine.resume(rid, apr, {"status": "answered", "answers": []} if gate == "clarify" else approve_all(payload), wait=True)
    return rid


def test_test_data_is_designed_from_the_cases(monkeypatch):
    given = []
    real = TestDataAgent.build
    monkeypatch.setattr(TestDataAgent, "build", lambda self, ctx, cases: given.append(cases) or real(self, ctx, cases))
    rid = run_to_published()
    assert given and given[-1], "the data designer was given no cases"
    with session_scope() as s:
        cases = list(s.scalars(select(TestCase).where(TestCase.run_id == rid)))
        refs = set(s.scalars(select(TestDataSet.ref).where(TestDataSet.run_id == rid)))
    assert {c.case_key for c in cases} >= {c["id"] for c in given[-1]}
    assert any(c.data_ref in refs for c in cases)


def test_automation_receives_the_data_each_case_uses(monkeypatch):
    run_to_published()
    seen = {}
    real = AutomationEngineer.ask

    def ask(self, schema, user, **kw):
        seen["prompt"] = user
        return real(self, schema, user, **kw)

    monkeypatch.setattr(AutomationEngineer, "ask", ask)
    ids = [c["id"] for c in automation.candidates("PAY", "PAY-412")
           if c["id"] in {x["id"] for x in library.cases("PAY")}]
    with session_scope() as s:
        with_data = [c.external_id for c in s.scalars(select(TestCase).where(TestCase.external_id.in_(ids))) if c.data_ref]
    assert with_data
    automation.begin("PAY", "PAY-412", "dev1", wait=True, case_ids=with_data[:2])
    assert '"data_ref": "DS-' in seen["prompt"] and "TEST DATA" in seen["prompt"] and '"records"' in seen["prompt"]


def test_a_tag_alone_does_not_cover_a_criterion():
    empty = case("TC-1", "Open the settings screen", ["Click the profile icon"], "The page loads")
    assert any(g.startswith("AC-1") for g in checks([empty])["coverage_gaps"])
    real = case("TC-1", "Too large a refund is refused", ["Enter a refund above the remaining balance"], "An error is shown and it is rejected")
    assert not checks([real])["coverage_gaps"]


def test_the_same_steps_under_another_title_are_a_duplicate():
    steps, expected = ["Open order ORD-1", "Enter 600.01 as the refund", "Press submit"], "An error says the refund is rejected"
    a = case("TC-1", "Refund above the balance is rejected", steps, expected)
    b = case("TC-2", "Refund above the remaining balance is refused", steps, expected)
    assert any(d.startswith("TC-2 duplicates TC-1") for d in checks([a, b])["duplicates"])
    other_value = case("TC-3", b["title"], ["Open order ORD-1", "Enter 599.99 as the refund", "Press submit"], expected)
    assert not [d for d in checks([case("TC-1", "Refund just over the limit", steps, expected), other_value])["duplicates"]]
    existing = [{"id": "C1", "title": "Over-refunding is blocked", "steps": steps, "expected": expected}]
    assert any("C1" in d for d in checks([a], existing)["duplicates"])
