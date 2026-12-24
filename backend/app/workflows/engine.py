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
from app.db.base import utcnow
from app.db.models import Approval, WorkflowRun
from app.db.session import session_scope
from app.mcp_client import approvals

log = logging.getLogger("qaforge.workflow")

_executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="wf")
_run_locks: dict[str, threading.Lock] = {}
_cancel_lock = threading.Lock()
_cancelled: set[str] = set()
_checkpointer: Optional[SqliteSaver] = None
_graphs: dict[str, Any] = {}
_builders: dict[str, Callable] = {}


class RunCancelled(Exception):
    """Raised inside a running workflow node when a user terminates the run."""


def is_cancelled(run_id: str) -> bool:
    with _cancel_lock:
        if run_id in _cancelled:
            return True
    with session_scope() as s:
        wr = s.get(WorkflowRun, run_id)
        if wr is not None and wr.status == "cancelled":
            with _cancel_lock:
                _cancelled.add(run_id)
            return True
    return False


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
def gate(state: dict, gate_type: str, title: str, payload: dict, tools: Optional[list[str]] = None) -> tuple[Any, str]:
    """Pause the workflow for a human decision. Idempotent across LangGraph's node re-execution on resume:
    the approval id is derived from the node's input state."""
    if is_cancelled(state["run_id"]):
        raise RunCancelled(state["run_id"])
    seq = (state.get("gate_counts") or {}).get(gate_type, 0)
    apr_id = f"apr_{state['run_id']}_{gate_type}_{seq}"
    with session_scope() as s:
        wr = s.get(WorkflowRun, state["run_id"])
        if wr and wr.status == "cancelled":
            raise RunCancelled(state["run_id"])
        if s.get(Approval, apr_id) is None:
            s.add(Approval(id=apr_id, run_id=state["run_id"], gate=gate_type, title=title,
                           payload={**payload, "tools": tools or []}))
            if wr:
                wr.status, wr.current_step = "waiting_approval", f"gate:{gate_type}"
    decision = interrupt({"approval_id": apr_id, "gate": gate_type})
    return decision, apr_id


def bump(state: dict, gate_type: str) -> dict:
    counts = dict(state.get("gate_counts") or {})
    counts[gate_type] = counts.get(gate_type, 0) + 1
    return counts


def set_step(run_id: str, step: str) -> None:
    if is_cancelled(run_id):
        raise RunCancelled(run_id)
    with session_scope() as s:
        wr = s.get(WorkflowRun, run_id)
        if wr:
            if wr.status == "cancelled":
                raise RunCancelled(run_id)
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
        # nothing is approved by default: the decision has to say something
        if a.gate == "review":
            explicit = any(decision.get(k) for k in ("decisions", "more", "default", "status")) or "approve" in decision
        elif a.gate == "clarify":
            explicit = any(decision.get(k) for k in ("answers", "proceed_with_assumptions", "status")) or "approve" in decision
        elif a.gate == "low_confidence":
            explicit = bool(decision.get("category") or decision.get("status")) or "approve" in decision
        else:
            explicit = "approve" in decision or bool(decision.get("status"))
        if not explicit:
            raise ValueError("Empty decision: say whether you approve or reject")
        a.status = decision.get("status") or ("rejected" if decision.get("approve") is False else "approved")
        a.decision, a.decided_by, a.decided_at = decision, user, utcnow()
        payload_seen = dict(a.payload or {})
        wr = s.get(WorkflowRun, run_id)
        if wr is None or wr.status == "cancelled":
            raise ValueError("Run was terminated")
        workflow, project = wr.workflow, wr.project
        wr.status = "running"
    approvals.seal(approval_id, payload_seen, decision)
    audit(user, "gate_decided", approval_id, {"status": a.status, "gate": a.gate}, run_id=run_id)
    fut = _executor.submit(_execute, workflow, run_id, project, Command(resume={**decision, "decided_by": user}), user)
    if wait:
        fut.result()


