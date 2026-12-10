"""Sign-in: setup, login, lockout, MFA (TOTP + recovery codes), sessions, CSRF, roles from governance, user administration."""
from __future__ import annotations

import copy
import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app.auth import passwords, service, totp
from app.core.config import settings
from app.db.models import AuditEvent, AuthSession, User, WorkflowRun
from app.db.session import session_scope
from app.governance.policy import policy as real_policy
from app.main import app

H = {"X-QAForge-CSRF": "1"}
PW = "Correct-Horse-91"


@pytest.fixture(autouse=True)
def on(monkeypatch):
    monkeypatch.setattr(settings, "auth_enabled", True)
    monkeypatch.setattr(settings, "bootstrap_token", "")
    monkeypatch.setattr(settings, "gov_trust_proxy_user", False)
    service._ip_hits.clear()
    with session_scope() as s:
        s.execute(delete(AuthSession)); s.execute(delete(User))
    yield
    with session_scope() as s:
        s.execute(delete(AuthSession)); s.execute(delete(User))


def no_mfa(monkeypatch, roles=()):
    monkeypatch.setattr(service, "auth_policy", lambda: {**service.DEFAULTS, "mfa_required_roles": list(roles)})


def post(c, path, **body):
    return c.post(path, json=body, headers=H)


def setup_admin(c, username="ada"):
    r = post(c, "/api/auth/setup", username=username, password=PW, display_name="Ada")
    assert r.status_code == 200, r.text
    return r


