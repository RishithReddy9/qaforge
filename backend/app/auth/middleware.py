"""Guards every /api route: needs a signed-in session, MFA completed, and (for cookie sessions) the CSRF header.

Not guarded: /health, the sign-in and set-up endpoints, CI webhooks from this machine (or with QAFORGE_WEBHOOK_TOKEN), release
gate calls that carry QAFORGE_GATE_TOKEN, and calls that carry QAFORGE_API_TOKEN (IDE plugin, scripts)."""
from __future__ import annotations

import hmac
import re

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from app.auth import service
from app.core.config import settings

OPEN = {"/api/auth/status", "/api/auth/login", "/api/auth/setup"}
ANY_STAGE = {"/api/auth/me", "/api/auth/logout"}            # a half-signed-in session may call these
# ... and only these MFA steps: /mfa/disable and /mfa/recovery-codes need a fully signed-in session
MFA_STEPS = {"/api/auth/mfa/verify", "/api/auth/mfa/setup", "/api/auth/mfa/enable"}
# approval decisions and test results are for people, never for a token
DECIDE = re.compile(r"^/api/(approvals/[^/]+/decide|tests/results)/?$")
GATE_CI = {"/api/gate/evaluate", "/api/gate/check"}
SAFE = {"GET", "HEAD", "OPTIONS"}
LOCAL = {"127.0.0.1", "::1", "localhost", "testclient"}


def _bearer(request: Request) -> str:
    return request.headers.get("authorization", "").removeprefix("Bearer ").strip()


def _eq(a: str, b: str) -> bool:
    return bool(a) and bool(b) and hmac.compare_digest(a, b)


def _deny(status: int, detail: str, code: str = "") -> JSONResponse:
    return JSONResponse({"detail": detail, "code": code}, status_code=status)


class AuthMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        if not settings.auth_enabled or not path.startswith("/api") or request.method == "OPTIONS" or path in OPEN:
            return await call_next(request)

        # machine callers with their own secret
        token = _bearer(request) or request.headers.get("x-qaforge-gate-token", "")
        who = request.headers.get("x-qaforge-user", "")
        if path in GATE_CI and _eq(token, __import__("os").getenv("QAFORGE_GATE_TOKEN", "")):
            request.state.auth_user = f"ci:{who}" if who and who != "ci" else "ci"
            request.state.machine = "ci"
            return await call_next(request)
        if _eq(token, settings.api_token):
            if DECIDE.match(path):
                return _deny(403, "A person must do this: sign in to QAForge.", "person_required")
            # the name is only a label for the audit log: prefixed so it can never pick up a real person's role
            request.state.auth_user = f"service:{who}" if who else "service"
            request.state.machine = "service"
            return await call_next(request)
        if path.startswith("/api/webhooks/"):
            host = request.client.host if request.client else ""
            if _eq(token, settings.webhook_token) or _eq(request.headers.get("x-qaforge-webhook-token", ""), settings.webhook_token) \
                    or (not settings.webhook_token and host in LOCAL):
                request.state.auth_user = "ci-webhook"
                request.state.machine = "webhook"
                return await call_next(request)
            return _deny(401, "Webhook token missing or wrong (QAFORGE_WEBHOOK_TOKEN).")

        # SSO in front of QAForge: the proxy has already authenticated the person (MFA is the identity provider's job)
        if settings.gov_trust_proxy_user:
            for h in ("x-authenticated-user", "x-forwarded-user", "x-forwarded-email"):
                v = request.headers.get(h)
                if v:
                    request.state.auth_user = v
                    return await call_next(request)

        sess = service.session_from_token(request.cookies.get(service.COOKIE, ""))
        if not sess:
            return _deny(401, "Sign in to continue.", "unauthenticated")
        request.state.auth_session = sess
        if sess["stage"] != "active":
            if path in ANY_STAGE or path in MFA_STEPS:
                request.state.auth_user = sess["username"]
                return await self._csrf_then(request, call_next)
            return _deny(401, "Finish signing in (authenticator code).", sess["stage"])
        if sess["must_change_password"] and not (path in ANY_STAGE or path == "/api/auth/password"):
            return _deny(403, "You must choose a new password before continuing.", "must_change_password")
        request.state.auth_user = sess["username"]
        return await self._csrf_then(request, call_next)

    async def _csrf_then(self, request: Request, call_next):
        if request.method not in SAFE and request.headers.get("x-qaforge-csrf") != "1":
            return _deny(403, "Missing CSRF header.", "csrf")
        return await call_next(request)
