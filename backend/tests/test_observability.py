"""O3 interrupted work, O7 embedding and speech costs, O9 waiting vs processing, O10 per-workspace figures, O11 purging."""
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app.db.base import utcnow
from app.db.models import Approval, AuditEvent, LLMCall, LLMCallScope, Span, WorkflowRun
from app.db.session import session_scope
from app.governance import retention
from app.llm.gateway import gateway
from app.main import app
from app.reporting import metrics
from app.workflows import engine
from app.workspaces import context


@pytest.fixture()
def runs():
    made = []

    def add(rid, project="PAY", status="completed", started=utcnow(), ended=None):
        with session_scope() as s:
            s.add(WorkflowRun(id=rid, workflow="story_to_tests", project=project, subject="x", status=status, started_at=started, ended_at=ended))
        made.append(rid)

    yield add
    with session_scope() as s:
        for model, col in ((Approval, Approval.run_id), (LLMCall, LLMCall.run_id), (WorkflowRun, WorkflowRun.id)):
            s.execute(delete(model).where(col.in_(made)))


def test_work_cut_off_by_a_restart_is_marked_failed(runs):
    runs("run_cut", status="running")
    runs("run_wait", status="waiting_approval")
    assert "run_cut" in engine.recover_interrupted()
    with session_scope() as s:
        cut, waiting = s.get(WorkflowRun, "run_cut"), s.get(WorkflowRun, "run_wait")
        assert cut.status == "failed" and "restarted" in cut.error and cut.ended_at
        assert waiting.status == "waiting_approval"                    # an approval can still be given


def calls(tier):
    with session_scope() as s:
        return [(c.agent, c.tokens_in, c.cost_usd) for c in s.scalars(select(LLMCall).where(LLMCall.tier == tier).order_by(LLMCall.created_at.desc()))]


def test_embedding_and_speech_calls_are_recorded():
    before = len(calls("embedding")), len(calls("speech"))
    with context.use("PAY"):
        gateway.embed(["a story about refunds " * 50])
    assert len(calls("embedding")) == before[0] + 1
    agent, tokens, cost = calls("embedding")[0]
    assert tokens > 0 and cost > 0
    assert gateway.transcribe("a.webm", b"x")
    assert len(calls("speech")) == before[1] + 1


def stats(area):
    return {s["label"]: s["value"] for s in area["stats"]}


def test_time_waiting_for_a_person_is_not_counted_as_processing(runs):
    start = utcnow() - timedelta(hours=3)
    for n in range(40):                                                 # enough to set the typical value
        rid = f"run_t{n}"
        runs(rid, "TIMEWS", started=start, ended=start + timedelta(hours=2, seconds=30))
        with session_scope() as s:
            s.add(Approval(id=f"apr_t{n}", run_id=rid, gate="review", title="t", status="approved", created_at=start, decided_at=start + timedelta(hours=2)))
    got = stats(metrics.observe(7, "TIMEWS"))
    assert got["Processing time, typical"] == "30.0s"
    assert got["Waiting for approval, typical"] == "2.0 h"


def test_model_figures_are_for_one_workspace_unless_an_admin_asks_for_all(runs):
    runs("run_a", "AAA")
    runs("run_b", "BBB")
    with session_scope() as s:
        for rid, n in (("run_a", 2), ("run_b", 5)):
            for _ in range(n):
                s.add(LLMCall(run_id=rid, tier="fast", provider="genailab", model="m", cost_usd=1.0, status="ok"))
        s.add(LLMCall(id="llm_ask_a", run_id="ask", tier="fast", provider="genailab", model="m", cost_usd=1.0, status="ok"))
        s.add(LLMCallScope(call_id="llm_ask_a", project="AAA"))
    assert stats(metrics.observe(7, "AAA"))["Model calls"] == 3            # its runs, and what was asked in it
    assert stats(metrics.observe(7, "BBB"))["Model calls"] == 5
    assert stats(metrics.observe(7, "AAA", everything=True))["Model calls"] >= 8
    assert metrics.cost(7, "AAA")["stats"][0]["value"] == "$3.00"
    with session_scope() as s:
        s.execute(delete(LLMCallScope).where(LLMCallScope.call_id == "llm_ask_a"))
        s.execute(delete(LLMCall).where(LLMCall.id == "llm_ask_a"))


def test_the_all_workspace_view_needs_an_admin(monkeypatch):
    from app.core.config import settings
    monkeypatch.setattr(settings, "gov_enforce_roles", True)
    web = TestClient(app)
    headers = {"X-QAForge-Workspace": "PAY", "X-QAForge-User": "somebody"}
    assert web.get("/api/admin/observability", headers=headers).status_code == 200
    assert web.get("/api/admin/observability?all=true", headers=headers).status_code == 403
    assert web.get("/api/reports/metrics?all=true", headers=headers).status_code == 403


def test_old_records_are_purged_by_themselves_but_never_the_audit_log(monkeypatch):
    from app.governance.policy import policy
    assert policy()["retention_autorun"] is True
    old = utcnow() - timedelta(days=4000)
    with session_scope() as s:
        s.add(Span(id="sp_old", name="x", kind="tool", start=old))
        s.add(AuditEvent(id="aud_old", ts=old, actor="a", action="b", target="c"))
    monkeypatch.setattr(retention, "policy", lambda: {"retention_days": {"spans": 30, "audit_events": 30}})
    retention.purge(dry_run=False, automatic=True)
    with session_scope() as s:
        assert s.get(Span, "sp_old") is None
        assert s.get(AuditEvent, "aud_old") is not None
        s.execute(delete(AuditEvent).where(AuditEvent.id == "aud_old"))
