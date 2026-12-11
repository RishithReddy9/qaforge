"""Governance & security page: readiness with fixes, a reason on every change decision, the audit trail and its export."""
from __future__ import annotations

import csv
import io

from fastapi.testclient import TestClient
from sqlalchemy import delete

from app.core.observability import audit
from app.db.base import utcnow
from app.db.models import Approval, WorkflowRun
from app.db.session import session_scope
from app.governance import dashboard
from app.main import app
from app.reporting import detail
from tests.test_auth import H, _client_for, no_mfa, on, setup_admin  # noqa: F401  (`on` switches sign-in on)


def test_every_readiness_check_says_which_area_it_is_and_how_to_fix_it():
    checks = dashboard.readiness()["checks"]
    assert checks and not [c["id"] for c in checks if c["area"] == "Other" or not c["fix"]]


def test_controls_show_who_may_approve_what():
    c = dashboard.controls()
    gates = {g["gate"]: g for g in c["gates"]}
    assert gates["publish_pr"]["second_person"] and gates["publish_pr"]["roles"] == ["lead", "admin"]
    assert "code.publish_branch_pr" in c["write_tools"] and c["agents"]


def test_a_change_cannot_be_decided_without_a_reason(on, monkeypatch):  # noqa: F811
    no_mfa(monkeypatch)
    admin = TestClient(app)
    setup_admin(admin)
    for note in ("", "ok"):
        r = admin.post("/api/governance/changes/chg_missing/decision", json={"approve": True, "note": note}, headers=H)
        assert r.status_code == 422 and "why" in r.json()["detail"]
    r = admin.post("/api/governance/changes/chg_missing/decision", json={"approve": True, "note": "reviewed the diff line by line"}, headers=H)
    assert r.status_code == 404


def test_audit_trail_is_for_admins_and_the_export_cannot_run_formulas(on, monkeypatch):  # noqa: F811
    no_mfa(monkeypatch)
    admin = TestClient(app)
    setup_admin(admin)
    tester = _client_for("tess", "tester", monkeypatch)
    audit("=HYPERLINK(1)", "export_probe", "+danger", {})
    assert tester.get("/api/governance/audit/export.csv").status_code == 403
    r = admin.get("/api/governance/audit/export.csv?search=export_probe")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    row = list(csv.reader(io.StringIO(r.text)))[1]
    assert row[1] == "'=HYPERLINK(1)" and row[3] == "'+danger"
    assert tester.get("/api/governance/audit/events?search=export_probe").status_code == 403
    assert [e["action"] for e in admin.get("/api/governance/audit/events?search=export_probe").json()] == ["export_probe"]


def test_governance_report_shows_only_this_workspaces_approvals():
    with session_scope() as s:
        s.add(WorkflowRun(id="run_gov_other", workflow="story_to_tests", project="OTHERWS", subject="OTHERWS-1"))
        s.add(Approval(id="apr_gov_other", run_id="run_gov_other", gate="review", title="Another team's secret story", status="approved",
                       payload={}, decided_by="x", decided_at=utcnow()))
    try:
        assert "secret story" not in str(detail.build("governance", project="PAY"))
        assert "secret story" in str(detail.build("governance", project="OTHERWS"))
    finally:
        with session_scope() as s:
            s.execute(delete(Approval).where(Approval.id == "apr_gov_other"))
            s.execute(delete(WorkflowRun).where(WorkflowRun.id == "run_gov_other"))


def test_governance_and_observability_reports_export():
    for name in ("governance", "observability"):
        r = detail.build(name, project="PAY", days=30)
        assert r["stats"] and r["sections"]
        assert detail.to_pdf(r)[:4] == b"%PDF" and r["title"] in detail.to_html(r)
