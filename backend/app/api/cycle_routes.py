"""Test cycles: create, assign, record results, sign off."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.governance.roles import require_role, resolve_user
from app.testing import cycles, library
from app.workspaces import context as wsx

router = APIRouter(prefix="/api/cycles")


class CycleIn(BaseModel):
    name: str = Field(max_length=120)
    release: str = Field(default="", max_length=60)
    case_ids: list[str] = Field(min_length=1, max_length=500)
    assignee: str = Field(default="", max_length=80)


class AssignIn(BaseModel):
    case_ids: list[str] = Field(min_length=1, max_length=500)
    assignee: str = Field(max_length=80)


class ResultIn(BaseModel):
    case_ids: list[str] = Field(min_length=1, max_length=200)
    status: str
    notes: str = Field(default="", max_length=2000)


class SignIn(BaseModel):
    note: str = Field(default="", max_length=2000)


def _wrap(fn, *a):
    try:
        return fn(*a)
    except library.LibraryError as e:
        raise HTTPException(e.status, str(e))


@router.get("")
def list_cycles() -> list[dict]:
    return cycles.all_cycles(wsx.current())


@router.post("")
def create(body: CycleIn, request: Request) -> dict:
    return _wrap(cycles.create, wsx.current(), body.name, body.release, body.case_ids, body.assignee, resolve_user(request))


@router.put("/{cycle_id}/assign")
def assign(cycle_id: str, body: AssignIn, request: Request) -> dict:
    return _wrap(cycles.assign, wsx.current(), cycle_id, body.case_ids, body.assignee, resolve_user(request))


@router.post("/{cycle_id}/results")
def results(cycle_id: str, body: ResultIn, request: Request) -> dict:
    return _wrap(cycles.record, wsx.current(), cycle_id, body.case_ids, body.status, body.notes, resolve_user(request))


@router.post("/{cycle_id}/signoff")
def sign_off(cycle_id: str, body: SignIn, request: Request) -> dict:
    user = require_role(request, "release_approvers")
    return _wrap(cycles.sign_off, wsx.current(), cycle_id, body.note, user)
