"""O8: tool inputs, results and error texts used to be stored as they were."""
from sqlalchemy import select

from app.core.observability import span
from app.db.models import AuditEvent, Span, WorkflowRun
from app.db.session import session_scope
from app.governance import approvals
from app.mcp_client.gateway import mcp_gateway
from app.workflows import engine

TOKEN = "ghp_abcdefghij1234567890KLMNopqr"


def stored(model, **where):
    with session_scope() as s:
        rows = s.scalars(select(model).filter_by(**where)).all()
        return " ".join(str({c.name: getattr(r, c.name) for c in model.__table__.columns}) for r in rows)


def test_a_secret_in_a_tool_input_is_not_in_the_audit_log():
    from app.db.models import Approval
    comment = {"key": "PAY-412", "body": f"use {TOKEN} to log in"}
    with session_scope() as s:
        s.add(Approval(id="apr_o8", run_id="none", gate="clarify", title="t", status="answered", payload={"tools": ["jira.add_comment"]}))
    approvals.bind("apr_o8", "jira.add_comment", comment)
    mcp_gateway.call("orchestrator", "jira.add_comment", comment, approval_id="apr_o8")
    with session_scope() as s:
        events = [e for e in s.scalars(select(AuditEvent).where(AuditEvent.action == "tool_call")) if "apr_o8" in str(e.details)]
        assert events and TOKEN not in str(events[0].details) and "<SECRET>" in str(events[0].details)


def test_a_secret_in_an_error_is_not_in_the_trace():
    try:
        with span("probe_o8", "tool"):
            raise RuntimeError(f"login failed with {TOKEN}")
    except RuntimeError:
        pass
    text = stored(Span, name="probe_o8")
    assert "login failed" in text and TOKEN not in text


def test_a_secret_in_a_failed_run_is_not_in_the_run_record():
    from typing import TypedDict

    from langgraph.graph import END, START, StateGraph

    class State(TypedDict, total=False):
        run_id: str
        project: str

    @engine.register("o8_probe")
    def _build():
        def boom(state):
            raise RuntimeError(f"could not push with {TOKEN}")
        g = StateGraph(State)
        g.add_node("boom", boom)
        g.add_edge(START, "boom")
        g.add_edge("boom", END)
        return g

    rid = engine.start("o8_probe", "PAY", "o8", {}, wait=True)
    text = stored(WorkflowRun, id=rid)
    assert "could not push" in text and TOKEN not in text
