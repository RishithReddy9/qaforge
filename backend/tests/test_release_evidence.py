"""Roadmap 5 governance and reporting: eval evidence on change approvals, release sign-off record, evidence pack."""
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select, update

from app.core.config import settings
from app.db.base import utcnow
from app.db.models import AuditEvent, ChangeEvidence, ChangeRecord, EvalResult, ReleaseSignoff
from app.db.session import session_scope
from app.governance import registry, release
from app.main import app
from app.reporting import evidence_pack


@pytest.fixture(autouse=True)
def clean():
    def wipe():
        with session_scope() as s:
            for model in (EvalResult, ChangeEvidence, ReleaseSignoff):
                s.execute(delete(model))
            s.execute(delete(ChangeRecord).where(ChangeRecord.name.like("test-%")))
    wipe()
    yield
    wipe()


def add_change(name="test-prompt"):
    with session_scope() as s:
        c = ChangeRecord(kind="prompt", name=name, old_hash="a" * 64, new_hash="b" * 64, old_content="old\n", new_content="new\n")
        s.add(c)
        s.flush()
        return c.id


def add_eval(passed=True, metric="story.coverage", suite="story", ago_minutes=0):
    with session_scope() as s:
        s.add(EvalResult(ts=utcnow() - timedelta(minutes=ago_minutes), suite=suite, metric=metric, value=1.0 if passed else 0.1,
                         threshold=0.8, passed=passed))


def ready(monkeypatch, value=True):
    blockers = [] if value else [{"id": "x", "title": "Latest eval run passed", "passed": False, "severity": "blocker", "detail": "no"}]
    fake = {"ready": value, "environment": "test", "blockers": blockers, "warnings": [], "checks": blockers, "checked_at": "now"}
    monkeypatch.setattr(evidence_pack, "release_readiness", lambda: fake)


# ------------------------------------------------------------------------------- eval evidence on changes
def test_decision_freezes_the_eval_evidence():
    cid = add_change()
    add_eval()
    assert registry.change_diff(cid)["evidence"]["ran_after_change"] is True
    assert registry.decide_change(cid, "lead1", True)["eval_ok"] is True
    add_eval(passed=False)                                          # a later failure must not rewrite history
    ev = registry.change_diff(cid)["evidence"]
    assert ev["all_passed"] is True and ev["metrics"][0]["metric"] == "story.coverage"
    row = next(c for c in registry.list_changes() if c["id"] == cid)
    assert row["evidence"]["passed"] == 1 and "metrics" not in row["evidence"]
    with session_scope() as s:
        e = s.scalar(select(AuditEvent).where(AuditEvent.action == "governance_change_approved", AuditEvent.target == "prompt:test-prompt")
                     .order_by(AuditEvent.ts.desc()))
        assert e.details["evals"] == "1/1" and e.details["eval_ok"] is True


def test_evals_that_ran_before_the_change_are_not_evidence():
    add_eval(ago_minutes=5)
    cid = add_change()
    ev = registry.change_diff(cid)["evidence"]
    assert ev["all_passed"] and not ev["ran_after_change"]
    assert registry.decide_change(cid, "lead1", False, "no")["eval_ok"] is False


@pytest.mark.parametrize("suite,metric", [("safety", "safety.redteam_guard_block_rate"), ("foundry", "foundry.violence")])
def test_a_red_team_or_nightly_row_does_not_count_as_an_eval_run(monkeypatch, suite, metric):
    monkeypatch.setattr(settings, "gov_environment", "production")
    cid = add_change()
    add_eval(metric=metric, suite=suite)
    assert registry.latest_eval_run()["rows"] == []
    with pytest.raises(PermissionError):
        registry.decide_change(cid, "lead1", True)
    add_eval()
    assert registry.decide_change(cid, "lead1", True)["status"] == "approved"


