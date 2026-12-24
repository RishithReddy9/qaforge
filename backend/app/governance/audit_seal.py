"""Tamper-evident audit log. Each audit event is chained: h_i = sha256(h_{i-1} + canonical(event_i)). A SEAL stores the head
hash and the number of events at a moment. Verifying recomputes the chain over the first `count` events and compares: an edited
or deleted event changes the hash, so tampering with history is detected (new events after a seal are fine).

Every seal is also appended to an ANCHOR file outside the database (AUDIT_ANCHOR_FILE, default <data>/audit_anchor.log), so
seals that were deleted or recreated inside the database are detected. Remaining limit: someone who can rewrite both the
database and that file can still forge history; put the file on separate or append-only storage to close that.

Events are ordered by SQLite rowid (insertion order). A move to another database needs an explicit sequence column."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from sqlalchemy import literal_column, select

from app.core.config import settings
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


def _anchor_file() -> Path:
    return Path(os.getenv("AUDIT_ANCHOR_FILE") or settings.data_dir / "audit_anchor.log")


def _anchors() -> list[tuple[int, str]]:
    try:
        lines = _anchor_file().read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        count, _, head = line.partition(" ")
        if count.isdigit() and head:
            out.append((int(count), head))
    return out


def seal(user: str = "system") -> dict:
    n, h = _chain()
    with session_scope() as s:
        s.add(AuditSeal(count=n, head_hash=h, sealed_by=user, ts=utcnow()))
    with _anchor_file().open("a", encoding="utf-8") as f:
        f.write(f"{n} {h}\n")
    return {"count": n, "head_hash": h}


def verify() -> dict:
    """{'ok': bool, 'seals': n, 'problems': [...], 'events': total, 'unsealed_events': n}"""
    with session_scope() as s:
        seals = list(s.scalars(select(AuditSeal).order_by(literal_column("gov_audit_seals.rowid"))))
        seal_data = [(x.ts.isoformat(), x.count, x.head_hash) for x in seals]
    problems = []
    # ONE pass over the events: the running hash after event n is the chain head of the first n events, so every seal is
    # checked when the pass reaches its count. (Recomputing the chain per seal cost seals x events and made the
    # governance pages take half a minute.)
    expected: dict[int, list[tuple[str, str]]] = {}
    for ts, count, head in seal_data:
        expected.setdefault(count, []).append((ts, head))
    mismatched: list[tuple[str, int]] = []

    def check(n: int, h: str) -> None:
        for ts, head in expected.get(n, ()):
            if h != head:
                mismatched.append((ts, n))

    h, total = "0" * 64, 0
    check(0, h)
    with session_scope() as s:
        for e in s.scalars(select(AuditEvent).order_by(literal_column("audit_events.rowid")).execution_options(yield_per=2000)):
            h = hashlib.sha256((h + _canon(e)).encode("utf-8")).hexdigest()
            total += 1
            check(total, h)
    bad = {(ts, n) for ts, n in mismatched}
    for ts, count, head in seal_data:
        if total < count:
            problems.append(f"seal {ts}: {count} events were sealed but only {total} exist now (events deleted)")
        elif (ts, count) in bad:
            problems.append(f"seal {ts}: the first {count} events no longer match what was sealed (events changed or removed)")
    in_db = {(count, head) for _, count, head in seal_data}
    gone = [a for a in _anchors() if a not in in_db]
    if gone:
        problems.append(f"{len(gone)} seal(s) recorded in the anchor file are missing from the database (deleted or recreated)")
    last = seal_data[-1][1] if seal_data else 0
    return {"ok": not problems, "seals": len(seal_data), "problems": problems, "events": total,
            "unsealed_events": max(0, total - last)}