def retry(run_id: str, user: str = "tester", wait: bool = False) -> dict:
    """Resume a failed workflow run from its last saved LangGraph checkpoint without re-running completed steps."""
    with session_scope() as s:
        wr = s.get(WorkflowRun, run_id)
        if wr is None:
            raise KeyError(run_id)
        if wr.status != "failed":
            raise ValueError(f"Only failed runs can be retried (run is {wr.status})")
        workflow, project, subject = wr.workflow, wr.project, wr.subject
    cfg = {"configurable": {"thread_id": run_id}}
    snap = graph(workflow).get_state(cfg)
    if not snap.next:
        raise ValueError("This run has no saved step to retry from. Start a new run instead.")
    from_step = ", ".join(str(x) for x in snap.next)
    with _cancel_lock:
        _cancelled.discard(run_id)
    with session_scope() as s:
        wr = s.get(WorkflowRun, run_id)
        if wr is None:
            raise KeyError(run_id)
        if wr.status != "failed":
            raise ValueError(f"Only failed runs can be retried (run is {wr.status})")
        wr.status, wr.error, wr.ended_at = "running", "", None
        wr.current_step = from_step
    audit(user, "workflow_retried", f"{workflow}:{subject}", {"from_step": from_step}, run_id=run_id)
    fut = _executor.submit(_execute, workflow, run_id, project, None, user)
    if wait:
        fut.result()
    return {"ok": True, "run_id": run_id, "status": "running", "from_step": from_step}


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
                with span(f"workflow:{workflow}", "workflow", run_id=run_id,
                          resumed=payload is None or isinstance(payload, Command)):
                    out = g.invoke(payload, cfg)
                snap = g.get_state(cfg)
                if snap.next:
                    status = "waiting_approval"
                result = {k: v for k, v in (out or {}).items() if k in ("summary", "outcome")}
            except RunCancelled:
                status, err = "cancelled", ""
            except Exception as e:  # noqa: BLE001
                log.exception("workflow %s failed", run_id)
                status, err = "failed", f"{type(e).__name__}: {e}"[:2000]
        with session_scope() as s:
            from sqlalchemy import func, select
            from app.db.models import LLMCall
            wr = s.get(WorkflowRun, run_id)
            if wr.status == "cancelled" or is_cancelled(run_id):
                status, err = "cancelled", ""
                for a in s.scalars(select(Approval).where(Approval.run_id == run_id, Approval.status == "pending")):
                    a.status, a.decided_at = "cancelled", wr.ended_at or utcnow()
            wr.status, wr.error = status, err
            wr.tokens, wr.steps = ctx.tokens_used, ctx.steps
            wr.cost_usd = s.scalar(select(func.coalesce(func.sum(LLMCall.cost_usd), 0.0)).where(LLMCall.run_id == run_id)) or 0.0
            if result and status != "cancelled":
                wr.result = {**(wr.result or {}), **result}
            if status in ("completed", "failed", "cancelled"):
                wr.ended_at = wr.ended_at or utcnow()
                if status == "completed":
                    wr.current_step = "done"
                elif status == "cancelled":
                    wr.current_step = "terminated"
        audit("orchestrator", f"workflow_{status}", workflow, {"error": err} if err else {}, run_id=run_id)


def terminate(run_id: str, user: str = "tester") -> dict:
    """Stop a running or waiting_approval workflow run and clear its pending approvals and draft cases."""
    from sqlalchemy import select
    from app.db.models import AgentRun, TestCase
    with _cancel_lock:
        _cancelled.add(run_id)
    now = utcnow()
    cancelled_approvals = 0
    with session_scope() as s:
        wr = s.get(WorkflowRun, run_id)
        if wr is None:
            raise KeyError(run_id)
        if wr.status not in ("running", "waiting_approval"):
            raise ValueError(f"Run is already {wr.status}")
        workflow, subject = wr.workflow, wr.subject
        wr.status = "cancelled"
        wr.current_step = "terminated"
        wr.error = ""
        wr.ended_at = now
        wr.result = {**(wr.result or {}), "outcome": "terminated", "terminated_by": user}
        for a in s.scalars(select(Approval).where(Approval.run_id == run_id, Approval.status == "pending")):
            a.status = "cancelled"
            a.decision = {"status": "cancelled", "terminated_by": user}
            a.decided_by = user
            a.decided_at = now
            cancelled_approvals += 1
        for ar in s.scalars(select(AgentRun).where(AgentRun.run_id == run_id, AgentRun.status == "running")):
            ar.status = "cancelled"
            ar.ended_at = now
        for tc in s.scalars(select(TestCase).where(TestCase.run_id == run_id, TestCase.status == "draft")):
            tc.status = "cancelled"
    audit(user, "workflow_terminated", f"{workflow}:{subject}", {"cancelled_approvals": cancelled_approvals}, run_id=run_id)
    return {"ok": True, "run_id": run_id, "status": "cancelled", "cancelled_approvals": cancelled_approvals}


def recover_interrupted() -> int:
    """Call at startup: a run still marked 'running' lost its thread when the server stopped, so it is marked failed.
    Runs waiting for a person are untouched; they resume from their checkpoint."""
    from sqlalchemy import select
    with session_scope() as s:
        rows = list(s.scalars(select(WorkflowRun).where(WorkflowRun.status == "running")))
        ids = [r.id for r in rows]
        for r in rows:
            r.status, r.ended_at = "failed", utcnow()
            r.error = "Interrupted by a server restart. Start it again."
    for run_id in ids:
        audit("orchestrator", "workflow_failed", run_id, {"error": "interrupted by restart"}, run_id=run_id)
    return len(ids)


def save_result(run_id: str, **kv: Any) -> None:
    with session_scope() as s:
        wr = s.get(WorkflowRun, run_id)
        if wr:
            wr.result = {**(wr.result or {}), **kv}
