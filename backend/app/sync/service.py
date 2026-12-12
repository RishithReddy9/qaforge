"""Background sync: every workspace on start-up and then every SYNC_INTERVAL_MINUTES (default 15, 0 = off).

* Incremental: Jira issues and Confluence pages changed since the last SUCCESSFUL sync (plus a small overlap).
* One sync at a time per workspace; a second request while one runs is refused, not queued.
* A failed source is retried with exponential backoff. Only a sync with no errors moves the cursor forward.
* Every run is recorded in sync_runs and audited."""
from __future__ import annotations

import logging
import math
import os
import threading
import time
from datetime import timedelta
from typing import Optional

from sqlalchemy import delete, literal_column, select

from app.core.observability import RunContext, audit, run_context, span
from app.db.base import utcnow
from app.db.models import SyncRun
from app.db.session import session_scope

log = logging.getLogger("qaforge.sync")
ATTEMPTS = 3
OVERLAP_MINUTES = 3          # re-read a little: clocks differ, and re-indexing unchanged content costs nothing
_locks: dict[str, threading.Lock] = {}
_guard = threading.Lock()
# two quick runs can share a timestamp (Windows clock resolution): the one saved later is the newer one
_NEWEST = (SyncRun.started_at.desc(), literal_column("sync_runs.rowid").desc())


def _env_int(name: str, default: int) -> int:
    try:
        return max(0, int(os.getenv(name, str(default)) or default))
    except ValueError:
        return default


def interval_minutes() -> int:
    return _env_int("SYNC_INTERVAL_MINUTES", 15)


def _backoff_seconds(attempt: int) -> float:
    return float(os.getenv("SYNC_RETRY_BASE_S", "5")) * (2 ** (attempt - 1))


def _lock(key: str) -> threading.Lock:
    with _guard:
        return _locks.setdefault(key, threading.Lock())


def is_running(key: str) -> bool:
    return _lock(key).locked()


def last_success(key: str):
    with session_scope() as s:
        return s.scalar(select(SyncRun.started_at).where(SyncRun.workspace_key == key, SyncRun.status == "ok")
                        .order_by(SyncRun.started_at.desc()).limit(1))


def run_sync(key: str, trigger: str = "manual", user: str = "system", full: bool = False) -> dict:
    """Sync one workspace now, in this thread."""
    lock = _lock(key)
    if not lock.acquire(blocking=False):
        return {"status": "already_running"}
    try:
        return _sync(key, trigger, user, full)
    finally:
        lock.release()


def start(key: str, trigger: str = "manual", user: str = "system", full: bool = False) -> bool:
    """Start a sync in the background. False if one is already running for this workspace."""
    lock = _lock(key)
    if not lock.acquire(blocking=False):
        return False

    def work() -> None:
        try:
            _sync(key, trigger, user, full)
        except Exception:  # noqa: BLE001
            log.exception("sync %s crashed", key)
        finally:
            lock.release()

    threading.Thread(target=work, name=f"sync-{key}", daemon=True).start()
    return True


def _sync(key: str, trigger: str, user: str, full: bool) -> dict:
    since = None if full else last_success(key)
    since_minutes = math.ceil((utcnow() - since).total_seconds() / 60) + OVERLAP_MINUTES if since else 0
    with session_scope() as s:
        row = SyncRun(workspace_key=key, trigger=trigger, requested_by=user, full=not since_minutes)
        s.add(row)
        s.flush()
        run_id = row.id
    with run_context(RunContext(run_id=run_id, project=key, workflow="workspace_sync", user=user)), span("workspace_sync", "workflow") as trace:
        result = _sync_sources(key, trigger, user, run_id, since_minutes)
        trace["ok"] = result["status"] == "ok"
        return result


