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
from app.auth.middleware import AuthMiddleware
from app.auth.service import AuthError, bootstrap_from_env
from app.api.governance_routes import router as gov_router
from app.api.report_routes import router as report_router
from app.api.routes import router
from app.api.workspace_routes import router as workspace_router
from app.workspaces.middleware import WorkspaceMiddleware
from app.core.config import settings
from app.core.observability import setup_logging
from app.db.session import init_db
from app.llm import pricing
from app.sync import service as sync
from app.workspaces import service as workspaces
from app.workflows import automation, failure_triage, story_to_tests  # noqa: F401  (register workflows)

log = logging.getLogger("qaforge")


_stop = threading.Event()


def _ci_poller() -> None:
    """Cloud CI cannot reach localhost: look for new finished runs every CI_POLL_SECONDS and triage their failures."""
    from app.services.ops import poll_ci_once
    time.sleep(15)                       # let the first sync finish
    while not _stop.is_set():
        for key in workspaces.all_keys():
            try:
                r = poll_ci_once(key)
                if r.get("triage_started"):
                    log.info("CI poll %s: %s new failure(s) sent to triage", key, r["triage_started"])
            except Exception as e:  # noqa: BLE001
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
                retention.purge(dry_run=False)
                last_purge = time.time()
        except Exception as e:  # noqa: BLE001
            log.warning("housekeeping failed (will retry): %s", e)
        _stop.wait(3600)


@asynccontextmanager
async def lifespan(_: FastAPI):
    setup_logging()
    init_db()
    bootstrap_from_env()
    workspaces.ensure_default()
    pricing.backfill()
    sync.recover_interrupted()
    log.info("QAForge starting (demo_mode=%s)", settings.demo_mode)
    # fetches Jira, Confluence, code and CI for every workspace now, then every SYNC_INTERVAL_MINUTES
    threading.Thread(target=sync.scheduler, args=(_stop,), name="sync-scheduler", daemon=True).start()
    threading.Thread(target=_housekeeping, daemon=True).start()
    if settings.ci_mode == "github":
        threading.Thread(target=_ci_poller, daemon=True).start()
        log.info("Cloud CI (GitHub Actions): polling every %ss", settings.ci_poll_seconds)
    yield
    _stop.set()
    from app.mcp_client.gateway import mcp_gateway
    mcp_gateway.shutdown()


app = FastAPI(title="QAForge API", version="1.0.0", lifespan=lifespan)
app.add_middleware(WorkspaceMiddleware)   # innermost: runs after sign-in, enforces workspace membership
app.add_middleware(AuthMiddleware)        # runs inside CORS, so its 401s still carry the CORS headers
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


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}
