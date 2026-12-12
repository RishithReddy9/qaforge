"""Workspace-scoped read model for QAForge traces confirmed by Langfuse."""
from __future__ import annotations

import json
import os
import re
from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy import case, func, select

from app.core.observability import langfuse_connection, langfuse_status, langfuse_workspace_tag
from app.db.models import Span, WorkflowRun
from app.db.session import session_scope
from app.llm.providers import _tls_for

_PAGE_SIZE = 25
_ID = re.compile(r"[A-Za-z0-9_-]{1,100}")


def _local_activity(project: str, ids: list[str]) -> dict:
    if not ids:
        return {}
    trace_id = func.json_extract(Span.attributes, "$.langfuse_trace_id")
    with session_scope() as s:
        groups = s.execute(
            select(trace_id.label("trace_id"), func.max(WorkflowRun.id).label("run_id"),
                   func.count().label("steps"),
                   func.sum(case((Span.kind == "tool", 1), else_=0)).label("tool_calls"),
                   func.sum(case((Span.kind == "llm", 1), else_=0)).label("model_calls"),
                   func.sum(case((Span.status == "error", 1), else_=0)).label("failed_steps"))
            .outerjoin(WorkflowRun, (WorkflowRun.id == Span.run_id) & (WorkflowRun.project == project))
            .where(trace_id.in_(ids), func.json_extract(Span.attributes, "$.workspace") == project)
            .group_by(trace_id)
        ).mappings()
        return {row["trace_id"]: {k: v for k, v in row.items() if k != "trace_id"} for row in groups}


def _timestamp(value: object) -> datetime | None:
    if isinstance(value, str):
        try:
            timestamp = datetime.fromisoformat(value)
            return timestamp if timestamp.tzinfo else timestamp.replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    return None


def _trace(row: object, base: str, tag: str) -> dict | None:
    if not isinstance(row, dict):
        return None
    tags = row.get("tags")
    if (not isinstance(tags, list) or not row.get("isRootObservation")
            or {item for item in tags if isinstance(item, str) and item.startswith("qaforge-workspace:")} != {tag}):
        return None
    trace_id, langfuse_project = row.get("traceId"), row.get("projectId")
    if not isinstance(trace_id, str) or not _ID.fullmatch(trace_id):
        return None
    start, end = _timestamp(row.get("startTime")), _timestamp(row.get("endTime"))
    name = row.get("traceName") or row.get("name")
    level = row.get("level")
    return {
        "id": trace_id,
        "name": name[:160] if isinstance(name, str) else "QAForge trace",
        "started_at": start.isoformat() if start else None,
        "duration_ms": round((end - start).total_seconds() * 1000) if start and end and end >= start else None,
        "status": "error" if level == "ERROR" else "warning" if level == "WARNING" else "ok" if end else "unknown",
        "url": (f"{base}/project/{langfuse_project}/traces/{trace_id}"
                if isinstance(langfuse_project, str) and _ID.fullmatch(langfuse_project) else None),
    }


def traces(project: str, days: int, cursor: str = "") -> dict:
    out = {"status": "ready", "detail": "", "traces": [], "next_cursor": None}
    status = langfuse_status()
    if status in ("not configured", "incomplete setup"):
        return {**out, "status": "setup", "detail": "Set the Langfuse URL and both project keys on the QAForge server."}
    try:
        base, public, secret = langfuse_connection()
    except (KeyError, ValueError):
        return {**out, "status": "setup", "detail": "Check the Langfuse HTTPS URL and project keys on the QAForge server."}

    tag = langfuse_workspace_tag(project)
    params = {
        "fields": "core,basic,trace_context",
        "limit": _PAGE_SIZE,
        "fromStartTime": (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(),
        "isRootObservation": "true",
        "filter": json.dumps([{"type": "arrayOptions", "column": "tags", "operator": "all of", "value": [tag]}]),
    }
    if cursor:
        params["cursor"] = cursor
    try:
        with httpx.Client(verify=_tls_for(os.getenv("REAL_TOOLS_CA_BUNDLE", "")), timeout=8) as client:
            response = client.get(f"{base}/api/public/v2/observations", params=params, auth=(public, secret))
            response.raise_for_status()
            payload = response.json()
    except httpx.HTTPStatusError as error:
        messages = {
            401: "Langfuse rejected the project keys.",
            403: "The Langfuse project keys do not have access to trace reads.",
            404: "This Langfuse deployment does not expose the v2 Observations API.",
            429: "Langfuse is rate-limiting trace reads. Try again shortly.",
        }
        return {**out, "status": "unavailable",
                "detail": messages.get(error.response.status_code, "Langfuse could not return traces. Try again shortly.")}
    except (httpx.RequestError, ValueError, OSError):
        return {**out, "status": "unavailable", "detail": "QAForge could not read traces from Langfuse."}
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
        return {**out, "status": "unavailable", "detail": "Langfuse returned an unexpected trace response."}

    rows = {row["id"]: row for item in payload["data"] if (row := _trace(item, base, tag))}
    activity = _local_activity(project, list(rows))
    meta = payload.get("meta")
    next_cursor = meta.get("cursor") if isinstance(meta, dict) else None
    return {**out, "traces": [{**row, "activity": activity.get(key)} for key, row in rows.items()],
            "next_cursor": next_cursor if isinstance(next_cursor, str) and next_cursor != cursor else None}
