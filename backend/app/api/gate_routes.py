"""Release gate API: evaluate a change, list runs, override a block, ask for a verdict."""
from __future__ import annotations

import hmac
import os
from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from app.core.config import settings
from app.gate import service
from app.governance.roles import require_role, resolve_user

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
    return _wrap(service.evaluate, body.project or settings.default_project, body.facts, resolve_user(request), body.pr, body.base_ref, body.head_ref)


@router.post("/evaluate-local")
def evaluate_local(body: LocalIn, request: Request) -> dict:
    """Evaluate a repository that sits on the QAForge server (the sample app unless a folder is given)."""
    user = resolve_user(request)
    facts = _wrap(service.collect_local, body.repo or str(settings.sample_app_dir), body.base, body.head)
    return _wrap(service.evaluate, settings.default_project, facts, user, "", body.base, body.head)


@router.get("/runs")
def runs(limit: int = 30) -> list[dict]:
    return service.runs(settings.default_project, min(max(limit, 1), 100))


@router.get("/runs/{run_id}")
def run(run_id: str) -> dict:
    return _wrap(service.get, run_id)


@router.post("/runs/{run_id}/override")
def override(run_id: str, body: OverrideIn, request: Request) -> dict:
    user = require_role(request, "release_approvers")
    return _wrap(service.override, run_id, user, body.reason)


@router.get("/check")
def check(head: str, request: Request) -> dict:
    _ci_auth(request)
    return service.check(settings.default_project, head)
