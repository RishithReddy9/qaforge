"""A6: the tester chooses what to automate from a suggestion with reasons.
A5: the agent is shown the page objects, fixtures and screens that matter, not the first six files."""
from fastapi.testclient import TestClient

from app.agents.ops_agents import AutomationEngineer
from app.agents.schemas import ScriptBundle
from app.main import app
from app.testing import automation_choice
from tests.support import workspace

WS = {"X-QAForge-Workspace": "PAY"}


def case(cid, priority="P1", technique="boundary", title="Renew a loan", steps=("Open the loan", "Press renew")):
    return {"id": cid, "title": title, "priority": priority, "technique": technique, "steps": list(steps), "expected": "The loan is renewed"}


def test_the_suggestion_says_why():
    rows = automation_choice.suggest([case("C1"), case("C2", technique="usability"), case("C3", priority="P3"),
                                      case("C4", steps=["Renew", "Check the email outbox"])], limit=8)
    by = {r["id"]: r for r in rows}
    assert by["C1"]["suggested"] and "P1" in by["C1"]["reason"]
    assert not by["C2"]["suggested"] and "judgement" in by["C2"]["reason"]
    assert not by["C3"]["suggested"] and not by["C4"]["suggested"] and "email" in by["C4"]["reason"]
    many = automation_choice.suggest([case(f"C{i}") for i in range(10)], limit=8)
    assert sum(r["suggested"] for r in many) == 8


def test_only_the_chosen_cases_are_automated():
    from tests.test_design_order_and_checks import run_to_published
    from app.db.models import TestCase, Script, WorkflowRun, Approval
    from app.db.session import session_scope
    from sqlalchemy import delete, select, update
    with session_scope() as s:
        before = set(s.scalars(select(TestCase.id)))
        runs_before = set(s.scalars(select(WorkflowRun.id)))
    try:
        run_to_published()
        web = TestClient(app)
        offered = web.get("/api/stories/PAY-412/automation", headers=WS).json()
        assert offered["cases"] and all(c["reason"] for c in offered["cases"])
        chosen = [c["id"] for c in offered["cases"]][-2:]
        assert web.post("/api/stories/PAY-412/automate", json={"case_ids": ["C0"]}, headers=WS).status_code == 404
        assert web.post("/api/stories/PAY-412/automate", json={"case_ids": []}, headers=WS).status_code == 422
        r = web.post("/api/stories/PAY-412/automate", json={"case_ids": chosen}, headers=WS)
        assert r.status_code == 200 and r.json()["cases"] == 2, r.text
        import time
        from tests.support.decide import pending
        for _ in range(100):
            if pending(r.json()["run_id"]):
                break
            time.sleep(0.1)
        (approval, _, payload), = pending(r.json()["run_id"])
        assert set(payload["covers"]) <= set(chosen)
        # finish the run the normal way, so it does not block the next automation of this story
        from app.workflows import engine
        engine.resume(r.json()["run_id"], approval, {"status": "rejected"}, user="lee", wait=True)
    finally:
        with session_scope() as s:
            new = set(s.scalars(select(WorkflowRun.id))) - runs_before
            s.execute(delete(Approval).where(Approval.run_id.in_(new)))
            s.execute(delete(Script).where(Script.run_id.in_(new)))
            s.execute(delete(TestCase).where(TestCase.id.not_in(before)))
            s.execute(update(WorkflowRun).where(WorkflowRun.id.in_(new)).values(status="completed"))


def test_the_agent_sees_the_relevant_page_object_even_when_it_sorts_last(monkeypatch, library_ws):
    pages = library_ws / "tests" / "pages"
    pages.mkdir(parents=True)
    for i in range(8):
        (pages / f"admin_{i}_page.py").write_text(f"class Admin{i}:\n    'tax report settings'\n", encoding="utf-8")
    (pages / "zz_loan_page.py").write_text('class LoanPage:\n    def open(self, base):\n        self.page.goto(f"{base}/loans")\n'
                                           '    def renew(self):\n        "renew the loan"\n', encoding="utf-8")
    (library_ws / "tests" / "conftest.py").write_text("BASE = 'fixture'\n", encoding="utf-8")
    (library_ws / "app" / "templates").mkdir(parents=True)
    (library_ws / "app" / "templates" / "loan.html").write_text('<button data-testid="renew-loan">Renew</button>', encoding="utf-8")
    workspace.ensure("LIB", source_path=str(library_ws))
    workspace.settings("LIB", app_url="https://library.example.test")
    seen, opened = {}, []
    monkeypatch.setattr(AutomationEngineer, "ask", lambda self, schema, user, **k: seen.update(prompt=user) or ScriptBundle(files=[], covers_cases=[]))
    monkeypatch.setattr(AutomationEngineer, "browser_available", lambda self: True)
    monkeypatch.setattr(AutomationEngineer, "browser_open", lambda self, url: opened.append(url) or f"snapshot of {url}")
    from app.workspaces import context
    with context.use("LIB"):
        AutomationEngineer("LIB").generate("LIB-1", [case("C1")])
    for text in ("class LoanPage", "BASE = 'fixture'", 'data-testid=\\"renew-loan\\"'):
        assert text in seen["prompt"], text
    assert opened == ["https://library.example.test", "https://library.example.test/loans"]
