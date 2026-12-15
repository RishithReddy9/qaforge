"""QAForge API entry point:  uvicorn app.main:app --port 8000  (run from backend/)."""
from __future__ import annotations

import logging
import threading
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.onboarding_routes import router as onboarding_router
from app.api.connections_routes import router as conn_router
from app.api.gate_routes import router as gate_router
from app.api.auth_routes import router as auth_router, auth_error_handler
from app.api.case_routes import router as case_router
from app.auth.middleware import AuthMiddleware
from app.auth.service import AuthError, bootstrap_from_env
from app.api.governance_routes import router as gov_router
from app.api.report_routes import router as report_router
from app.connections.persistence import ConnectionStoreError
from app.api.routes import router
from app.api.work_routes import router as work_router
from app.api.workspace_routes import router as workspace_router
from app.workspaces.middleware import WorkspaceMiddleware
from app.core.config import settings
from app.core.observability import setup_logging
from app.db.session import init_db
from app.llm import pricing
from app.llm.gateway import ContentBlocked
from app.rag.azure_search import SearchUnavailable
from app.safety.nemo import SafetyUnavailable
from app.sync import service as sync
from app.workspaces import service as workspaces
from app.workflows import automation, engine, failure_triage, story_to_tests  # noqa: F401  (register workflows)
from app.workspaces import context as wsx

log = logging.getLogger("qaforge")


_stop = threading.Event()


def _ci_poller() -> None:
    """Cloud CI cannot reach us: look for new finished runs and changed pull requests every CI_POLL_SECONDS. Runs always, so a
    workspace connected after startup is picked up without a restart."""
    from app.services.ops import poll_ci_once
    from app.work import pulls, service as work
    time.sleep(15)                       # let the first sync finish
    while not _stop.is_set():
        for key in workspaces.all_keys(configured_only=True):
            if not wsx.mapping(key).get("github_repo"):
                continue
            for name, job in (("CI results", poll_ci_once), ("pull requests", pulls.poll)):
                try:
                    with wsx.use(key):
                        job(key)
                    work.job_ok(f"{name} ({key})")
                except Exception as e:  # noqa: BLE001
                    log.warning("%s poll %s failed (will retry): %s", name, key, e)
                    work.job_failed(f"{name} ({key})", str(e))
        for key in workspaces.all_keys(configured_only=True):
            try:
                work.announce_waiting(key)
                work.snapshot_stories(key)
            except Exception as e:  # noqa: BLE001
                log.warning("story check %s failed: %s", key, e)
        _stop.wait(max(15, settings.ci_poll_seconds))


def _housekeeping() -> None:
    """Hourly: detect changes to registered artifacts; daily: optional retention purge; seal the audit chain."""
    from app.governance import audit_seal, registry, retention
    from app.governance.policy import policy
    time.sleep(20)
    last_purge = 0.0
    while not _stop.is_set():
        try:
            registry.sync_registry()
            audit_seal.seal()
            if policy().get("retention_autorun") and time.time() - last_purge > 86400:
                retention.purge(dry_run=False)
                last_purge = time.time()
        except Exception as e:  # noqa: BLE001
            log.warning("housekeeping failed (will retry): %s", e)
        _stop.wait(3600)


@asynccontextmanager
async def lifespan(_: FastAPI):
    from app.workflows import manual_bug  # noqa: F401  (registers the workflow, so its approvals can resume after a restart)
    setup_logging()
    init_db()
    bootstrap_from_env()
    pricing.backfill()
    sync.recover_interrupted()
    engine.recover_interrupted()
    log.info("QAForge starting")
    # fetches Jira, Confluence, code and CI for every workspace now, then every SYNC_INTERVAL_MINUTES
    threading.Thread(target=sync.scheduler, args=(_stop,), name="sync-scheduler", daemon=True).start()
    threading.Thread(target=_housekeeping, daemon=True).start()
    threading.Thread(target=_ci_poller, daemon=True).start()
    yield
    _stop.set()
    from app.mcp_client.gateway import mcp_gateway
    mcp_gateway.shutdown()


app = FastAPI(title="QAForge API", version="1.0.0", lifespan=lifespan)
app.add_middleware(WorkspaceMiddleware)   # innermost: runs after sign-in, enforces workspace membership
app.add_middleware(AuthMiddleware)        # runs inside CORS, so its 401s still carry the CORS headers
app.add_middleware(CORSMiddleware, allow_origins=[settings.frontend_origin, "http://127.0.0.1:3000"], allow_credentials=True,
                   allow_methods=["*"], allow_headers=["*"])


@app.middleware("http")                     # added last = outermost: sees every request, including refused ones
async def request_log(request: Request, call_next):
    rid = uuid.uuid4().hex[:12]
    t = time.time()
    response = await call_next(request)
    path = request.url.path
    if path != "/health" and request.method != "OPTIONS":
        routine_poll = request.method == "GET" and path == "/api/approvals" and response.status_code == 200
        level = logging.DEBUG if routine_poll else logging.INFO
        log.log(level, "request id=%s %s %s status=%s ms=%d user=%s workspace=%s", rid, request.method, path,
                response.status_code, (time.time() - t) * 1000, getattr(request.state, "auth_user", "-"),
                request.headers.get("x-qaforge-workspace", "-")[:20])
    response.headers["X-Request-ID"] = rid
    return response


app.add_exception_handler(AuthError, auth_error_handler)


@app.exception_handler(SearchUnavailable)
@app.exception_handler(SafetyUnavailable)
@app.exception_handler(ConnectionStoreError)
def safety_unavailable(_: Request, error: SafetyUnavailable | ConnectionStoreError | SearchUnavailable):
    return JSONResponse({"detail": str(error)}, status_code=503)


@app.exception_handler(ContentBlocked)
def content_blocked(_: Request, error: ContentBlocked):
    return JSONResponse({"detail": str(error)}, status_code=422)


app.include_router(auth_router)
app.include_router(router)
app.include_router(gov_router)
app.include_router(conn_router)
app.include_router(gate_router)
app.include_router(onboarding_router)
app.include_router(report_router)
app.include_router(workspace_router)
app.include_router(case_router)
app.include_router(work_router)


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}
