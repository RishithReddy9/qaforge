"""QAForge API entry point:  uvicorn app.main:app --port 8000  (run from backend/)."""
from __future__ import annotations

import logging
import threading
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.aitest_routes import router as ai_router
from app.api.onboarding_routes import router as onboarding_router
from app.api.connections_routes import router as conn_router
from app.api.gate_routes import router as gate_router
from app.api.auth_routes import router as auth_router, auth_error_handler
from app.auth.middleware import AuthMiddleware
from app.auth.service import AuthError, bootstrap_from_env
from app.api.governance_routes import router as gov_router
from app.api.report_routes import router as report_router
from app.api.routes import router
from app.core.config import settings
from app.core.observability import setup_logging
from app.db.session import init_db
from app.workflows import failure_triage, story_to_tests  # noqa: F401  (register workflows)

log = logging.getLogger("qaforge")


def _bootstrap() -> None:
    """Demo mode: make sure the knowledge base and CI results are loaded."""
    from sqlalchemy import func, select

    from app.db.models import KnowledgeChunk
    from app.db.session import session_scope
    from app.rag.ingest import ingest_all
    from app.services.ops import sync_ci
    try:
        with session_scope() as s:
            n = s.scalar(select(func.count()).select_from(KnowledgeChunk)) or 0
        if n == 0:
            log.info("Knowledge base empty: ingesting from MCP sources…")
            ingest_all(settings.default_project)
        sync_ci(settings.default_project)
        log.info("Bootstrap complete")
    except Exception as e:  # noqa: BLE001
        log.error("Bootstrap failed (run `python scripts/dev.py ingest` to retry): %s", e)


_stop = threading.Event()


def _ci_poller() -> None:
    """Cloud CI cannot reach localhost: look for new finished runs every CI_POLL_SECONDS and triage their failures."""
    from app.services.ops import poll_ci_once
    time.sleep(15)                       # let the bootstrap (ingest) finish first
    while not _stop.is_set():
        try:
            r = poll_ci_once(settings.default_project)
            if r.get("triage_started"):
                log.info("CI poll: %s new failure(s) sent to triage", r["triage_started"])
        except Exception as e:  # noqa: BLE001
            log.warning("CI poll failed (will retry): %s", e)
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
    log.info("QAForge starting (llm_mode=%s, demo_mode=%s)", settings.llm_mode, settings.demo_mode)
    if settings.demo_mode:
        threading.Thread(target=_bootstrap, daemon=True).start()
    threading.Thread(target=_housekeeping, daemon=True).start()
    if settings.ci_mode == "github":
        threading.Thread(target=_ci_poller, daemon=True).start()
        log.info("Cloud CI (GitHub Actions): polling every %ss", settings.ci_poll_seconds)
    yield
    _stop.set()
    from app.mcp_client.gateway import mcp_gateway
    mcp_gateway.shutdown()


app = FastAPI(title="QAForge API", version="1.0.0", lifespan=lifespan)
app.add_middleware(AuthMiddleware)        # added first = runs inside CORS, so its 401s still carry the CORS headers
app.add_middleware(CORSMiddleware, allow_origins=[settings.frontend_origin, "http://127.0.0.1:3000"], allow_credentials=True,
                   allow_methods=["*"], allow_headers=["*"])
app.add_exception_handler(AuthError, auth_error_handler)
app.include_router(auth_router)
app.include_router(router)
app.include_router(gov_router)
app.include_router(conn_router)
app.include_router(gate_router)
app.include_router(ai_router)
app.include_router(onboarding_router)
app.include_router(report_router)


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "llm_mode": settings.llm_mode}
