"""Sign in with Microsoft Entra ID, offline: Microsoft's token and key endpoints are replaced by a local RSA key."""
from __future__ import annotations

import json
import time
from urllib.parse import parse_qs, urlparse

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app.auth import entra, service
from app.core.config import settings
from app.db.models import AuthSession, ExternalIdentity, User
from app.db.session import session_scope
from app.main import app

TENANT = "11111111-2222-3333-4444-555555555555"
CLIENT = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
OID = "99999999-8888-7777-6666-555555555555"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
H = {"X-QAForge-CSRF": "1"}


class _Resp:
    def __init__(self, status: int, body: dict):
        self.status_code, self._body, self.headers = status, body, {"content-type": "application/json"}

    def json(self):
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


@pytest.fixture
def ms(monkeypatch):
    """Configures Entra and fakes Microsoft. Set ms["claims"] (or ms["sign_with"]) before calling the callback."""
    monkeypatch.setattr(settings, "auth_enabled", True)
    monkeypatch.setattr(settings, "cookie_secure", False)
    monkeypatch.setattr(settings, "gov_trust_proxy_user", False)
    for k, v in {"TENANT_ID": TENANT, "CLIENT_ID": CLIENT, "CLIENT_SECRET": "test-only-secret",
                 "REDIRECT_URI": "http://localhost:8000/api/auth/entra/callback"}.items():
        monkeypatch.setenv(f"ENTRA_{k}", v)
    entra._jwks.update(keys=None, at=0.0)
    service._ip_hits.clear()
    state: dict = {"claims": {}, "sign_with": KEY, "token_calls": []}

    def fake_post(url, data=None, **_):
        assert url == f"https://login.microsoftonline.com/{TENANT}/oauth2/v2.0/token"
        assert data["code_verifier"] and data["client_secret"] == "test-only-secret"
        state["token_calls"].append(data)
        now = int(time.time())
        claims = {"iss": f"https://login.microsoftonline.com/{TENANT}/v2.0", "aud": CLIENT, "sub": "pairwise-sub", "tid": TENANT,
                  "oid": OID, "iat": now, "nbf": now, "exp": now + 3600, "nonce": state["nonce"],
                  "name": "Grace Hopper", "preferred_username": "Grace.Hopper@contoso.example", "roles": ["admin"], **state["claims"]}
        token = jwt.encode(claims, state["sign_with"], algorithm="RS256", headers={"kid": "k1"})
        return _Resp(200, {"id_token": token})

    def fake_get(url, **_):
        assert url == f"https://login.microsoftonline.com/{TENANT}/discovery/v2.0/keys"
        jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(KEY.public_key()))
        return _Resp(200, {"keys": [{**jwk, "kid": "k1", "use": "sig", "alg": "RS256"}]})

    monkeypatch.setattr(entra.httpx, "post", fake_post)
    monkeypatch.setattr(entra.httpx, "get", fake_get)
    with session_scope() as s:
        s.execute(delete(AuthSession)); s.execute(delete(ExternalIdentity)); s.execute(delete(User))
    yield state
    with session_scope() as s:
        s.execute(delete(AuthSession)); s.execute(delete(ExternalIdentity)); s.execute(delete(User))


def sign_in(c: TestClient, ms: dict, state_override: str = ""):
    r = c.get("/api/auth/entra/start", follow_redirects=False)
    assert r.status_code == 302, r.text
    q = parse_qs(urlparse(r.headers["location"]).query)
    ms["nonce"] = q["nonce"][0]
    return c.get("/api/auth/entra/callback", params={"code": "the-code", "state": state_override or q["state"][0]}, follow_redirects=False)


def error_of(r) -> str:
    return (parse_qs(urlparse(r.headers["location"]).query).get("sso_error") or [""])[0]


def test_status_reports_microsoft_sign_in_only_when_fully_configured(ms, monkeypatch):
    c = TestClient(app)
    assert c.get("/api/auth/status").json()["entra"] is True
    monkeypatch.setenv("ENTRA_TENANT_ID", "common")              # multi-tenant would let any Microsoft account in
    assert c.get("/api/auth/status").json()["entra"] is False
    assert error_of(c.get("/api/auth/entra/start", follow_redirects=False)) == "not_configured"


