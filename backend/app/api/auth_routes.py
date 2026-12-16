"""Sign-in API: status, first-admin set-up, login, MFA, account, sessions and user administration."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel

from app.auth import entra, passwords, service
from app.auth.service import AuthError
from app.core.config import settings
from app.governance.policy import policy
from app.governance.roles import require_role, resolve_user, role_of

router = APIRouter(prefix="/api/auth")


def _ip(request: Request) -> str:
    return request.client.host if request.client else ""


def _ua(request: Request) -> str:
    return request.headers.get("user-agent", "")


def _reply(data: dict, token: Optional[str] = None, status: int = 200) -> JSONResponse:
    resp = JSONResponse(data, status_code=status)
    if token:
        ss = settings.cookie_samesite if settings.cookie_samesite in ("lax", "strict", "none") else "lax"
        resp.set_cookie(service.COOKIE, token, httponly=True, samesite=ss, secure=settings.cookie_secure or ss == "none", path="/",
                        max_age=service.auth_policy()["session_hours"] * 3600)
    return resp


def _need_auth() -> None:
    if not settings.auth_enabled:
        raise HTTPException(409, "Sign-in is switched off (QAFORGE_AUTH=off), so there are no accounts to manage.")


def _session(request: Request) -> dict:
    sess = getattr(request.state, "auth_session", None)
    if not sess:
        raise HTTPException(401, "Sign in to continue.")
    return sess


class SetupIn(BaseModel):
    username: str
    password: str
    display_name: str = ""
    token: str = ""


class LoginIn(BaseModel):
    username: str
    password: str


class CodeIn(BaseModel):
    code: str


class SensitiveIn(BaseModel):
    password: str
    code: str = ""


class PasswordIn(BaseModel):
    current: str
    new: str


class NewUserIn(BaseModel):
    username: str
    display_name: str = ""
    email: str = ""
    role: str = "tester"
    password: str = ""


class UserPatch(BaseModel):
    role: Optional[str] = None
    disabled: Optional[bool] = None
    display_name: Optional[str] = None
    email: Optional[str] = None


# ------------------------------------------------------------------------------------------------ before sign-in
@router.get("/status")
def status() -> dict:
    ap = service.auth_policy()
    return {"auth_enabled": settings.auth_enabled, "needs_setup": settings.auth_enabled and service.needs_setup(),
            "setup_requires_token": bool(settings.bootstrap_token), "password_min_length": ap["password_min_length"],
            "sso_proxy": settings.gov_trust_proxy_user, "entra": settings.auth_enabled and entra.enabled()}


def _web(path: str) -> str:
    return settings.frontend_origin.rstrip("/") + path


@router.get("/entra/start")
def entra_start() -> RedirectResponse:
    """Sends the browser to Microsoft. A short-lived encrypted cookie holds state, nonce and the PKCE verifier."""
    if not settings.auth_enabled or not entra.enabled():
        return RedirectResponse(_web("/login?sso_error=not_configured"), status_code=302)
    url, flow = entra.begin()
    resp = RedirectResponse(url, status_code=302)
    # SameSite=Lax: Microsoft's redirect back is a top-level GET, so the cookie comes with it
    resp.set_cookie(entra.FLOW_COOKIE, flow, httponly=True, samesite="lax", secure=settings.cookie_secure,
                    path="/api/auth/entra", max_age=entra.FLOW_SECONDS)
    return resp


@router.get("/entra/callback")
def entra_callback(request: Request, code: str = "", state: str = "", error: str = "") -> RedirectResponse:
    """Microsoft sends the browser back here. Only a short error code ever goes into the URL, never personal data."""
    def back(err: str) -> RedirectResponse:
        r = RedirectResponse(_web(f"/login?sso_error={err}"), status_code=302)
        r.delete_cookie(entra.FLOW_COOKIE, path="/api/auth/entra")
        return r

    if not settings.auth_enabled or not entra.enabled():
        return back("not_configured")
    if error:                                                     # e.g. the person cancelled, or is not assigned to the app
        return back("cancelled" if error == "access_denied" else "microsoft")
    try:
        claims = entra.finish(request.cookies.get(entra.FLOW_COOKIE, ""), state, code)
        out = service.entra_sign_in(claims, _ip(request), _ua(request))
    except entra.EntraError as e:
        return back(e.code)
    except AuthError as e:
        return back(e.code or "denied")
    resp = RedirectResponse(_web("/"), status_code=302)
    resp.delete_cookie(entra.FLOW_COOKIE, path="/api/auth/entra")
    ss = settings.cookie_samesite if settings.cookie_samesite in ("lax", "strict", "none") else "lax"
    resp.set_cookie(service.COOKIE, out["token"], httponly=True, samesite=ss, secure=settings.cookie_secure or ss == "none", path="/",
                    max_age=service.auth_policy()["session_hours"] * 3600)
    return resp


@router.post("/setup")
def setup(body: SetupIn, request: Request) -> JSONResponse:
    _need_auth()
    local = _ip(request) in ("127.0.0.1", "::1", "localhost", "testclient")
    user = service.setup_first_admin(body.username, body.password, body.display_name, body.token, remote=not local)
    out = service.login(body.username, body.password, _ip(request), _ua(request))
    return _reply({"stage": out["stage"], "user": out["user"], "created": user["username"]}, out["token"])


@router.post("/login")
def login(body: LoginIn, request: Request) -> JSONResponse:
    _need_auth()
    out = service.login(body.username, body.password, _ip(request), _ua(request))
    return _reply({"stage": out["stage"], "user": out["user"], "must_change_password": out["must_change_password"]}, out["token"])


@router.post("/logout")
def logout(request: Request) -> JSONResponse:
    service.logout(request.cookies.get(service.COOKIE, ""))
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(service.COOKIE, path="/")
    return resp


@router.get("/me")
def me(request: Request) -> dict:
    if not settings.auth_enabled:
        u = resolve_user(request)
        role = role_of(u)
        return {"auth_enabled": False, "stage": "active", "username": u, "display_name": u, "role": role,
                "permissions": service.permissions(role), "mfa_enabled": False, "mfa_required": False, "must_change_password": False}
    sess = getattr(request.state, "auth_session", None)
    if not sess:                                             # SSO proxy, API or gate token
        u = resolve_user(request)
        role = role_of(u)
        return {"auth_enabled": True, "stage": "active", "username": u, "display_name": u, "role": role,
                "permissions": service.permissions(role), "mfa_enabled": False, "mfa_required": False, "must_change_password": False,
                "via": "proxy or token"}
    u = sess["user"]
    return {"auth_enabled": True, "stage": sess["stage"], "username": u["username"], "display_name": u["display_name"], "email": u["email"],
            "role": u["role"], "role_source": u["role_source"], "permissions": service.permissions(u["role"]),
            "mfa_enabled": u["mfa_enabled"], "mfa_required": u["mfa_required"], "must_change_password": sess["must_change_password"],
            "session": {"id": sess["id"], "expires_at": sess["expires_at"], "amr": sess["amr"]}}


# --------------------------------------------------------------------------------------------------------- MFA
@router.post("/mfa/verify")
def mfa_verify(body: CodeIn, request: Request) -> JSONResponse:
    sess = _session(request)
    out = service.mfa_verify(sess["id"], body.code, _ip(request), _ua(request))
    return _reply({"stage": "active", "user": out["user"], "must_change_password": out["must_change_password"],
                   "recovery_codes_left": out["recovery_codes_left"]}, out["token"])


@router.get("/mfa/setup")
def mfa_setup(request: Request) -> dict:
    sess = _session(request)
    if sess["stage"] == "mfa_required":
        raise HTTPException(409, "Enter your authenticator code first.")
    return service.mfa_begin_setup(sess["username"])


@router.post("/mfa/enable")
def mfa_enable(body: CodeIn, request: Request) -> JSONResponse:
    sess = _session(request)
    if sess["stage"] == "mfa_required":
        raise HTTPException(409, "Enter your authenticator code first.")
    out = service.mfa_complete_setup(sess["id"], body.code, _ip(request), _ua(request))
    return _reply({"recovery_codes": out["recovery_codes"], "user": out["user"], "stage": "active"}, out["token"])


@router.post("/mfa/disable")
def mfa_disable(body: SensitiveIn, request: Request) -> dict:
    sess = _session(request)
    return service.mfa_disable(sess["username"], body.password, body.code)


@router.post("/mfa/recovery-codes")
def mfa_recovery(body: SensitiveIn, request: Request) -> dict:
    sess = _session(request)
    return {"recovery_codes": service.regenerate_recovery(sess["username"], body.password, body.code)}


# ------------------------------------------------------------------------------------------------------ account
@router.post("/password")
def change_password(body: PasswordIn, request: Request) -> dict:
    sess = _session(request)
    return {"ok": True, "user": service.change_password(sess["username"], body.current, body.new, keep_session_id=sess["id"])}


@router.get("/sessions")
def sessions(request: Request) -> list[dict]:
    sess = _session(request)
    return service.list_sessions(sess["username"], sess["id"])


@router.delete("/sessions/{session_id}")
def end_session(session_id: str, request: Request) -> dict:
    sess = _session(request)
    return {"ok": service.revoke_session(sess["username"], session_id)}


# --------------------------------------------------------------------------- sessions and sign-in events (admin)
@router.get("/admin/sessions")
def all_sessions(request: Request) -> dict:
    require_role(request, "admin_actions")
    if not settings.auth_enabled:
        return {"auth_enabled": False, "sessions": []}
    current = (getattr(request.state, "auth_session", None) or {}).get("id", "")
    return {"auth_enabled": True, "sessions": service.list_all_sessions(current)}


@router.delete("/admin/sessions/{session_id}")
def revoke_any_session(session_id: str, request: Request) -> dict:
    _need_auth()
    actor = require_role(request, "admin_actions")
    if not service.admin_revoke_session(actor, session_id):
        raise HTTPException(404, "That session has already ended.")
    return {"ok": True}


@router.get("/admin/events")
def sign_in_events(request: Request, days: int = 7, limit: int = 200) -> dict:
    require_role(request, "admin_actions")
    return {"auth_enabled": settings.auth_enabled, **service.sign_in_events(max(1, min(days, 90)), max(1, min(limit, 500)))}


# ------------------------------------------------------------------------------------ user administration (admin)
@router.get("/users")
def users(request: Request) -> dict:
    _need_auth()
    require_role(request, "admin_actions")
    return {"users": service.list_users(), "roles": list(service.ROLES), "role_source": service.auth_policy()["role_source"],
            "mfa_required_roles": service.auth_policy()["mfa_required_roles"],
            "assignments": (policy().get("roles") or {}).get("assignments") or {}}


@router.post("/users")
def create_user(body: NewUserIn, request: Request) -> dict:
    _need_auth()
    actor = require_role(request, "admin_actions")
    temp = "" if body.password else passwords.temporary_password()
    u = service.create_user(body.username, body.password or temp, body.display_name, body.email, body.role, created_by=actor, must_change=True)
    return {"user": u, "temporary_password": temp or None}


@router.patch("/users/{username}")
def update_user(username: str, body: UserPatch, request: Request) -> dict:
    _need_auth()
    actor = require_role(request, "admin_actions")
    return service.admin_update(actor, username, body.role, body.disabled, body.display_name, body.email)


@router.post("/users/{username}/reset-password")
def reset_password(username: str, request: Request) -> dict:
    _need_auth()
    return service.admin_reset_password(require_role(request, "admin_actions"), username)


@router.post("/users/{username}/reset-mfa")
def reset_mfa(username: str, request: Request) -> dict:
    _need_auth()
    return service.admin_reset_mfa(require_role(request, "admin_actions"), username)


@router.post("/users/{username}/unlock")
def unlock(username: str, request: Request) -> dict:
    _need_auth()
    return service.admin_unlock(require_role(request, "admin_actions"), username)


@router.post("/users/{username}/revoke-sessions")
def revoke_all(username: str, request: Request) -> dict:
    _need_auth()
    actor = require_role(request, "admin_actions")
    n = service.revoke_sessions(username)
    from app.core.observability import audit
    audit(actor, "sessions_revoked", username, {"count": n})
    return {"revoked": n}


def auth_error_handler(_: Request, exc: AuthError) -> JSONResponse:
    return JSONResponse({"detail": exc.message, "code": exc.code}, status_code=exc.status)
