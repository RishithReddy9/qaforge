"""Release sign-off: a named person approves or rejects a release, and the evidence they saw is frozen with the decision.

* A release can only be APPROVED while the readiness verdict is READY. It can be rejected at any time (with a reason).
* Records are append-only. Each one's hash is written to the hash-chained audit log, so an edited record shows as altered."""
from __future__ import annotations

import hashlib
import json

from sqlalchemy import select

from app.core.observability import audit
from app.db.base import utcnow
from app.db.models import AuditEvent, ReleaseSignoff
from app.db.session import session_scope
from app.reporting import evidence_pack

ACTIONS = {"approved": "release_signed_off", "rejected": "release_rejected"}


def _hash(r: ReleaseSignoff) -> str:
    body = {"release": r.release, "environment": r.environment, "decision": r.decision, "signed_by": r.signed_by,
            "note": r.note, "ready": r.ready, "ts": r.ts.isoformat(), "evidence": r.evidence}
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode("utf-8")).hexdigest()


def sign_off(release: str, decision: str, user: str, note: str = "") -> dict:
    release, note = release.strip(), note.strip()
    if not release:
        raise ValueError("Give the release a name or version number.")
    if decision == "rejected" and not note:
        raise ValueError("Say why the release is rejected.")
    pack = json.loads(json.dumps(evidence_pack.collect(release), default=str))     # exactly what the database will hold
    ready = pack["readiness"]["ready"]
    if decision == "approved" and not ready:
        blockers = ", ".join(c["title"] for c in pack["readiness"]["blockers"])
        audit(user, "release_signoff_refused", release, {"blockers": blockers[:300]})
        raise PermissionError(f"Not ready, so it cannot be approved. Blocking: {blockers}")
    with session_scope() as s:
        r = ReleaseSignoff(ts=utcnow(), release=release, environment=pack["environment"], decision=decision, signed_by=user,
                           note=note, ready=ready, evidence=pack, record_hash="")
        r.record_hash = _hash(r)
        s.add(r)
        s.flush()
        signoff_id, record_hash = r.id, r.record_hash
    audit(user, ACTIONS[decision], release, {"signoff": signoff_id, "record_hash": record_hash, "note": note[:200]})
    return get_signoff(signoff_id)


def _row(s, r: ReleaseSignoff) -> dict:
    logged = [e.details.get("record_hash") for e in s.scalars(select(AuditEvent).where(
        AuditEvent.action == ACTIONS.get(r.decision, ""), AuditEvent.target == r.release)) if e.details.get("signoff") == r.id]
    return {"id": r.id, "ts": r.ts.isoformat() + "Z", "release": r.release, "environment": r.environment, "decision": r.decision,
            "signed_by": r.signed_by, "note": r.note, "ready": r.ready, "record_hash": r.record_hash,
            "intact": _hash(r) == r.record_hash and r.record_hash in logged}


def list_signoffs(limit: int = 50) -> list[dict]:
    with session_scope() as s:
        return [_row(s, r) for r in s.scalars(select(ReleaseSignoff).order_by(ReleaseSignoff.ts.desc()).limit(limit))]


def get_signoff(signoff_id: str) -> dict:
    with session_scope() as s:
        r = s.get(ReleaseSignoff, signoff_id)
        if r is None:
            raise KeyError(signoff_id)
        return {**_row(s, r), "evidence": r.evidence}
