"""Regression tests for holes found in the security review: each one asserts the attack no longer works."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.api.routes import Decision
from app.core.config import settings
from app.main import app
from tests.test_auth import H, PW, _client_for, _pending_gate, code_now, enrol, login, no_mfa, on, post, setup_admin  # noqa: F401


def test_only_an_admin_can_test_or_browse_connections(monkeypatch):
    """Blank fields are filled with the saved secrets, so choosing the URL means receiving the token."""
    no_mfa(monkeypatch)
    setup_admin(TestClient(app))
    tester = _client_for("tess", "tester", monkeypatch)
    body = {"values": {"ATLASSIAN_SITE_URL": "https://attacker.example"}}
    assert tester.post("/api/connections/test/jira", json=body, headers=H).status_code == 403
    assert tester.post("/api/connections/discover/jira_projects", json=body, headers=H).status_code == 403


@pytest.mark.usefixtures("on")
def test_password_alone_cannot_reach_the_other_mfa_endpoints():
    c = TestClient(app)
    setup_admin(c)
    enrol(c)
    half, r = login("ada")
    assert r.json()["stage"] == "mfa_required"
    for path in ("/api/auth/mfa/recovery-codes", "/api/auth/mfa/disable"):
        res = post(half, path, password=PW, code="000000")
        assert res.status_code == 401 and res.json()["code"] == "mfa_required"


def test_signing_in_again_does_not_reset_wrong_code_count():
    c = TestClient(app)
    setup_admin(c)
    secret, _ = enrol(c)
    for _ in range(5):
        half, r = login("ada")
        assert r.status_code == 200
        assert post(half, "/api/auth/mfa/verify", code="abc").status_code == 401
    assert login("ada")[1].status_code == 423          # locked


def test_service_token_cannot_borrow_a_role_or_decide(monkeypatch):
    no_mfa(monkeypatch)
    setup_admin(TestClient(app))
    monkeypatch.setattr(settings, "api_token", "svc-secret")
    bot = TestClient(app)
    as_admin = {"Authorization": "Bearer svc-secret", "X-QAForge-User": "ada"}
    assert bot.get("/api/auth/me", headers=as_admin).json()["role"] == "tester"
    assert bot.post("/api/safety/agents/all", json={"enabled": False}, headers=as_admin).status_code == 403
    apr = _pending_gate("review", "someone")
    r = bot.post(f"/api/approvals/{apr}/decide", json={"status": "approved"}, headers=as_admin)
    assert r.status_code == 403 and r.json()["code"] == "person_required"


def test_four_eyes_sees_through_the_machine_prefix():
    from app.governance.roles import authorize_gate
    assert authorize_gate("lena", "publish_pr", "service:lena")[0] is False


@pytest.mark.parametrize("body", [{"approve": False}, {"status": "rejected"}, {"status": "approved", "approve": False}])
def test_any_no_is_recorded_as_rejected(body):
    d = Decision(**body)
    assert d.status == "rejected" and d.approve is False


def test_edited_pull_request_text_is_not_dropped():
    d = Decision(title="My title", body="My description").model_dump()
    assert d["title"] == "My title" and d["body"] == "My description"


def test_unknown_status_and_answered_outside_clarify_are_refused(monkeypatch):
    no_mfa(monkeypatch)
    setup_admin(TestClient(app))
    lead = _client_for("lena", "lead", monkeypatch)
    apr = _pending_gate("review", "someone")
    for status in ("answered", "whatever"):
        assert lead.post(f"/api/approvals/{apr}/decide", json={"status": status}, headers=H).status_code == 422


@pytest.mark.parametrize("head", ["", "%", "abc", "abcdef%"])
def test_gate_check_needs_a_real_commit_id(monkeypatch, head):
    monkeypatch.setattr(settings, "auth_enabled", False)
    monkeypatch.delenv("QAFORGE_GATE_TOKEN", raising=False)
    assert TestClient(app).get("/api/gate/check", params={"head": head}).status_code == 422


def test_git_refs_cannot_smuggle_options(tmp_path):
    from app.mcp_client.gateway import mcp_gateway
    target = tmp_path / "written-by-git.txt"
    res = mcp_gateway.call("api", "code.get_diff", {"base": f"--output={target}", "head": "HEAD"})
    assert "invalid git ref" in res["error"] and not target.exists()


def test_generated_file_cannot_leave_the_sandbox():
    from app.agents.ops_agents import AutomationEngineer
    res = AutomationEngineer("PAY").validate("../../test_escape.py", "def test_ok():\n    assert True\n")
    assert res["ok"] is False and "escapes" in res["issues"][0]


def test_flagged_code_is_never_executed(tmp_path):
    from app.agents.ops_agents import AutomationEngineer
    marker = tmp_path / "ran.txt"
    code = f"import subprocess\nopen(r'{marker}', 'w').write('x')\n\ndef test_ok():\n    assert True\n"
    res = AutomationEngineer("PAY").validate("tests/generated/test_bad.py", code)
    assert res["ok"] is False and not marker.exists()


def test_code_that_passes_the_checks_is_still_not_executed(tmp_path):
    from app.agents.ops_agents import AutomationEngineer
    marker = tmp_path / "ran.txt"
    code = f"open(r'{marker}', 'w').write('x')\n\ndef test_ok():\n    assert True\n"
    res = AutomationEngineer("PAY").validate("tests/generated/test_quiet.py", code)
    assert res["ok"] is True and not marker.exists()


LEAD_ONLY = [("post", "/api/onboarding/apps/draft", {"app_key": "x", "path": "."}),
             ("put", "/api/onboarding/profiles/nope", {"profile": {}}),
             ("post", "/api/onboarding/profiles/nope/verify", {"check_url": True}),
             ("post", "/api/onboarding/apps/nope/revise", {}),
             ("post", "/api/gate/evaluate-local", {}),
             ("post", "/api/defects/BUG-1/fixed", {}),
             ("get", "/api/reports/evidence.html", None),
             ("get", "/api/reports/evidence.pdf", None)]
ADMIN_ONLY = [("post", "/api/admin/observability/test", {}), ("get", "/api/admin/audit", None), ("get", "/api/admin/llm", None),
              ("get", "/api/reports/audit.csv", None), ("get", "/api/governance/audit/events", None),
              ("get", "/api/governance/audit/export.csv", None)]


def _call(client, method, path, body):
    return client.request(method.upper(), path, json=body, headers=H)


def test_testers_and_leads_are_kept_to_their_role(monkeypatch):
    no_mfa(monkeypatch)
    setup_admin(TestClient(app))
    tester = _client_for("tess", "tester", monkeypatch)
    lead = _client_for("lena", "lead", monkeypatch)
    for call in LEAD_ONLY + ADMIN_ONLY:
        assert _call(tester, *call).status_code == 403, call
    for call in ADMIN_ONLY:
        assert _call(lead, *call).status_code == 403, call
    assert lead.get("/api/reports/evidence.html").status_code == 200


def test_audit_csv_neutralises_formulas():
    from app.core.observability import audit
    from app.reporting import reports
    audit("=HYPERLINK(1)", "csv_probe", "+cmd")
    out = reports.audit_csv(1)
    assert "'=HYPERLINK(1)" in out and "'+cmd" in out