def code_now(secret, shift=0):
    return totp.code_at(secret, int(time.time() // 30) + shift)


def enrol(c):
    """Complete the mandatory MFA enrolment for the session in `c`; returns (secret, recovery_codes)."""
    secret = c.get("/api/auth/mfa/setup").json()["secret"]
    r = post(c, "/api/auth/mfa/enable", code=code_now(secret))
    assert r.status_code == 200, r.text
    return secret, r.json()["recovery_codes"]


def add_user(admin_client, username, role="tester", password=PW):
    r = post(admin_client, "/api/auth/users", username=username, role=role, password=password)
    assert r.status_code == 200, r.text
    with session_scope() as s:                                  # skip the forced first-login password change (tested separately)
        s.scalar(select(User).where(User.username == username)).must_change_password = False
    return r.json()


def login(username, password=PW, **kw):
    c = TestClient(app, **kw)
    r = post(c, "/api/auth/login", username=username, password=password)
    return c, r


def admin_client(monkeypatch):
    no_mfa(monkeypatch)
    c = TestClient(app)
    setup_admin(c)
    return c


# ----------------------------------------------------------------------------------------------- primitives
def test_totp_matches_the_rfc_6238_vector_and_blocks_replay():
    import base64
    sec = base64.b32encode(b"12345678901234567890").decode()
    assert totp.code_at(sec, 59 // 30) == "287082"
    s = totp.new_secret()
    step = totp.verify(s, totp.code_at(s, 1000), now=1000 * 30)
    assert step == 1000
    assert totp.verify(s, totp.code_at(s, 1000), last_step=1000, now=1000 * 30) is None        # the same code twice
    assert totp.verify(s, "000000x", now=0) is None


def test_password_rules_and_hash():
    h = passwords.hash_password(PW)
    assert h.startswith("scrypt$") and passwords.verify_password(PW, h) and not passwords.verify_password(PW + "x", h)
    assert passwords.problems("short") and passwords.problems("password1234") and passwords.problems("ada-ada-ada-1", "ada")
    assert not passwords.problems(PW, "ada") and not passwords.problems(passwords.temporary_password(), "ada")


# ---------------------------------------------------------------------------------------------------- guard
def test_api_needs_a_session_but_health_does_not():
    c = TestClient(app)
    assert c.get("/health").status_code == 200
    r = c.get("/api/insights")
    assert r.status_code == 401 and r.json()["code"] == "unauthenticated"
    assert c.get("/api/auth/status").json() == {**c.get("/api/auth/status").json(), "auth_enabled": True, "needs_setup": True}


def test_first_admin_setup_runs_once_and_remote_needs_a_token(monkeypatch):
    no_mfa(monkeypatch)
    remote = TestClient(app, client=("203.0.113.9", 5000))
    assert post(remote, "/api/auth/setup", username="ada", password=PW).status_code == 403          # not on this machine, no token set
    monkeypatch.setattr(settings, "bootstrap_token", "letmein-token")
    assert post(remote, "/api/auth/setup", username="ada", password=PW, token="nope").status_code == 403
    assert post(remote, "/api/auth/setup", username="ada", password="short", token="letmein-token").status_code == 422
    assert post(remote, "/api/auth/setup", username="ada", password=PW, token="letmein-token").status_code == 200
    assert post(TestClient(app), "/api/auth/setup", username="eve", password=PW, token="letmein-token").status_code == 409
    me = remote.get("/api/auth/me").json()
    assert me["username"] == "ada" and me["role"] == "admin" and me["permissions"]["manage_users"]


def test_login_session_and_headers_cannot_impersonate(monkeypatch):
    c = admin_client(monkeypatch)
    assert c.get("/api/insights").status_code == 200
    me = c.get("/api/auth/me", headers={"X-QAForge-User": "someone-else"}).json()
    assert me["username"] == "ada"                                              # the header is ignored once sign-in is on
    assert c.post("/api/auth/logout", headers=H).status_code == 200
    assert c.get("/api/insights").status_code == 401


def test_csrf_header_is_required_for_changes(monkeypatch):
    c = admin_client(monkeypatch)
    assert c.post("/api/auth/users", json={"username": "bob", "password": PW}).status_code == 403
    assert post(c, "/api/auth/users", username="bob", password=PW).status_code == 200


def test_wrong_passwords_lock_the_account_and_an_admin_unlocks(monkeypatch):
    ac = admin_client(monkeypatch)
    add_user(ac, "bob")
    for _ in range(5):
        _, r = login("bob", "Wrong-Password-1")
        assert r.status_code == 401 and r.json()["detail"] == "Wrong username or password."
    _, locked = login("bob")
    assert locked.status_code == 423 and "locked" in locked.json()["detail"]
    assert login("nobody", "x")[1].json()["detail"] == "Wrong username or password."                  # same message for unknown users
    assert post(ac, "/api/auth/users/bob/unlock").status_code == 200
    assert login("bob")[1].status_code == 200
    with session_scope() as s:
        acts = {e.action for e in s.scalars(select(AuditEvent).where(AuditEvent.target == "bob"))}
    assert {"login_failed", "account_locked", "user_unlocked", "login_success"} <= acts


# ------------------------------------------------------------------------------------------------------ MFA
def test_mfa_is_mandatory_enrolled_then_asked_at_every_login(monkeypatch):
    c = TestClient(app)
    assert setup_admin(c).json()["stage"] == "mfa_enroll"                       # default policy: every role needs MFA
    blocked = c.get("/api/insights")
    assert blocked.status_code == 401 and blocked.json()["code"] == "mfa_enroll"
    setup = c.get("/api/auth/mfa/setup").json()
    assert setup["uri"].startswith("otpauth://totp/QAForge:ada") and setup["secret"]
    assert (setup["qr_svg"] or "<svg").startswith("<svg")
    assert post(c, "/api/auth/mfa/enable", code="123456").status_code == 401
    r = post(c, "/api/auth/mfa/enable", code=code_now(setup["secret"]))
    assert r.status_code == 200 and len(r.json()["recovery_codes"]) == 10
    secret, codes = setup["secret"], r.json()["recovery_codes"]
    assert c.get("/api/insights").status_code == 200
    with session_scope() as s:                                                  # the secret is encrypted at rest
        assert secret not in s.scalar(select(User)).mfa_secret_enc

    c2, r = login("ada")
    assert r.json()["stage"] == "mfa_required"
    assert c2.get("/api/insights").status_code == 401
    before = c2.cookies.get(service.COOKIE)
    assert post(c2, "/api/auth/mfa/verify", code="000000").status_code == 401
    assert post(c2, "/api/auth/mfa/verify", code=code_now(secret, +1)).status_code == 200
    assert c2.cookies.get(service.COOKIE) != before                              # new token after MFA (no session fixation)
    assert c2.get("/api/insights").status_code == 200

    c3, _ = login("ada")                                                        # the same code cannot be used twice
    assert post(c3, "/api/auth/mfa/verify", code=code_now(secret, +1)).status_code == 401
    assert post(c3, "/api/auth/mfa/verify", code=codes[0]).status_code == 200  # a recovery code works once
    c4, _ = login("ada")
    assert post(c4, "/api/auth/mfa/verify", code=codes[0]).status_code == 401


def test_mfa_failures_count_towards_the_lockout(monkeypatch):
    c = TestClient(app)
    setup_admin(c)
    secret, _ = enrol(c)
    cc, _ = login("ada")
    for _ in range(5):
        post(cc, "/api/auth/mfa/verify", code="111111")
    assert login("ada")[1].status_code == 423


def test_optional_mfa_can_be_turned_on_and_off_when_the_role_allows(monkeypatch):
    ac = admin_client(monkeypatch)
    add_user(ac, "bob")
    c, r = login("bob")
    assert r.json()["stage"] == "active"                                       # not required for this policy
    setup = c.get("/api/auth/mfa/setup").json()
    assert post(c, "/api/auth/mfa/enable", code=code_now(setup["secret"])).status_code == 200
    assert post(c, "/api/auth/mfa/disable", password="wrong-pass-1", code=code_now(setup["secret"], 1)).status_code == 401
    assert post(c, "/api/auth/mfa/disable", password=PW, code=code_now(setup["secret"], 1)).status_code == 200
    assert not c.get("/api/auth/me").json()["mfa_enabled"]
    monkeypatch.setattr(service, "auth_policy", lambda: {**service.DEFAULTS, "mfa_required_roles": ["tester"]})
    assert post(c, "/api/auth/mfa/disable", password=PW, code="").status_code == 403    # required for the role: cannot switch it off


# --------------------------------------------------------------------------------------------------- sessions
def test_sessions_expire_and_can_be_revoked(monkeypatch):
    ac = admin_client(monkeypatch)
    add_user(ac, "bob")
    c, _ = login("bob")
    other, _ = login("bob")
    sess = c.get("/api/auth/sessions").json()
    assert len(sess) == 2 and sum(1 for x in sess if x["current"]) == 1
    sid = next(x["id"] for x in sess if not x["current"])
    assert c.delete(f"/api/auth/sessions/{sid}", headers=H).json()["ok"]
    assert other.get("/api/insights").status_code == 401
    with session_scope() as s:                                                  # idle too long
        row = s.scalar(select(AuthSession).where(AuthSession.username == "bob"))
        row.last_seen = row.last_seen.replace(year=row.last_seen.year - 1)
    assert c.get("/api/insights").status_code == 401


def test_changing_the_password_ends_other_sessions_and_checks_the_current_one(monkeypatch):
    ac = admin_client(monkeypatch)
    add_user(ac, "bob")
    c, _ = login("bob")
    other, _ = login("bob")
    assert post(c, "/api/auth/password", current="wrong", new="Another-Pass-77").status_code == 401
    assert post(c, "/api/auth/password", current=PW, new="short").status_code == 422
    assert post(c, "/api/auth/password", current=PW, new="Another-Pass-77").status_code == 200
    assert c.get("/api/insights").status_code == 200 and other.get("/api/insights").status_code == 401
    assert login("bob")[1].status_code == 401 and login("bob", "Another-Pass-77")[1].status_code == 200


# ------------------------------------------------------------------------------------- roles and governance
def test_new_users_must_change_the_temporary_password_and_roles_follow_governance(monkeypatch):
    ac = admin_client(monkeypatch)
    out = post(ac, "/api/auth/users", username="lena", role="lead").json()
    temp = out["temporary_password"]
    assert temp and out["user"]["role"] == "lead"
    c, r = login("lena", temp)
    assert r.json()["must_change_password"]
    blocked = c.get("/api/insights")
    assert blocked.status_code == 403 and blocked.json()["code"] == "must_change_password"
    assert post(c, "/api/auth/password", current=temp, new=PW).status_code == 200
    assert c.get("/api/insights").status_code == 200
    me = c.get("/api/auth/me").json()
    assert me["role"] == "lead" and me["permissions"]["gates"]["heal"] and not me["permissions"]["manage_users"]
    assert c.get("/api/auth/users").status_code == 403                          # only admins manage users

    pol = copy.deepcopy(real_policy())
    pol["roles"]["assignments"] = {"lena": "tester"}                              # policy.yaml beats what the Users page says
    monkeypatch.setattr(service, "policy", lambda: pol)
    me = c.get("/api/auth/me").json()
    assert me["role"] == "tester" and me["role_source"] == "policy.yaml" and not me["permissions"]["gates"]["heal"]
    monkeypatch.setattr(service, "auth_policy", lambda: {**service.DEFAULTS, "role_source": "policy_only"})
    assert service.effective_role("zed", "admin")[0] == pol["roles"]["default_role"]       # policy_only: the Users page role is ignored


def test_gate_decisions_use_the_signed_in_role_and_name(monkeypatch):
    ac = admin_client(monkeypatch)
    add_user(ac, "bob", "tester")
    c, _ = login("bob")
    r = post(c, "/api/stories/PAY-460/generate", user="somebody-else")
    assert r.status_code == 200
    with session_scope() as s:
        assert s.get(WorkflowRun, r.json()["run_id"]).created_by == "bob"          # the body name is ignored
    assert post(c, "/api/gate/runs/none/override", reason="x" * 30).status_code in (403, 422)
    assert c.get("/api/governance/whoami", params={"user": "ada"}).json() == {"user": "bob", "role": "tester", "roles_enforced": True}


def test_admin_guards(monkeypatch):
    ac = admin_client(monkeypatch)
    add_user(ac, "bob")
    assert post(ac, "/api/auth/users", username="Bad Name", password=PW).status_code == 422
    assert post(ac, "/api/auth/users", username="bob", password=PW).status_code == 409
    assert ac.patch("/api/auth/users/ada", json={"role": "tester"}, headers=H).status_code == 422       # not your own role
    assert ac.patch("/api/auth/users/bob", json={"role": "admin"}, headers=H).status_code == 200
    assert ac.patch("/api/auth/users/bob", json={"role": "boss"}, headers=H).status_code == 422
    bob, _ = login("bob")
    assert bob.patch("/api/auth/users/ada", json={"disabled": True}, headers=H).status_code == 200      # a second admin may do it
    assert ac.get("/api/auth/users").status_code == 401                                                  # ada's sessions were revoked
    # the last active admin cannot be removed
    assert bob.patch("/api/auth/users/bob", json={"disabled": True}, headers=H).status_code == 422
    solo = TestClient(app)
    assert post(solo, "/api/auth/login", username="ada", password=PW).status_code == 401                # disabled accounts cannot sign in
    assert bob.post("/api/auth/users/ada/reset-mfa", headers=H).status_code == 200
    assert "temporary_password" in bob.post("/api/auth/users/ada/reset-password", headers=H).json()


# ------------------------------------------------------------------------------- machine callers and other modes
def test_ci_tokens_and_webhooks(monkeypatch):
    anon = TestClient(app)
    monkeypatch.setenv("QAFORGE_GATE_TOKEN", "gate-secret")
    assert anon.post("/api/gate/evaluate", json={"facts": {}}).status_code == 401
    r = anon.post("/api/gate/evaluate", json={"facts": {"nope": 1}}, headers={"Authorization": "Bearer gate-secret"})
    assert r.status_code == 422                                                  # authenticated, then the facts are rejected
    assert anon.get("/api/insights", headers={"Authorization": "Bearer gate-secret"}).status_code == 401      # token is only for the gate
    monkeypatch.setattr(settings, "api_token", "svc-secret")
    assert anon.get("/api/insights", headers={"Authorization": "Bearer svc-secret"}).status_code == 200
    # webhooks: local machines pass; other machines need QAFORGE_WEBHOOK_TOKEN
    remote = TestClient(app, client=("203.0.113.9", 5000))
    assert remote.post("/api/webhooks/ci", json={}).status_code == 401
    monkeypatch.setattr(settings, "webhook_token", "hook-secret")
    assert remote.post("/api/webhooks/ci", json={}, headers={"X-QAForge-Webhook-Token": "hook-secret"}).status_code == 200
    assert anon.post("/api/webhooks/ci", json={}).status_code == 401           # a token is configured now: even local calls need it


def test_sso_proxy_identity_when_trusted(monkeypatch):
    c = TestClient(app)
    assert c.get("/api/auth/me", headers={"X-Forwarded-User": "priya"}).status_code == 401
    monkeypatch.setattr(settings, "gov_trust_proxy_user", True)
    assert c.get("/api/insights", headers={"X-Forwarded-User": "priya"}).status_code == 200
    assert c.get("/api/auth/me", headers={"X-Forwarded-User": "priya"}).json()["username"] == "priya"


def test_sign_in_off_keeps_the_old_behaviour(monkeypatch):
    monkeypatch.setattr(settings, "auth_enabled", False)
    c = TestClient(app)
    assert c.get("/api/insights").status_code == 200
    me = c.get("/api/auth/me", headers={"X-QAForge-User": "demo"}).json()
    assert me["username"] == "demo" and not me["auth_enabled"]
    assert post(c, "/api/auth/users", username="x", password=PW).status_code == 409


def test_readiness_reports_sign_in_and_mfa():
    from app.governance.readiness import compliance_checks
    checks = {c["id"]: c for c in compliance_checks()}
    assert checks["sign_in_with_mfa"]["passed"] and "MFA required for" in checks["sign_in_with_mfa"]["detail"]


# ------------------------------------------------------------------ ask a lead to approve a code gate
def _client_for(username, role, monkeypatch):
    service.create_user(username, PW, username.title(), "", role, created_by="test", must_change=False)
    c = TestClient(app)
    r = post(c, "/api/auth/login", username=username, password=PW)
    assert r.status_code == 200 and r.json()["stage"] == "active", r.text
    return c


def _pending_gate(gate, started_by):
    from app.db.models import Approval
    with session_scope() as s:
        wr = WorkflowRun(workflow="story_to_tests", project="PAY", subject="PAY-1", created_by=started_by, status="waiting_approval")
        s.add(wr); s.flush()
        a = Approval(id=f"apr_req_{gate}_{wr.id}", run_id=wr.id, gate=gate, title="t", payload={"files": []})
        s.add(a); s.flush()
        return a.id


def test_tester_cannot_decide_code_gate_but_can_ask_a_lead(monkeypatch):
    no_mfa(monkeypatch)
    setup_admin(TestClient(app))
    tester = _client_for("tess", "tester", monkeypatch)
    lead = _client_for("lena", "lead", monkeypatch)
    apr = _pending_gate("publish_pr", "tess")

    v = tester.get(f"/api/approvals/{apr}").json()
    assert v["can_decide"] is False and "publish_pr" in v["cannot_decide_reason"]
    assert tester.post(f"/api/approvals/{apr}/decide", json={"status": "approved"}, headers=H).status_code == 403

    r = tester.post(f"/api/approvals/{apr}/request-approval", json={"note": "tests pass, please push"}, headers=H)
    assert r.status_code == 200 and r.json()["request"]["by"] == "tess"
    assert tester.post(f"/api/approvals/{apr}/request-approval", json={}, headers=H).json().get("already") is True

    lv = lead.get(f"/api/approvals/{apr}").json()
    assert lv["can_decide"] is True and lv["request"]["note"] == "tests pass, please push"
    queue = [a for a in lead.get("/api/approvals").json() if a["id"] == apr][0]
    assert queue["request"]["by"] == "tess"
    # a lead does not need to ask
    assert lead.post(f"/api/approvals/{apr}/request-approval", json={}, headers=H).status_code == 409
    with session_scope() as s:
        assert s.scalar(select(AuditEvent).where(AuditEvent.action == "approval_requested", AuditEvent.target == apr))


def test_lead_who_started_the_run_may_ask_another_lead(monkeypatch):
    no_mfa(monkeypatch)
    setup_admin(TestClient(app))
    lead = _client_for("lena", "lead", monkeypatch)
    apr = _pending_gate("publish_pr", "lena")
    assert lead.get(f"/api/approvals/{apr}").json()["can_decide"] is False       # four-eyes
    assert lead.post(f"/api/approvals/{apr}/request-approval", json={"note": "second pair of eyes"}, headers=H).status_code == 200


def test_otlp_session_uses_os_trust_store_with_verification_on():
    from app.core import observability
    sess = observability._os_trust_session()
    assert sess is not None and sess.verify is True
    assert type(sess.get_adapter("https://cloud.langfuse.com")).__name__ == "_Adapter"


def test_otlp_skip_verify_really_ignores_a_bad_certificate(tmp_path, monkeypatch):
    """The exporter sends verify=True on each request; the skip option must still win (opt-in, trace exporter only)."""
    import ssl
    import subprocess
    import threading
    import http.server
    key, crt = tmp_path / "k.pem", tmp_path / "c.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(key), "-out", str(crt),
                    "-days", "1", "-subj", "/CN=localhost"], check=True, capture_output=True)
    srv = http.server.HTTPServer(("127.0.0.1", 0), http.server.SimpleHTTPRequestHandler)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); ctx.load_cert_chain(str(crt), str(key))
    srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    import requests
    from app.core import observability
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    url = f"https://127.0.0.1:{srv.server_address[1]}/"
    with pytest.raises(requests.exceptions.SSLError):
        requests.get(url, verify=True, timeout=5)
    # same flow the exporter uses: build via the module's code path
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_INSECURE_SKIP_VERIFY", "true")
    monkeypatch.setattr(observability.settings, "otel_endpoint", "https://127.0.0.1:1/v1/traces", raising=False)
    captured = {}
    import opentelemetry.exporter.otlp.proto.http.trace_exporter as te
    class Spy:
        def __init__(self, endpoint=None, session=None, **k): captured["session"] = session
        def export(self, spans): return None
        def shutdown(self): return None
        def force_flush(self, timeout_millis=0): return True
    monkeypatch.setattr(te, "OTLPSpanExporter", Spy)
    monkeypatch.setattr(observability, "_otel_tracer", None)
    observability._get_otel()
    try:
        assert captured["session"].get(url, verify=True, timeout=5).status_code in (200, 404)
    finally:
        srv.shutdown()


