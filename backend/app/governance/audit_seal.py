"""Tamper-evident audit log. Each audit event is chained: h_i = sha256(h_{i-1} + canonical(event_i)). A SEAL stores the head
hash and the number of events at a moment. Verifying recomputes the chain over the first `count` events and compares: an edited
or deleted event changes the hash, so tampering with history is detected (new events after a seal are fine).

A seal in the database alone is not enough: someone who can edit the database could change history, delete the seals and
seal again. So every seal is also ANCHORED in a file outside the database (and written to the application log). Each anchor
line is chained to the one before it, and verifying checks the database against every anchor.

What this still cannot catch: someone who can rewrite BOTH the database and the anchor file, or who deletes the anchor file
(seals made before the next one then have nothing to be checked against). Keep AUDIT_ANCHOR_FILE on storage the
application's operators cannot edit, or compare with the anchor lines in your log system, to close that gap.

Events are ordered by SQLite rowid (insertion order). A move to another database needs an explicit sequence column."""
from __future__ import annotations

import hashlib
import json
import logging
import os
from pathlib import Path

from sqlalchemy import literal_column, select

from app.core.config import settings
from app.db.base import utcnow
from app.db.models import AuditEvent, AuditSeal
from app.db.session import session_scope

log = logging.getLogger("qaforge.audit")


def anchor_file() -> Path:
    return Path(os.getenv("AUDIT_ANCHOR_FILE") or settings.data_dir / "audit_anchor.jsonl")


def _canon(e: AuditEvent) -> str:
    return json.dumps({"id": e.id, "ts": e.ts.isoformat() if e.ts else "", "run": e.run_id, "actor": e.actor,
                       "action": e.action, "target": e.target, "details": e.details}, sort_keys=True, default=str)


def _chain(counts: set[int]) -> tuple[int, str, dict[int, str]]:
    """(number of events, head hash, {count: hash after that many events} for each count asked for), in one pass."""
    h, n = "0" * 64, 0
    at = {0: h} if 0 in counts else {}
    with session_scope() as s:
        for e in s.scalars(select(AuditEvent).order_by(literal_column("audit_events.rowid"))):
            h = hashlib.sha256((h + _canon(e)).encode("utf-8")).hexdigest()
            n += 1
            if n in counts:
                at[n] = h
    return n, h, at


def _link(previous: str, entry: dict) -> str:
    return hashlib.sha256(f"{previous}|{entry['ts']}|{entry['count']}|{entry['head_hash']}".encode("utf-8")).hexdigest()


def anchors() -> tuple[list[dict], bool]:
    """(anchor entries, whether the file is intact)."""
    path = anchor_file()
    if not path.is_file():
        return [], True
    out, previous, intact = [], "", True
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
            if entry["link"] != _link(previous, entry):
                intact = False
            previous = entry["link"]
            out.append(entry)
        except (ValueError, KeyError, TypeError):
            intact = False
    return out, intact


def _anchor(count: int, head: str, ts: str) -> None:
    existing, _ = anchors()
    entry = {"ts": ts, "count": count, "head_hash": head}
    entry["link"] = _link(existing[-1]["link"] if existing else "", entry)
    path = anchor_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")
    log.info("audit seal anchor count=%s head=%s", count, head)


def seal(user: str = "system") -> dict:
    n, h, _ = _chain(set())
    now = utcnow()
    with session_scope() as s:
        s.add(AuditSeal(count=n, head_hash=h, sealed_by=user, ts=now))
    _anchor(n, h, now.isoformat())
    return {"count": n, "head_hash": h}


def verify() -> dict:
    """{'ok': bool, 'seals': n, 'anchors': n, 'problems': [...], 'events': total, 'unsealed_events': n}"""
    with session_scope() as s:
        seals = list(s.scalars(select(AuditSeal).order_by(literal_column("gov_audit_seals.rowid"))))
        seal_data = [(x.ts.isoformat(), x.count, x.head_hash) for x in seals]
    anchored, intact = anchors()
    total, _, at = _chain({c for _, c, _ in seal_data} | {a["count"] for a in anchored})
    problems = [] if intact else ["the anchor file has been edited"]

    def check(what: str, count: int, head: str) -> None:
        if total < count:
            problems.append(f"{what}: {count} events were sealed but only {total} exist now (events deleted)")
        elif at.get(count) != head:
            problems.append(f"{what}: the first {count} events no longer match what was sealed (events changed or removed)")

    for ts, count, head in seal_data:
        check(f"seal {ts}", count, head)
    in_database = {(count, head) for _, count, head in seal_data}
    for a in anchored:
        check(f"anchor {a['ts']}", a["count"], a["head_hash"])
        if (a["count"], a["head_hash"]) not in in_database:
            problems.append(f"anchor {a['ts']}: its seal is no longer in the database (seals deleted or the data was reset; "
                            f"after a deliberate reset, delete {anchor_file().name})")
    last = seal_data[-1][1] if seal_data else 0
    return {"ok": not problems, "seals": len(seal_data), "anchors": len(anchored), "problems": problems[:20], "events": total,
            "unsealed_events": max(0, total - last)}
