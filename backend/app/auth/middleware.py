"""Guards every /api route: needs a signed-in session, MFA completed, and the CSRF header.

Not guarded: /health and the sign-in and set-up endpoints. There are no machine tokens and no webhooks."""
from __future__ import annotations


from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from app.auth import service
from app.core.config import settings

OPEN = {"/api/auth/status", "/api/auth/login", "/api/auth/setup",
        "/api/auth/entra/start", "/api/auth/entra/callback"}         # Microsoft sign-in: both are top-level GET navigations
ANY_STAGE = {"/api/auth/me", "/api/auth/logout"}            # a half-signed-in session may call these
# ... and only these MFA steps: /mfa/disable and /mfa/recovery-codes need a fully signed-in session
MFA_STEPS = {"/api/auth/mfa/verify", "/api/auth/mfa/setup", "/api/auth/mfa/enable"}
SAFE = {"GET", "HEAD", "OPTIONS"}

def _deny(status: int, detail: str, code: str = "") -> JSONResponse:
    return JSONResponse({"detail": detail, "code": code}, status_code=status)


class AuthMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        if not settings.auth_enabled or not path.startswith("/api") or request.method == "OPTIONS" or path in OPEN:
            return await call_next(request)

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
