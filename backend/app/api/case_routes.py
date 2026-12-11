"""The test case library: what exists, what passed, and recording results."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.db.models import WorkflowRun
from app.db.session import session_scope
from app.governance.roles import resolve_user
from app.testing import library
from app.workflows import engine
from app.workspaces import context as wsx

router = APIRouter(prefix="/api/tests")


class ResultIn(BaseModel):
    case_ids: list[str] = Field(min_length=1, max_length=200)
    status: str
    notes: str = Field(default="", max_length=2000)


def _wrap(fn, *a):
    try:
        return fn(*a)
    except library.LibraryError as e:
        raise HTTPException(e.status, str(e))


@router.get("")
def list_cases() -> dict:
    project = wsx.current()
    rows = library.cases(project)
    return {"cases": rows, "summary": library.summary(project, rows)}


@router.post("/results")
def record(body: ResultIn, request: Request) -> dict:
    """Any member of the workspace may record a result; the name comes from their session and it is audited."""
    return {"recorded": _wrap(library.record, wsx.current(), body.case_ids, body.status, body.notes, resolve_user(request))}


@router.post("/{case_id}/reviewed")
def reviewed(case_id: str, request: Request) -> dict:
    _wrap(library.mark_reviewed, wsx.current(), case_id, resolve_user(request))
    return {"ok": True}


@router.post("/{case_id}/bug")
def bug(case_id: str, request: Request) -> dict:
    """Draft a bug report from a failed manual result. It is filed only after a person approves the draft."""
    project, user = wsx.current(), resolve_user(request)
    case = next((c for c in library.cases(project) if c["case_id"] == case_id), None)
    if case is None:
        raise HTTPException(404, "test case not found in this workspace")
    last = case["last"]
    if not last or last["source"] != "manual" or last["status"] != "failed":
        raise HTTPException(409, "A bug report starts from a failed result that a person recorded.")
    with session_scope() as s:
        open_run = s.scalar(select(WorkflowRun.id).where(
            WorkflowRun.project == project, WorkflowRun.workflow == "manual_bug", WorkflowRun.subject == case["id"],
            WorkflowRun.status.in_(["running", "waiting_approval"])))
    if open_run:
        return {"run_id": open_run}
    state = {"case": {"id": case["id"], "title": case["title"], "steps": case["steps"], "expected": case["expected"],
                      "module": case["module"], "story_key": (case["story"] or {}).get("key", "")},
             "notes": last["notes"], "reporter": last["by"]}
    return {"run_id": engine.start("manual_bug", project, case["id"], state, user=user)}


@router.get("/{case_id}/history")
def history(case_id: str) -> list[dict]:
    return _wrap(library.history, wsx.current(), case_id)