def test_otlp_skip_verify_survives_exporter_resetting_verify(tmp_path):
    """The OpenTelemetry exporter sets session.verify=True at start-up; the skip option must still work."""
    import datetime
    import ssl
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID
    from app.core import observability

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=1))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost")]), critical=False)
            .sign(key, hashes.SHA256()))
    (tmp_path / "c.pem").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    (tmp_path / "k.pem").write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                                                       serialization.NoEncryption()))

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200); self.end_headers(); self.wfile.write(b"ok")
        def log_message(self, *a): pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); ctx.load_cert_chain(tmp_path / "c.pem", tmp_path / "k.pem")
    srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"https://localhost:{srv.server_address[1]}/"
    try:
        import requests
        with pytest.raises(requests.exceptions.SSLError):
            requests.get(url, timeout=5)                                    # control: a self-signed cert is refused
        sess = observability._no_verify_session()
        sess.verify = True                                                  # what the exporter does at start-up
        assert sess.get(url, timeout=5).status_code == 200
    finally:
        srv.shutdown()


def test_langfuse_keys_become_basic_auth_header(monkeypatch):
    import base64
    from app.core import observability
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_HEADERS", raising=False)
    monkeypatch.setattr(settings, "langfuse_public_key", "pk-lf-abc")
    monkeypatch.setattr(settings, "langfuse_secret_key", "sk-lf-xyz")
    h = observability._otlp_headers()
    assert base64.b64decode(h["Authorization"].split()[1]).decode() == "pk-lf-abc:sk-lf-xyz"
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_HEADERS", "Authorization=Basic custom")
    assert observability._otlp_headers() == {}                      # the standard setting wins
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_HEADERS")
    monkeypatch.setattr(settings, "langfuse_secret_key", "")
    assert observability._otlp_headers() == {}


