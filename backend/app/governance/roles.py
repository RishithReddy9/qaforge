"""Roles and gate permissions.

Who the user is comes from, in this order:
  1. QAFORGE_AUTH=on (default): the signed-in session (password + authenticator code). The name in headers or request bodies
     is ignored, so nobody can act as someone else. Roles are enforced automatically.
  2. QAFORGE_AUTH=off (local demos only): a self-asserted name, or with GOV_TRUST_PROXY_USER=true an identity header set by
     YOUR SSO / reverse proxy (X-Authenticated-User / X-Forwarded-User). Enforcement then needs GOV_ENFORCE_ROLES=true.
The role is whatever governance says: policy.yaml 'assignments' first, then the role an admin set in the Users page
(unless auth.role_source is policy_only), then default_role."""
from __future__ import annotations

from typing import Optional

from fastapi import HTTPException, Request

from app.core.config import settings
from app.core.observability import audit
from app.governance.policy import policy

RANK = {"tester": 1, "lead": 2, "admin": 3}


def person(name: str) -> str:
    """The human behind a prefixed name in an older record ('service:asha' -> 'asha'), so four-eyes still sees one person."""
    return (name or "").removeprefix("service:").removeprefix("ci:")


def role_of(user: str) -> str:
    r = policy().get("roles", {})
    assigned = (r.get("assignments") or {}).get(user)
    if assigned:
        return assigned
    if settings.auth_enabled:
        from app.auth import service
        role = service.effective_role(user, service.db_role(user))[0]
        if role in RANK:
            return role
    return r.get("default_role", "tester")


def enforced() -> bool:
    return settings.gov_enforce_roles or settings.auth_enabled


def resolve_user(request: Optional[Request], claimed: str = "") -> str:
    """Signed-in session (when auth is on) > proxy identity (if trusted) > X-QAForge-User header > body name > anonymous."""
    if request is not None:
        if settings.auth_enabled:
            return getattr(request.state, "auth_user", None) or "anonymous"
        if settings.gov_trust_proxy_user:
            for h in ("x-authenticated-user", "x-forwarded-user", "x-forwarded-email"):
                v = request.headers.get(h)
                if v:
                    return v
        v = request.headers.get("x-qaforge-user")
        if v:
            return v
    return claimed or "anonymous"


def _allowed(role: str, allowed_roles: list[str]) -> bool:
    return role in (allowed_roles or [])


def authorize_gate(user: str, gate: str, run_started_by: str = "") -> tuple[bool, str]:
    r = policy().get("roles", {})
    role = role_of(user)
    allowed = (r.get("gate_permissions") or {}).get(gate)
    if allowed is not None and not _allowed(role, allowed):
        return False, f"role '{role}' may not decide '{gate}' gates (allowed: {', '.join(allowed)})"
    if gate in (r.get("four_eyes_gates") or []) and run_started_by and person(user) == person(run_started_by):
        return False, f"'{gate}' needs a second person: {user} started this run and cannot approve it"
    return True, ""


def can_decide(user: str, gate: str, run_started_by: str = "") -> tuple[bool, str]:
    """What the UI asks before showing approve buttons. Always true when roles are not enforced (demo mode)."""
    if not enforced():
        return True, ""
    return authorize_gate(user, gate, run_started_by)


def authorize_gate_or_403(user: str, gate: str, run_started_by: str, target: str) -> None:
    ok, why = authorize_gate(user, gate, run_started_by)
    if ok:
        return
    audit(user, "authorization_denied" if enforced() else "authorization_would_deny", target, {"gate": gate, "reason": why})
    if enforced():
        raise HTTPException(403, why)


def has_permission(request: Request, permission: str) -> bool:
    """For deciding what to show. True when roles are not enforced. Use require_role() to refuse a request."""
    if not enforced():
        return True
    return _allowed(role_of(resolve_user(request)), policy().get("roles", {}).get(permission, []))


def require_role(request: Request, permission: str) -> str:
    """permission is a key under roles in policy.yaml: admin_actions | governance_approvers."""
    user = resolve_user(request)
    allowed = policy().get("roles", {}).get(permission, [])
    role = role_of(user)
    if not _allowed(role, allowed):
        audit(user, "authorization_denied" if enforced() else "authorization_would_deny", permission, {"role": role})
        if enforced():
            raise HTTPException(403, f"role '{role}' may not do this (needs one of: {', '.join(allowed)})")
    return user
