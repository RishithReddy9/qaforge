"""Governance: registry/change control, roles, audit seal, retention, readiness."""
from __future__ import annotations

import pytest
from sqlalchemy import update

from app.core.config import settings
from app.core.observability import audit
from app.db.models import AuditEvent
from app.db.session import init_db, session_scope
from app.governance import audit_seal, registry, retention, roles
from app.governance.readiness import release_readiness


@pytest.fixture(autouse=True)
def _db():
    init_db()


def test_registry_baseline_then_change_detected(tmp_path, monkeypatch):
    f = tmp_path / "policy.yaml"
    f.write_text((registry.policy_path()).read_text())
    monkeypatch.setattr(settings, "gov_policy_file", str(f))
    from app.governance import policy as pol
    pol._cached.cache_clear()
    registry.sync_registry()
    assert registry.sync_registry()["changed"] == 0
    f.write_text(f.read_text() + "\n# edit\n")
    assert registry.sync_registry()["changed"] == 1
    ch = [c for c in registry.list_changes("pending") if c["name"] == "policy.yaml"]
    assert ch and "# edit" in registry.change_diff(ch[0]["id"])["diff"]
    assert registry.decide_change(ch[0]["id"], "lead1", True)["status"] == "approved"
    assert not [c for c in registry.list_changes("pending") if c["name"] == "policy.yaml"]


def test_four_eyes_and_gate_permissions():
    ok, why = roles.authorize_gate("alice", "heal", run_started_by="alice")
    assert not ok                                   # tester role and same person
    ok, _ = roles.authorize_gate("alice", "review", run_started_by="alice")
    assert ok


def test_audit_seal_detects_tampering():
    audit("t", "x1", "a", {})
    audit("t", "x2", "a", {})
    audit_seal.seal()
    assert audit_seal.verify()["ok"]
    with session_scope() as s:
        s.execute(update(AuditEvent).where(AuditEvent.action == "x1").values(actor="evil"))
    assert not audit_seal.verify()["ok"]



def test_audit_verify_checks_every_seal_in_one_pass_and_catches_a_deleted_event():
    from sqlalchemy import delete
    audit("t", "y1", "a", {})
    first = audit_seal.seal()
    audit("t", "y2", "a", {})
    audit_seal.seal()
    audit("t", "y3", "a", {})                       # after the last seal: fine
    v = audit_seal.verify()
    before = set(v["problems"])                       # other tests in this database may have tampered on purpose
    assert v["unsealed_events"] == 1
    with session_scope() as s:
        s.execute(delete(AuditEvent).where(AuditEvent.action == "y2"))
    new = set(audit_seal.verify()["problems"]) - before
    # the first seal still matches (y2 came after it); the later seal no longer does
    assert not any(f": {first['count']} events" in p or f"first {first['count']} events" in p for p in new)
    assert any("no longer match" in p or "were sealed but only" in p for p in new)

def test_retention_dry_run_keeps_audit():
    out = retention.purge(dry_run=True)
    assert out["audit_events"].get("kept_forever")


def test_readiness_flags_demo_gaps():
    r = release_readiness()
    ids = {c["id"] for c in r["checks"]}
    assert {"approvals_enforced", "audit_chain", "registry_clean"} <= ids
    assert next(c for c in r["checks"] if c["id"] == "approvals_enforced")["passed"]