# ------------------------------------------------------------------------- Security page: sessions and sign-in events
def test_admin_sees_every_session_and_can_revoke_one(monkeypatch):
    no_mfa(monkeypatch)
    admin = TestClient(app)
    setup_admin(admin)
    add_user(admin, "tina")
    tina = login("tina")[0]
    listed = admin.get("/api/auth/admin/sessions").json()["sessions"]
    assert {s["username"] for s in listed} == {"ada", "tina"}
    assert sum(s["current"] for s in listed) == 1 and not any("token" in k for s in listed for k in s)
    sid = next(s["id"] for s in listed if s["username"] == "tina")
    assert tina.get("/api/auth/me").status_code == 200
    assert admin.delete(f"/api/auth/admin/sessions/{sid}", headers=H).status_code == 200
    assert tina.get("/api/auth/me").status_code == 401                            # signed out at once
    assert admin.delete(f"/api/auth/admin/sessions/{sid}", headers=H).status_code == 404
    with session_scope() as s:
        ev = s.scalar(select(AuditEvent).where(AuditEvent.action == "session_revoked", AuditEvent.target == "tina"))
        assert ev.actor == "ada" and ev.details["by"] == "admin"


def test_a_user_ends_their_own_session_only(monkeypatch):
    no_mfa(monkeypatch)
    admin = TestClient(app)
    setup_admin(admin)
    add_user(admin, "tina")
    add_user(admin, "tom")
    first, second, tom = (login(u)[0] for u in ("tina", "tina", "tom"))
    mine = first.get("/api/auth/sessions").json()
    assert len(mine) == 2
    other = next(s["id"] for s in mine if not s["current"])
    assert tom.delete(f"/api/auth/sessions/{other}", headers=H).json()["ok"] is False     # not tom's to end
    assert first.delete(f"/api/auth/sessions/{other}", headers=H).json()["ok"] is True
    assert second.get("/api/auth/me").status_code == 401 and first.get("/api/auth/me").status_code == 200