def _sync_sources(key: str, trigger: str, user: str, run_id: str, since_minutes: int) -> dict:
    from app.rag.ingest import ingest_all
    from app.services.ops import sync_ci
    from app.workspaces import repo

    counts: dict = {}
    errors: list[str] = []
    attempt = 0
    for attempt in range(1, ATTEMPTS + 1):
        try:
            code_errors = []
            try:
                repo.ensure(key)                 # get the latest code first, so it is what gets indexed
            except repo.RepoError as e:
                code_errors = [f"Repository: {e}"]
            stats = ingest_all(key, since_minutes)
            ci = sync_ci(key)
            from app.services.ops import close_fixed_bugs
            try:
                close_fixed_bugs(key)
            except Exception as e:  # noqa: BLE001
                log.warning("closing fixed bugs in %s failed: %s", key, e)
            errors = [*code_errors, *stats.get("errors", []), *ci.get("errors", [])]
            counts = {"issues": stats.get("issues", 0), "pages": stats.get("pages", 0), "test_cases": stats.get("test_cases", 0),
                      "code_files": stats.get("code_files", 0), "changed_chunks": stats.get("upserted", 0),
                      "code_changed": stats.get("code_changed", 0), "ci_runs": ci.get("runs", 0),
                      "new_failures": ci.get("new_failures", 0), "coverage_reports": ci.get("coverage_reports", 0)}
        except Exception as e:  # noqa: BLE001
            log.warning("sync %s attempt %s failed: %s", key, attempt, e)
            errors = [f"{type(e).__name__}: {e}"[:300]]
        if not errors:
            break
        if attempt < ATTEMPTS:
            time.sleep(_backoff_seconds(attempt))
    status = "failed" if errors else "ok"
    with session_scope() as s:
        row = s.get(SyncRun, run_id)
        row.status, row.attempts, row.counts, row.errors, row.ended_at = status, attempt, counts, errors[:10], utcnow()
        s.execute(delete(SyncRun).where(SyncRun.workspace_key == key, SyncRun.started_at < utcnow() - timedelta(days=30)))
    audit(user, "workspace_synced" if status == "ok" else "workspace_sync_failed", key,
          {"trigger": trigger, "attempts": attempt, "counts": counts, "errors": errors[:3]})
    return {"status": status, "id": run_id, "attempts": attempt, "counts": counts, "errors": errors}


def _row(r: SyncRun) -> dict:
    return {"id": r.id, "trigger": r.trigger, "requested_by": r.requested_by, "status": r.status, "full": r.full, "attempts": r.attempts,
            "counts": r.counts or {}, "errors": r.errors or [], "started_at": r.started_at.isoformat() + "Z",
            "ended_at": r.ended_at.isoformat() + "Z" if r.ended_at else None}


def status(key: str, limit: int = 10) -> dict:
    with session_scope() as s:
        rows = [_row(r) for r in s.scalars(select(SyncRun).where(SyncRun.workspace_key == key).order_by(*_NEWEST).limit(limit))]
    ok = last_success(key)
    return {"workspace": key, "running": is_running(key), "interval_minutes": interval_minutes(),
            "last": rows[0] if rows else None, "last_success_at": ok.isoformat() + "Z" if ok else None, "history": rows}


def recover_interrupted() -> None:
    """Runs left 'running' by a restart never finished."""
    with session_scope() as s:
        for r in s.scalars(select(SyncRun).where(SyncRun.status == "running")):
            r.status, r.errors, r.ended_at = "failed", ["interrupted by a restart"], utcnow()


def scheduler(stop: threading.Event) -> None:
    from app.workspaces import service as workspaces

    trigger = "startup"
    while not stop.is_set():
        for key in workspaces.all_keys(configured_only=True):
            if stop.is_set():
                return
            try:
                run_sync(key, trigger)
            except Exception:  # noqa: BLE001
                log.exception("scheduled sync %s failed", key)
        trigger = "schedule"
        minutes = interval_minutes()
        if not minutes:
            return
        stop.wait(minutes * 60)


def wait_idle(key: str, timeout: Optional[float] = 60) -> bool:
    """Block until no sync is running for `key` (used by tests)."""
    lock = _lock(key)
    if lock.acquire(timeout=timeout):
        lock.release()
        return True
    return False
