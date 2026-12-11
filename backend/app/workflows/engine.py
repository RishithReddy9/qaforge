"""Workflow engine: runs LangGraph graphs in background threads, with a SQLite checkpointer (working memory),
human-in-the-loop gates (interrupt/resume), run records, budgets and tracing."""
from __future__ import annotations

import logging
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Optional

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command, interrupt

from app.core.config import settings
from app.core.observability import RunContext, audit, run_context, span
from app.core.redaction import clean
from app.db.base import utcnow
from app.db.models import Approval, WorkflowRun
from app.db.session import session_scope
from app.governance import approvals

log = logging.getLogger("qaforge.workflow")

_executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="wf")
_run_locks: dict[str, threading.Lock] = {}
_checkpointer: Optional[SqliteSaver] = None
_graphs: dict[str, Any] = {}
_builders: dict[str, Callable] = {}


def checkpointer() -> SqliteSaver:
    global _checkpointer
    if _checkpointer is None:
        conn = sqlite3.connect(settings.checkpoint_path, check_same_thread=False)
        _checkpointer = SqliteSaver(conn)
    return _checkpointer


def register(name: str):
    def deco(fn: Callable):
        _builders[name] = fn
        return fn
    return deco


def graph(name: str):
    if name not in _graphs:
        _graphs[name] = _builders[name]().compile(checkpointer=checkpointer())
    return _graphs[name]


# ------------------------------------------------------------------------------- gates
def gate(state: dict, gate_type: str, title: str, payload: dict, tools: Optional[list[str]] = None,
         writes: Optional[Callable[[dict, dict], list[tuple[str, dict]]]] = None) -> tuple[Any, str]:
    """Pause the workflow for a human decision. Idempotent across LangGraph's node re-execution on resume:
    the approval id is derived from the node's input state.

    `writes(payload, decision)` gives the outside writes that a yes allows, as (tool, args). The approval covers exactly
    those, built from what the person was shown plus their edits, and each can happen once."""
    seq = (state.get("gate_counts") or {}).get(gate_type, 0)
    apr_id = f"apr_{state['run_id']}_{gate_type}_{seq}"
    with session_scope() as s:
        if s.get(Approval, apr_id) is None:
            s.add(Approval(id=apr_id, run_id=state["run_id"], gate=gate_type, title=title,
                           payload={**payload, "tools": tools or []}))
            wr = s.get(WorkflowRun, state["run_id"])
            if wr:
                wr.status, wr.current_step = "waiting_approval", f"gate:{gate_type}"
    decision = interrupt({"approval_id": apr_id, "gate": gate_type})
    if writes is not None and decision.get("status") in ("approved", "answered"):
        with session_scope() as s:
            shown = dict(s.get(Approval, apr_id).payload or {})
        for tool, args in writes({**payload, **shown}, decision):      # what was shown wins over anything newer
            approvals.bind(apr_id, tool, args)
    return decision, apr_id


def approved(decision: dict) -> bool:
    return decision.get("status") == "approved"


def bump(state: dict, gate_type: str) -> dict:
    counts = dict(state.get("gate_counts") or {})
    counts[gate_type] = counts.get(gate_type, 0) + 1
    return counts


def set_step(run_id: str, step: str) -> None:
    with session_scope() as s:
        wr = s.get(WorkflowRun, run_id)
        if wr:
            wr.current_step, wr.status = step, "running"


# ------------------------------------------------------------------------------- runner
def start(workflow: str, project: str, subject: str, inputs: dict, user: str = "tester", trigger: str = "manual",
          wait: bool = False) -> str:
    with session_scope() as s:
        wr = WorkflowRun(workflow=workflow, project=project, subject=subject, created_by=user, trigger=trigger)
        s.add(wr)
        s.flush()
        run_id = wr.id
    audit(user, "workflow_started", f"{workflow}:{subject}", {"trigger": trigger}, run_id=run_id)
    state = {"run_id": run_id, "project": project, **inputs}
    fut = _executor.submit(_execute, workflow, run_id, project, state, user)
    if wait:
        fut.result()
    return run_id