def test_testers_cannot_read_sessions_or_sign_in_events(monkeypatch):
    no_mfa(monkeypatch)
    admin = TestClient(app)
    setup_admin(admin)
    add_user(admin, "tina")
    tina = login("tina")[0]
    assert tina.get("/api/auth/admin/sessions").status_code == 403
    assert tina.get("/api/auth/admin/events").status_code == 403
    assert TestClient(app).get("/api/auth/admin/events").status_code == 401


def test_failed_logins_and_lockout_show_up_for_the_admin(monkeypatch):
    no_mfa(monkeypatch)
    with session_scope() as s:
        s.execute(delete(AuditEvent).where(AuditEvent.action.in_(service.SIGN_IN_ACTIONS)))
    admin = TestClient(app)
    setup_admin(admin)
    add_user(admin, "victim")
    tries = service.DEFAULTS["max_failed_logins"]
    for _ in range(tries):
        assert post(TestClient(app), "/api/auth/login", username="victim", password="wrong-password-123").status_code == 401
    assert post(TestClient(app), "/api/auth/login", username="victim", password=PW).status_code == 423
    out = admin.get("/api/auth/admin/events").json()
    assert out["last_24h"]["failed"] == tries and out["last_24h"]["lockouts"] == 1 and out["last_24h"]["tried_while_locked"] == 1
    assert [u["username"] for u in out["locked"]] == ["victim"]
    kinds = {e["action"] for e in out["events"] if e["account"] == "victim"}
    assert {"login_failed", "account_locked", "login_blocked_locked"} <= kinds
    assert "wrong-password-123" not in str(out)                                       # passwords are never logged
    assert post(admin, "/api/auth/users/victim/unlock").status_code == 200
    assert admin.get("/api/auth/admin/events").json()["locked"] == []
