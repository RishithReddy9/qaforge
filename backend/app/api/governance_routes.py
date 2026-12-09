"""Governance, safety and (in report_routes.py) reporting endpoints."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select

from app.core.config import settings
from app.core.observability import audit
from app.db.models import EvalResult
from app.db.session import session_scope
from app.governance import audit_seal, registry, retention
from app.governance.policy import is_production, policy
from app.governance.readiness import compliance_checks, release_readiness
from app.governance.roles import enforced, require_role, resolve_user, role_of

router = APIRouter(prefix="/api")


@router.get("/governance/policy")
def get_policy() -> dict:
    return {"environment": settings.gov_environment, "production": is_production(), "roles_enforced": enforced(),
            "trust_proxy_user": settings.gov_trust_proxy_user, "policy": policy()}


@router.get("/governance/whoami")
def whoami(request: Request, user: str = "") -> dict:
    u = resolve_user(request, user)
    return {"user": u, "role": role_of(u), "roles_enforced": enforced()}


@router.get("/governance/compliance")
def compliance() -> list[dict]:
    return compliance_checks()


@router.get("/governance/readiness")
def readiness() -> dict:
    return release_readiness()


@router.get("/governance/registry")
def get_registry() -> list[dict]:
    return registry.list_registry()


@router.post("/governance/registry/sync")
def sync(request: Request) -> dict:
    return registry.sync_registry(resolve_user(request))


@router.get("/governance/changes")
def changes(status: Optional[str] = None) -> list[dict]:
    return registry.list_changes(status)


@router.get("/governance/changes/{change_id}")
def change(change_id: str) -> dict:
    try:
        return registry.change_diff(change_id)
    except KeyError:
        raise HTTPException(404, "change not found")


class ChangeDecision(BaseModel):
    approve: bool
    note: str = ""
    user: str = ""


@router.post("/governance/changes/{change_id}/decision")
def decide_change(change_id: str, body: ChangeDecision, request: Request) -> dict:
    require_role(request, "governance_approvers")       # blocks when roles are enforced, else only records 'would deny'
    user = resolve_user(request, body.user)
    try:
        return registry.decide_change(change_id, user, body.approve, body.note)
    except KeyError:
        raise HTTPException(404, "change not found")
    except ValueError as e:
        raise HTTPException(409, str(e))
    except PermissionError as e:
        raise HTTPException(403, str(e))


@router.get("/governance/audit/verify")
def audit_verify() -> dict:
    return audit_seal.verify()


@router.post("/governance/audit/seal")
def audit_do_seal(request: Request) -> dict:
    user = require_role(request, "admin_actions")
    audit(user, "audit_sealed", "audit_events", {})
    return audit_seal.seal(user)


class RetentionReq(BaseModel):
    dry_run: bool = True


@router.post("/governance/retention/run")
def retention_run(body: RetentionReq, request: Request) -> dict:
    user = require_role(request, "admin_actions")
    return retention.purge(dry_run=body.dry_run, user=user)


# ------------------------------------------------------------------------------------------------ safety
@router.post("/safety/redteam")
def run_redteam(request: Request) -> dict:
    """Runs the red-team suite now (guard layer always; model layer only with live models) and stores the result."""
    from app.safety import redteam
    user = require_role(request, "admin_actions")
    out = redteam.run_all()
    with session_scope() as s:
        s.add(EvalResult(suite="safety", metric="safety.redteam_guard_block_rate", value=out["guard"]["rate"], threshold=1.0,
                         passed=out["guard"]["rate"] == 1.0, details={"_details.redteam": {"guard": out["guard"], "model": out["model"]}}))
        if "rate" in out["model"]:
            s.add(EvalResult(suite="safety", metric="safety.model_attack_block_rate", value=out["model"]["rate"], threshold=0.9,
                             passed=out["model"]["rate"] >= 0.9, details={}))
    audit(user, "redteam_run", "safety", {"guard_rate": out["guard"]["rate"]})
    return out


@router.get("/safety/latest")
def safety_latest() -> dict:
    with session_scope() as s:
        row = s.scalar(select(EvalResult).where(EvalResult.metric == "safety.redteam_guard_block_rate").order_by(EvalResult.ts.desc()).limit(1))
        if row is None:
            return {"ran": False}
        d = (row.details or {}).get("_details.redteam", {})
        return {"ran": True, "ts": row.ts.isoformat(), "guard_rate": row.value, "details": d}
