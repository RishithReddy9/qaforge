"""The test case library: what exists, what passed, and recording results."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.governance.roles import resolve_user
from app.testing import library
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


@router.get("/{case_id}/history")
def history(case_id: str) -> list[dict]:
    return _wrap(library.history, wsx.current(), case_id)