# ----------------------------------------------------------------------------------------------- sign-off
def test_cannot_approve_a_release_that_is_not_ready(monkeypatch):
    ready(monkeypatch, False)
    r = TestClient(app).post("/api/governance/signoffs", json={"release": "2.0", "decision": "approved"})
    assert r.status_code == 409 and "Latest eval run passed" in r.json()["detail"]
    assert release.list_signoffs() == []
    assert release.sign_off("2.0", "rejected", "lead1", "evals missing")["decision"] == "rejected"


def test_signoff_is_recorded_and_tampering_shows(monkeypatch):
    ready(monkeypatch)
    c = TestClient(app)
    r = c.post("/api/governance/signoffs", json={"release": "2.1", "decision": "approved", "note": "ok", "user": "lead1"})
    assert r.status_code == 200, r.text
    rec = r.json()
    assert rec["signed_by"] == "lead1" and rec["intact"] and len(rec["record_hash"]) == 64
    assert c.get("/api/governance/signoffs").json()[0]["id"] == rec["id"]
    with session_scope() as s:
        s.execute(update(ReleaseSignoff).where(ReleaseSignoff.id == rec["id"]).values(signed_by="someone else"))
    assert release.list_signoffs()[0]["intact"] is False


def test_signoff_input_is_validated():
    c = TestClient(app)
    assert c.post("/api/governance/signoffs", json={"release": "  ", "decision": "rejected", "note": "x"}).status_code == 422
    assert c.post("/api/governance/signoffs", json={"release": "1", "decision": "rejected"}).status_code == 422     # needs a reason
    assert c.post("/api/governance/signoffs", json={"release": "1", "decision": "maybe"}).status_code == 422


def test_only_release_approvers_can_sign_off(monkeypatch):
    from app.governance import roles
    monkeypatch.setattr(roles, "enforced", lambda: True)
    monkeypatch.setattr(roles, "role_of", lambda u: "tester")
    r = TestClient(app).post("/api/governance/signoffs", json={"release": "1", "decision": "rejected", "note": "x"})
    assert r.status_code == 403


# ------------------------------------------------------------------------------------------ evidence pack
def test_pack_has_every_part_as_html_and_pdf():
    add_eval()
    c = TestClient(app)
    c.post("/api/safety/redteam")
    html = c.get("/api/reports/evidence.html", params={"release": "3.0"})
    assert html.status_code == 200 and "attachment; filename=qaforge-evidence-3.0.html" in html.headers["content-disposition"]
    for part in ("Release readiness", "Evaluation scorecard", "Red-team", "Approvals: human decisions", "Audit export", "Not signed off",
                 "story.coverage", "redteam_run"):
        assert part in html.text, part
    pdf = c.get("/api/reports/evidence.pdf", params={"release": "3.0"})
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF") and pdf.headers["content-type"] == "application/pdf"


def test_signed_pack_is_the_frozen_copy(monkeypatch):
    ready(monkeypatch)
    add_eval(metric="story.before")
    rec = release.sign_off("4.0", "approved", "lead1")
    add_eval(metric="story.after")
    c = TestClient(app)
    html = c.get("/api/reports/evidence.html", params={"signoff": rec["id"]}).text
    assert "story.before" in html and "story.after" not in html and rec["record_hash"] in html
    assert c.get("/api/reports/evidence.pdf", params={"signoff": rec["id"]}).content.startswith(b"%PDF")
    assert c.get("/api/reports/evidence.pdf", params={"signoff": "nope"}).status_code == 404


def test_pack_escapes_hostile_text_and_survives_long_unicode(monkeypatch):
    ready(monkeypatch)
    rec = release.sign_off('<script>alert(1)</script> ✓ "x"\r\nX: y', "approved", "lead1", "<b>" + "long ünïcode ✓ " * 100)
    c = TestClient(app)
    r = c.get("/api/reports/evidence.html", params={"signoff": rec["id"]})
    assert "<script>alert(1)" not in r.text and "&lt;script&gt;" in r.text
    assert "\n" not in r.headers["content-disposition"] and '"' not in r.headers["content-disposition"]
    assert c.get("/api/reports/evidence.pdf", params={"signoff": rec["id"]}).content.startswith(b"%PDF")
