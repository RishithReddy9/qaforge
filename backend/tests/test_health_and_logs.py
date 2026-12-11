"""O4: failures show in the web app. O5: health reports what matters, detail to admins only. O6: requests are logged."""
import json
import logging

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from app.core.config import settings
from app.core.observability import setup_logging
from app.db.base import utcnow
from app.db.models import GuardrailEvent, LLMCall, SyncRun, WorkflowRun
from app.db.session import session_scope
from app.main import app
from app.services import health

WS = {"X-QAForge-Workspace": "HLTH"}


@pytest.fixture(autouse=True)
def clean():
    jobs = dict(health._jobs)
    health._jobs.clear()
    yield
    health._jobs.clear()
    health._jobs.update(jobs)
    with session_scope() as s:
        s.execute(delete(WorkflowRun).where(WorkflowRun.project == "HLTH"))
        s.execute(delete(SyncRun).where(SyncRun.workspace_key == "HLTH"))
        s.execute(delete(GuardrailEvent).where(GuardrailEvent.run_id == "hlth"))
        s.execute(delete(LLMCall).where(LLMCall.agent == "hlth"))


def kinds():
    return [p["kind"] for p in health.problems("HLTH")]


def test_each_kind_of_failure_is_shown():
    assert not set(kinds()) & {"work", "sync", "polling"}
    with session_scope() as s:
        s.add(WorkflowRun(id="run_hlth", workflow="story_to_tests", project="HLTH", subject="HLTH-1", status="failed", error="boom"))
        s.add(SyncRun(workspace_key="HLTH", status="failed", errors=["Jira: 401"], started_at=utcnow()))
        s.add(GuardrailEvent(run_id="hlth", layer="action", rule="agent_budget", outcome="blocked", details={"agent": "test_designer"}))
        for _ in range(3):
            s.add(LLMCall(agent="hlth", tier="fast", provider="x", model="y", status="error", error="timeout"))
    health.beat("ci_poll:HLTH", "401 Unauthorized")
    assert {"work", "sync", "polling", "budget", "models"} <= set(kinds())
    assert "test_designer" in str(health.problems("HLTH"))


def test_work_that_later_succeeded_is_no_longer_a_problem():
    with session_scope() as s:
        s.add(WorkflowRun(id="run_h1", workflow="story_to_tests", project="HLTH", subject="HLTH-1", status="failed", error="boom"))
    assert "work" in kinds()
    with session_scope() as s:
        s.add(WorkflowRun(id="run_h2", workflow="story_to_tests", project="HLTH", subject="HLTH-1", status="completed"))
    assert "work" not in kinds()


def test_health_is_short_for_everyone_and_detailed_for_admins(monkeypatch):
    web = TestClient(app)
    assert web.get("/health").json() == {"status": "ok"}
    health.beat("sync", "could not reach Jira with token ghp_abcdefghij1234567890abcdefghij123456")
    assert web.get("/health").json() == {"status": "degraded"}          # no detail without signing in
    full = web.get("/api/admin/health").json()
    assert full["database"]["ok"] and "jira" in full["connections"] and full["jobs"][0]["name"] == "sync"
    assert "ghp_abcdefghij" not in str(full)
    monkeypatch.setattr(settings, "gov_enforce_roles", True)
    assert web.get("/api/admin/health", headers={"X-QAForge-User": "somebody"}).status_code == 403


def test_each_request_is_logged_with_id_user_and_workspace_to_a_file():
    setup_logging()
    web = TestClient(app)
    r = web.get("/api/problems?secret=do-not-log", headers={"X-QAForge-Workspace": "PAY", "X-QAForge-User": "tina-log"})
    rid = r.headers["x-request-id"]
    for h in logging.getLogger().handlers:
        h.flush()
    text = (settings.data_dir / "logs" / "qaforge.log").read_text(encoding="utf-8")
    line = json.loads(next(x for x in text.splitlines() if rid in x))
    assert line["user"] == "tina-log" and line["workspace"] == "PAY" and line["status"] == 200 and "/api/problems" in line["msg"]
    assert "do-not-log" not in text
