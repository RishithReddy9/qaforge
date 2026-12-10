"""Membership is enforced here, for every /api request, after AuthMiddleware has established who is calling.

The browser sends the workspace it wants in X-QAForge-Workspace. It is only honoured if the person is a member
(admins: any workspace). Handlers then read it with `context.current()` and check every object with `context.check()`."""
from __future__ import annotations

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from app.core.config import settings
from app.core.observability import guardrail_event
from app.workspaces import context, service

HEADER = "x-qaforge-workspace"
# these work without a workspace, and must not fail when the browser still remembers one the person lost
EXEMPT = ("/api/auth/", "/api/workspaces")


def access_for(request: Request, requested: str) -> context.Access:
    from app.governance.roles import resolve_user, role_of

    user = resolve_user(request)
    machine = getattr(request.state, "machine", "")
    if not settings.auth_enabled or machine in ("ci", "webhook"):
        everything, keys = True, set()
    elif machine == "service":
        everything, keys = False, {settings.default_project}      # the IDE token sees the default workspace only
    elif role_of(user) == "admin":
        everything, keys = True, set()
    else:
        everything, keys = False, service.keys_for(user)

    if requested and (everything or requested in keys):
        active = requested
    elif settings.default_project in keys or everything:
        active = settings.default_project
        known = service.all_keys()
        if known and active not in known:
            active = known[0]
    else:
        active = min(keys) if keys else None
    return context.Access(user=user, keys=frozenset(keys), everything=everything, active=active)


class WorkspaceMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        if not path.startswith("/api") or request.method == "OPTIONS" or path in ("/api/auth/status", "/api/auth/login", "/api/auth/setup"):
            return await call_next(request)
        requested = request.headers.get(HEADER, "").strip().upper()[:20]
        exempt = path.startswith(EXEMPT)
        acc = access_for(request, "" if exempt else requested)
        if requested and not exempt and not acc.allows(requested):
            guardrail_event("action", "workspace_membership", "blocked", {"user": acc.user, "workspace": requested, "path": path})
            return JSONResponse({"detail": "You are not a member of that workspace.", "code": "workspace_forbidden"}, status_code=403)
        with context.request_access(acc):
            return await call_next(request)
