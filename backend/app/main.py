"""QAForge API entry point:  uvicorn app.main:app --port 8000  (run from backend/)."""
from __future__ import annotations

import logging
import threading
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.onboarding_routes import router as onboarding_router
from app.api.connections_routes import router as conn_router
from app.api.gate_routes import router as gate_router
from app.api.auth_routes import router as auth_router, auth_error_handler
from app.api.case_routes import router as case_router
from app.api.cycle_routes import router as cycle_router
from app.auth.middleware import AuthMiddleware
from app.auth.service import AuthError, bootstrap_from_env
from app.api.governance_routes import router as gov_router
from app.api.report_routes import router as report_router
from app.api.routes import router
from app.api.workspace_routes import router as workspace_router
from app.workspaces.middleware import WorkspaceMiddleware
from app.core.config import settings
from app.core.observability import setup_logging
from app.core.request_log import RequestLogMiddleware
from app.db.session import init_db
from app.llm import pricing
from app.sync import service as sync
from app.workspaces import service as workspaces
from app.services import app_settings, health
from app.workflows import engine
from app.workflows import automation, failure_triage, manual_bug, story_to_tests  # noqa: F401  (register workflows)

log = logging.getLogger("qaforge")


_stop = threading.Event()


def _ci_poller() -> None:
    """CI cannot call us: once GitHub is connected, look for new finished runs every CI_POLL_SECONDS and triage failures."""
    from app.services.ops import poll_ci_once, poll_targets
    time.sleep(15)                       # let the first sync finish
    while not _stop.is_set():
        for key in poll_targets():
            try:
                r = poll_ci_once(key)
                health.beat(f"ci_poll:{key}")
                if r.get("triage_started"):
                    log.info("CI poll %s: %s new failure(s) sent to triage", key, r["triage_started"])
            except Exception as e:  # noqa: BLE001
                health.beat(f"ci_poll:{key}", str(e))
                log.warning("CI poll %s failed (will retry): %s", key, e)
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
                retention.purge(dry_run=False, automatic=True)
                last_purge = time.time()
            health.beat("housekeeping")
        except Exception as e:  # noqa: BLE001
            health.beat("housekeeping", str(e))
            log.warning("housekeeping failed (will retry): %s", e)
        _stop.wait(3600)


@asynccontextmanager
async def lifespan(_: FastAPI):
    setup_logging()
    init_db()
    app_settings.apply_saved()
    bootstrap_from_env()
    workspaces.adopt_env_settings()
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
app.add_middleware(RequestLogMiddleware)
app.add_middleware(CORSMiddleware, allow_origins=[settings.frontend_origin, "http://127.0.0.1:3000"], allow_credentials=True,
                   allow_methods=["*"], allow_headers=["*"])
app.add_exception_handler(AuthError, auth_error_handler)
app.include_router(auth_router)
app.include_router(router)
app.include_router(gov_router)
app.include_router(conn_router)
app.include_router(gate_router)
app.include_router(onboarding_router)
app.include_router(report_router)
app.include_router(workspace_router)
app.include_router(case_router)
app.include_router(cycle_router)


@app.get("/health")
def health_check() -> dict:
    """For a load balancer or a person without an account: up or not. The detail is at /api/admin/health."""
    return {"status": health.status()}
