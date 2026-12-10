"""Release gate API: evaluate a change, list runs, override a block, ask for a verdict."""
from __future__ import annotations

import hmac
import os
from typing import Optional

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel

from app.gate import service
from app.governance.roles import require_role, resolve_user
from app.workspaces import context as wsx

router = APIRouter(prefix="/api/gate")


def _ci_auth(request: Request) -> None:
    """If QAFORGE_GATE_TOKEN is set, pipelines must present it. Without it the endpoints rely on the network."""
    token = os.getenv("QAFORGE_GATE_TOKEN", "")
    if not token:
        return
    given = request.headers.get("authorization", "").removeprefix("Bearer ").strip() or request.headers.get("x-qaforge-gate-token", "")
    if not hmac.compare_digest(given, token):
        raise HTTPException(401, "gate token missing or wrong")


class EvalIn(BaseModel):
    facts: dict
    project: Optional[str] = None
    pr: str = ""
    base_ref: str = ""
    head_ref: str = ""


class LocalIn(BaseModel):
    repo: str = ""
    base: str = "HEAD~1"
    head: str = "HEAD"


class OverrideIn(BaseModel):
    reason: str


def _wrap(fn, *a, **k):
    try:
        return fn(*a, **k)
    except service.GateError as e:
        raise HTTPException(422, str(e))


@router.get("/policy")
def policy() -> dict:
    return service.gate_policy()


@router.post("/evaluate")
def evaluate(body: EvalIn, request: Request) -> dict:
    _ci_auth(request)
    # a pipeline (gate token) may name any workspace; a person only one they belong to
    project = wsx.check(body.project.strip().upper(), "No such workspace") if body.project else wsx.current()
    return _wrap(service.evaluate, project, body.facts, resolve_user(request), body.pr, body.base_ref, body.head_ref)


@router.post("/evaluate-local")
def evaluate_local(body: LocalIn, request: Request) -> dict:
    """Evaluate the workspace's repository on the QAForge server (an admin may name another folder)."""
    user = require_role(request, "release_approvers")         # reads a folder on the server
    project = wsx.current()
    acc = wsx.access()
    if body.repo and acc is not None and not acc.everything:
        raise HTTPException(403, "Only an admin can evaluate a folder other than the workspace's source folder.")
    repo = body.repo or str(wsx.source_dir(project) or "")
    if not repo:
        raise HTTPException(422, "This workspace has no source folder yet.")
    facts = _wrap(service.collect_local, repo, body.base, body.head)
    return _wrap(service.evaluate, project, facts, user, "", body.base, body.head)


@router.get("/runs")
def runs(limit: int = 30) -> list[dict]:
    return service.runs(wsx.current(), min(max(limit, 1), 100))


@router.get("/runs/{run_id}")
def run(run_id: str) -> dict:
    d = _wrap(service.get, run_id)
    wsx.check(d["project"], "run not found")
    return d


@router.post("/runs/{run_id}/override")
def override(run_id: str, body: OverrideIn, request: Request) -> dict:
    user = require_role(request, "release_approvers")
    run(run_id)                                               # membership check
    return _wrap(service.override, run_id, user, body.reason)


@router.get("/check")
def check(request: Request, head: str = Query(pattern=r"^[0-9a-fA-F]{7,64}$"), project: str = "") -> dict:
    _ci_auth(request)
    key = wsx.check(project.strip().upper(), "No such workspace") if project else wsx.current()
    return service.check(key, head)