def resume(run_id: str, approval_id: str, decision: dict, user: str = "tester", wait: bool = False) -> None:
    with session_scope() as s:
        a = s.get(Approval, approval_id)
        if a is None or a.run_id != run_id:
            raise ValueError("Approval not found for this run")
        if a.status != "pending":
            raise ValueError(f"Approval already {a.status}")
        status = "rejected" if decision.get("approve") is False else decision.get("status")
        if status is None and decision.get("approve") is True:
            status = "approved"
        if status not in ("approved", "rejected", "answered"):
            raise ValueError("The decision does not say whether it is approved")
        decision = {**decision, "status": status, "approve": status != "rejected"}
        a.status, a.decision, a.decided_by, a.decided_at = status, decision, user, utcnow()
        wr = s.get(WorkflowRun, run_id)
        workflow, project = wr.workflow, wr.project
        wr.status = "running"
    audit(user, "gate_decided", approval_id, {"status": a.status, "gate": a.gate}, run_id=run_id)
    fut = _executor.submit(_execute, workflow, run_id, project, Command(resume={**decision, "decided_by": user}), user)
    if wait:
        fut.result()


def _execute(workflow: str, run_id: str, project: str, payload: Any, user: str) -> None:
    lock = _run_locks.setdefault(run_id, threading.Lock())
    with lock:
        ctx = RunContext(run_id=run_id, project=project, workflow=workflow, user=user)
        with session_scope() as s:
            wr = s.get(WorkflowRun, run_id)
            ctx.tokens_used, ctx.steps = wr.tokens or 0, wr.steps or 0
        cfg = {"configurable": {"thread_id": run_id}, "recursion_limit": 80}
        g = graph(workflow)
        status, err, result = "completed", "", None
        with run_context(ctx):
            try:
                with span(f"workflow:{workflow}", "workflow", run_id=run_id, resumed=isinstance(payload, Command)):
                    out = g.invoke(payload, cfg)
                snap = g.get_state(cfg)
                if snap.next:
                    status = "waiting_approval"
                result = {k: v for k, v in (out or {}).items() if k in ("summary", "outcome")}
            except Exception as e:  # noqa: BLE001
                log.exception("workflow %s failed", run_id)
                status, err = "failed", clean(f"{type(e).__name__}: {e}")[:2000]
        with session_scope() as s:
            wr = s.get(WorkflowRun, run_id)
            wr.status, wr.error = status, err
            wr.tokens, wr.steps = ctx.tokens_used, ctx.steps
            from sqlalchemy import func, select
            from app.db.models import LLMCall
            wr.cost_usd = s.scalar(select(func.coalesce(func.sum(LLMCall.cost_usd), 0.0)).where(LLMCall.run_id == run_id)) or 0.0
            if result:
                wr.result = {**(wr.result or {}), **result}
            if status in ("completed", "failed"):
                wr.ended_at = utcnow()
                wr.current_step = "done" if status == "completed" else wr.current_step
        audit("orchestrator", f"workflow_{status}", workflow, {"error": err} if err else {}, run_id=run_id)


def recover_interrupted() -> list[str]:
    """At start-up: anything still marked as running was cut off when QAForge stopped. Say so, so it can be started again.
    Work waiting for an approval is untouched: it carries on when someone decides."""
    from sqlalchemy import select
    cut: list[str] = []
    with session_scope() as s:
        for wr in s.scalars(select(WorkflowRun).where(WorkflowRun.status == "running")):
            wr.status, wr.ended_at = "failed", utcnow()
            wr.error = f"QAForge restarted while this was running (at step '{wr.current_step}'). Start it again."
            cut.append(wr.id)
    for run_id in cut:
        audit("system", "workflow_interrupted", run_id, {}, run_id=run_id)
    return cut


def save_result(run_id: str, **kv: Any) -> None:
    with session_scope() as s:
        wr = s.get(WorkflowRun, run_id)
        if wr:
            wr.result = {**(wr.result or {}), **kv}
