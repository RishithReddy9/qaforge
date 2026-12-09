"""Tamper-evident audit log. Each audit event is chained: h_i = sha256(h_{i-1} + canonical(event_i)). A SEAL stores the head
hash and the number of events at a moment. Verifying recomputes the chain over the first `count` events and compares: an edited
or deleted event changes the hash, so tampering with history is detected (new events after a seal are fine).

Events are ordered by SQLite rowid (insertion order). A move to another database needs an explicit sequence column."""
from __future__ import annotations

import hashlib
import json

from sqlalchemy import literal_column, select

from app.db.base import utcnow
from app.db.models import AuditEvent, AuditSeal
from app.db.session import session_scope


def _canon(e: AuditEvent) -> str:
    return json.dumps({"id": e.id, "ts": e.ts.isoformat() if e.ts else "", "run": e.run_id, "actor": e.actor,
                       "action": e.action, "target": e.target, "details": e.details}, sort_keys=True, default=str)


def _chain(limit: int | None = None) -> tuple[int, str]:
    h, n = "0" * 64, 0
    with session_scope() as s:
        q = select(AuditEvent).order_by(literal_column("audit_events.rowid"))
        if limit is not None:
            q = q.limit(limit)
        for e in s.scalars(q):
            h = hashlib.sha256((h + _canon(e)).encode("utf-8")).hexdigest()
            n += 1
    return n, h


def seal(user: str = "system") -> dict:
    n, h = _chain()
    with session_scope() as s:
        s.add(AuditSeal(count=n, head_hash=h, sealed_by=user, ts=utcnow()))
    return {"count": n, "head_hash": h}


def verify() -> dict:
    """{'ok': bool, 'seals': n, 'problems': [...], 'events': total, 'unsealed_events': n}"""
    with session_scope() as s:
        seals = list(s.scalars(select(AuditSeal).order_by(literal_column("gov_audit_seals.rowid"))))
        seal_data = [(x.ts.isoformat(), x.count, x.head_hash) for x in seals]
    problems = []
    total, _ = _chain()
    for ts, count, head in seal_data:
        if total < count:
            problems.append(f"seal {ts}: {count} events were sealed but only {total} exist now (events deleted)")
            continue
        _, now = _chain(count)
        if now != head:
            problems.append(f"seal {ts}: the first {count} events no longer match what was sealed (events changed or removed)")
    last = seal_data[-1][1] if seal_data else 0
    return {"ok": not problems, "seals": len(seal_data), "problems": problems, "events": total,
            "unsealed_events": max(0, total - last)}
