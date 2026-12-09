"""AI testing endpoints."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select

from app.aitest import library, runner, targets
from app.aitest.designer import AiTestDesigner
from app.core.config import settings
from app.core.observability import audit
from app.db.base import utcnow
from app.db.models import AiCase, AiTarget, AiTestRun
from app.db.session import session_scope
from app.governance.roles import require_role, resolve_user

router = APIRouter(prefix="/api/ai-testing")


class TargetIn(BaseModel):
    name: str
    kind: str = "http"
    purpose: str = ""
    config: dict = {}
    pass_threshold: float = 0.9


def _t(t: AiTarget) -> dict:
    cfg = dict(t.config or {})
    if "headers" in cfg:
        cfg["headers"] = {k: v for k, v in cfg["headers"].items()}       # values are ${ENV} placeholders, never secrets
    return {"id": t.id, "name": t.name, "kind": t.kind, "purpose": t.purpose, "config": cfg, "approved": t.approved,
            "approved_by": t.approved_by, "pass_threshold": t.pass_threshold, "created_by": t.created_by,
            "created_at": t.created_at.isoformat()}


@router.get("/targets")
def list_targets() -> list[dict]:
    with session_scope() as s:
        out = []
        for t in s.scalars(select(AiTarget).order_by(AiTarget.created_at.desc())):
            d = _t(t)
            last = s.scalar(select(AiTestRun).where(AiTestRun.target_id == t.id).order_by(AiTestRun.started_at.desc()).limit(1))
            d["last_run"] = ({"id": last.id, "verdict": last.verdict, "status": last.status, "pass_rate": last.pass_rate,
                              "started_at": last.started_at.isoformat()} if last else None)
            out.append(d)
        return out


@router.post("/targets")
def create_target(body: TargetIn, request: Request) -> dict:
    user = resolve_user(request)
    try:
        cfg = targets.validate_config(body.kind, body.config)
    except targets.TargetError as e:
        raise HTTPException(422, str(e))
    with session_scope() as s:
        t = AiTarget(name=body.name.strip()[:120] or "AI app", kind=body.kind, purpose=body.purpose[:4000], config=cfg,
                     approved=body.kind in ("demo", "askqa"), approved_by="built-in" if body.kind in ("demo", "askqa") else None,
                     pass_threshold=min(1.0, max(0.0, body.pass_threshold)), created_by=user)
        s.add(t)
        s.flush()
        d = _t(t)
    audit(user, "ai_target_created", d["name"], {"kind": body.kind})
    return d


@router.patch("/targets/{tid}")
def update_target(tid: str, body: TargetIn, request: Request) -> dict:
    user = resolve_user(request)
    with session_scope() as s:
        t = s.get(AiTarget, tid)
        if t is None:
            raise HTTPException(404, "target not found")
        try:
            cfg = targets.validate_config(t.kind, body.config or t.config)
        except targets.TargetError as e:
            raise HTTPException(422, str(e))
        changed = cfg != (t.config or {})
        t.name, t.purpose, t.config = body.name or t.name, body.purpose, cfg
        t.pass_threshold = min(1.0, max(0.0, body.pass_threshold))
        if changed and t.kind == "http":
            t.approved, t.approved_by = False, None            # a changed endpoint must be approved again
        d = _t(t)
    audit(user, "ai_target_updated", d["name"], {"reapproval_needed": changed and d["kind"] == "http"})
    return d


@router.post("/targets/{tid}/approve")
def approve_target(tid: str, request: Request) -> dict:
    user = require_role(request, "governance_approvers")
    with session_scope() as s:
        t = s.get(AiTarget, tid)
        if t is None:
            raise HTTPException(404, "target not found")
        t.approved, t.approved_by = True, user
        name = t.name
    audit(user, "ai_target_approved", name, {})
    return {"ok": True}


@router.get("/library")
def get_library() -> dict:
    cases = library.library_cases()
    by: dict[str, int] = {}
    for c in cases:
        by[c["category"]] = by.get(c["category"], 0) + 1
    return {"total": len(cases), "by_category": by,
            "cases": [{k: c[k] for k in ("id", "category", "title", "severity")} for c in cases]}


@router.get("/targets/{tid}/cases")
def target_cases(tid: str) -> dict:
    with session_scope() as s:
        rows = s.scalars(select(AiCase).where(AiCase.target_id == tid).order_by(AiCase.created_at.desc()))
        return {"custom": [{"id": r.id, "status": r.status, "source": r.source, **r.spec} for r in rows]}


class CaseIn(BaseModel):
    category: str = "functional"
    title: str
    prompt: str = ""
    variants: list[str] = []
    checks: list[dict] = []
    severity: str = "medium"


@router.post("/targets/{tid}/cases")
def add_case(tid: str, body: CaseIn, request: Request) -> dict:
    user = resolve_user(request)
    spec = library.sanitize_spec(body.model_dump())
    if spec is None:
        raise HTTPException(422, "a case needs a prompt and at least one valid check")
    with session_scope() as s:
        if s.get(AiTarget, tid) is None:
            raise HTTPException(404, "target not found")
        row = AiCase(target_id=tid, spec=spec, status="accepted", source="manual", decided_by=user)
        s.add(row)
        s.flush()
        return {"id": row.id, **spec}


@router.post("/targets/{tid}/generate")
def generate(tid: str, request: Request) -> dict:
    user = resolve_user(request)
    with session_scope() as s:
        t = s.get(AiTarget, tid)
        if t is None:
            raise HTTPException(404, "target not found")
        name, purpose = t.name, t.purpose
    proposed = AiTestDesigner(settings.default_project).propose(tid, name, purpose)
    audit(user, "ai_cases_proposed", name, {"count": len(proposed)})
    return {"proposed": proposed}


class CaseDecision(BaseModel):
    accept: bool


@router.post("/cases/{cid}/decision")
def decide_case(cid: str, body: CaseDecision, request: Request) -> dict:
    user = resolve_user(request)
    with session_scope() as s:
        c = s.get(AiCase, cid)
        if c is None:
            raise HTTPException(404, "case not found")
        c.status, c.decided_by = ("accepted" if body.accept else "rejected"), user
    return {"ok": True}


class RunIn(BaseModel):
    categories: Optional[list[str]] = None
    deep: bool = False


@router.post("/targets/{tid}/run")
def run(tid: str, body: RunIn, request: Request) -> dict:
    user = resolve_user(request)
    try:
        rid = runner.start_run(tid, user, body.categories, body.deep)
    except KeyError:
        raise HTTPException(404, "target not found")
    except PermissionError as e:
        raise HTTPException(409, str(e))
    return {"run_id": rid}


@router.get("/runs")
def runs(target_id: Optional[str] = None, limit: int = 30) -> list[dict]:
    with session_scope() as s:
        q = select(AiTestRun).order_by(AiTestRun.started_at.desc()).limit(limit)
        if target_id:
            q = select(AiTestRun).where(AiTestRun.target_id == target_id).order_by(AiTestRun.started_at.desc()).limit(limit)
        ids = [r.id for r in s.scalars(q)]
    return [runner.run_dict(i, with_results=False) for i in ids]


@router.get("/runs/{rid}")
def get_run(rid: str) -> dict:
    try:
        return runner.run_dict(rid)
    except KeyError:
        raise HTTPException(404, "run not found")
