"""Data retention from policy.yaml (retention_days). The audit log is not purged unless you set audit_events explicitly,
and doing so invalidates older seals, so the default is to keep it."""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import delete, func, select

from app.core.observability import audit
from app.db.base import utcnow
from app.db.models import AuditEvent, GuardrailEvent, LLMCacheEntry, LLMCall, Span
from app.db.session import session_scope
from app.governance.policy import policy

TABLES = {"llm_calls": (LLMCall, LLMCall.created_at), "llm_cache": (LLMCacheEntry, LLMCacheEntry.created_at),
          "spans": (Span, Span.start), "guardrail_events": (GuardrailEvent, GuardrailEvent.ts),
          "audit_events": (AuditEvent, AuditEvent.ts)}


def purge(dry_run: bool = True, user: str = "system", automatic: bool = False) -> dict:
    """`automatic` is the daily run: it never touches the audit log, whatever the policy says."""
    days = policy().get("retention_days") or {}
    out: dict[str, dict] = {}
    with session_scope() as s:
        for key, (model, col) in TABLES.items():
            d = None if automatic and key == "audit_events" else days.get(key)
            if d is None:
                out[key] = {"days": None, "purged": 0, "kept_forever": True}
                continue
            cutoff = utcnow() - timedelta(days=int(d))
            n = s.scalar(select(func.count()).select_from(model).where(col < cutoff)) or 0
            if n and not dry_run:
                s.execute(delete(model).where(col < cutoff))
            out[key] = {"days": d, "purged" if not dry_run else "would_purge": n}
    if not dry_run:
        audit(user, "retention_purge", "retention", {k: v for k, v in out.items() if v.get("purged")})
    return out
