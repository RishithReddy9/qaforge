"""One log line per request: a request id, who, which workspace, what, the result and how long it took (O6).
Only the path is logged, never the query string or the body."""
from __future__ import annotations

import logging
import time
import uuid

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

log = logging.getLogger("qaforge.request")


class RequestLogMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        request_id = uuid.uuid4().hex[:12]
        started = time.time()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            response.headers["X-Request-ID"] = request_id
            return response
        finally:
            if request.method != "OPTIONS":
                access = request.scope.get("qaforge.access")
                log.info("%s %s %s", request.method, request.url.path, status,
                         extra={"request_id": request_id, "user": getattr(access, "user", "") or getattr(request.state, "auth_user", "") or "-",
                                "workspace": getattr(access, "active", "") or "-", "status": status, "ms": int((time.time() - started) * 1000)})