def test_start_uses_pkce_state_and_nonce(ms):
    c = TestClient(app)
    r = c.get("/api/auth/entra/start", follow_redirects=False)
    url = urlparse(r.headers["location"])
    q = parse_qs(url.query)
    assert url.netloc == "login.microsoftonline.com" and url.path == f"/{TENANT}/oauth2/v2.0/authorize"
    assert q["code_challenge_method"] == ["S256"] and q["client_id"] == [CLIENT] and q["state"] and q["nonce"]
    assert "test-only-secret" not in r.headers["location"]
    assert entra.FLOW_COOKIE in r.headers["set-cookie"] and "HttpOnly" in r.headers["set-cookie"]


def test_first_sign_in_creates_the_user_with_the_entra_role(ms):
    c = TestClient(app)
    r = sign_in(c, ms)
    assert r.status_code == 302 and r.headers["location"] == settings.frontend_origin.rstrip("/") + "/"
    me = c.get("/api/auth/me").json()
    assert me["username"] == "grace.hopper" and me["role"] == "admin" and me["stage"] == "active"
    assert me["session"]["amr"] == "entra" and me["email"] == "grace.hopper@contoso.example"
    with session_scope() as s:
        link = s.scalar(select(ExternalIdentity))
        assert link.subject == f"entra:{TENANT}:{OID}" and link.username == "grace.hopper"
        assert s.scalar(select(User).where(User.username == "grace.hopper")).password_hash == ""


def test_next_sign_in_finds_the_same_person_by_object_id_and_syncs_the_role(ms):
    c = TestClient(app)
    sign_in(c, ms)
    ms["claims"] = {"preferred_username": "g.hopper@contoso.example", "roles": ["tester", "lead"]}
    c2 = TestClient(app)
    sign_in(c2, ms)
    me = c2.get("/api/auth/me").json()
    assert me["username"] == "grace.hopper" and me["role"] == "lead"
    with session_scope() as s:
        assert len(list(s.scalars(select(User)))) == 1


def test_no_app_role_means_no_entry(ms):
    ms["claims"] = {"roles": []}
    c = TestClient(app)
    r = sign_in(c, ms)
    assert error_of(r) == "no_role"
    assert c.get("/api/auth/me").status_code == 401
    with session_scope() as s:
        assert s.scalar(select(User)) is None


@pytest.mark.parametrize("change,expected", [
    ({"aud": "someone-else"}, "invalid"),
    ({"tid": "00000000-0000-0000-0000-000000000000"}, "invalid"),
    ({"iss": "https://login.microsoftonline.com/other/v2.0"}, "invalid"),
    ({"exp": int(time.time()) - 3600}, "invalid"),
    ({"nonce": "replayed"}, "invalid"),
])
def test_tokens_that_fail_a_check_are_refused(ms, change, expected):
    ms["claims"] = change
    c = TestClient(app)
    assert error_of(sign_in(c, ms)) == expected
    assert c.get("/api/auth/me").status_code == 401


def test_a_token_signed_by_another_key_is_refused(ms):
    ms["sign_with"] = OTHER_KEY
    assert error_of(sign_in(TestClient(app), ms)) == "invalid"


def test_a_wrong_state_is_refused_before_redeeming_the_code(ms):
    r = sign_in(TestClient(app), ms, state_override="forged")
    assert error_of(r) == "state" and ms["token_calls"] == []


def test_callback_without_the_flow_cookie_is_refused(ms):
    r = TestClient(app).get("/api/auth/entra/callback", params={"code": "x", "state": "y"}, follow_redirects=False)
    assert error_of(r) == "expired"


def test_cancel_at_microsoft_returns_to_login(ms):
    r = TestClient(app).get("/api/auth/entra/callback", params={"error": "access_denied"}, follow_redirects=False)
    assert error_of(r) == "cancelled"


def test_disabled_in_qaforge_stays_disabled(ms):
    sign_in(TestClient(app), ms)
    with session_scope() as s:
        s.scalar(select(User).where(User.username == "grace.hopper")).disabled = True
    c = TestClient(app)
    assert error_of(sign_in(c, ms)) == "disabled"
    assert c.get("/api/auth/me").status_code == 401


def test_an_existing_local_account_with_the_same_name_is_never_taken_over(ms):
    service.create_user("grace.hopper", "Correct-Horse-91", role="tester")
    c = TestClient(app)
    sign_in(c, ms)
    assert c.get("/api/auth/me").json()["username"] == "grace.hopper-2"
    assert service.login("grace.hopper", "Correct-Horse-91")["user"]["role"] == "tester"


def test_microsoft_users_have_no_local_password(ms):
    sign_in(TestClient(app), ms)
    with pytest.raises(service.AuthError):
        service.login("grace.hopper", "")
    with pytest.raises(service.AuthError) as e:
        service.admin_reset_password("someone", "grace.hopper")
    assert e.value.code == "entra_user"
