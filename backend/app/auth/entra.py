"""Sign in with Microsoft Entra ID: OpenID Connect, authorization-code flow with PKCE, one tenant only.

People and their roles are managed once in Entra ID (an app registration with the app roles `admin`, `lead`, `tester`)
and every QAForge installation that uses the same app registration accepts them. QAForge keeps a local user row so that
approvals, audit and workspace membership keep working, linked to the Entra account by tenant id + object id.

Settings (all four are needed to switch it on): ENTRA_TENANT_ID, ENTRA_CLIENT_ID, ENTRA_CLIENT_SECRET, ENTRA_REDIRECT_URI.
MFA is Entra's job (Conditional Access); local accounts and their MFA keep working as the break-glass way in."""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import re
import secrets
import ssl
import threading
import time
from typing import Any, Optional
from urllib.parse import urlencode

import httpx

from app.auth import crypto

log = logging.getLogger("qaforge.auth.entra")

FLOW_COOKIE = "qaforge_oidc"
FLOW_SECONDS = 600                                   # the person has 10 minutes to finish at Microsoft
ROLES_LOW_TO_HIGH = ("tester", "lead", "admin")
_GUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
LOGIN_HOST = "https://login.microsoftonline.com"


class EntraError(Exception):
    """`code` is safe to put in a URL (no personal data); `message` is for the person signing in."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


def config() -> dict[str, str]:
    return {k: os.getenv(f"ENTRA_{k.upper()}", "").strip() for k in ("tenant_id", "client_id", "client_secret", "redirect_uri")}


def enabled() -> bool:
    c = config()
    # one named tenant only: "common" / "organizations" would let any Microsoft account in
    return bool(_GUID.match(c["tenant_id"]) and c["client_id"] and c["client_secret"]
                and c["redirect_uri"].startswith(("https://", "http://localhost", "http://127.0.0.1")))


def issuer() -> str:
    return f"{LOGIN_HOST}/{config()['tenant_id']}/v2.0"


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _verify() -> Any:
    """The OS certificate store when truststore is installed (company proxies), else the default bundle. Never off."""
    try:
        import truststore
        return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except Exception:  # noqa: BLE001 - truststore is optional
        return True


# ------------------------------------------------------------------------------------------------- step 1: start
def begin() -> tuple[str, str]:
    """Returns (Microsoft sign-in URL, value for the short-lived encrypted flow cookie)."""
    if not enabled():
        raise EntraError("not_configured", "Microsoft sign-in is not set up on this server.")
    c = config()
    state, nonce, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(32), secrets.token_urlsafe(64)
    flow = crypto.encrypt(json.dumps({"state": state, "nonce": nonce, "verifier": verifier}))
    query = urlencode({
        "client_id": c["client_id"], "response_type": "code", "redirect_uri": c["redirect_uri"], "response_mode": "query",
        "scope": "openid profile email", "state": state, "nonce": nonce,
        "code_challenge": _b64url(hashlib.sha256(verifier.encode()).digest()), "code_challenge_method": "S256",
        "prompt": "select_account",
    })
    return f"{LOGIN_HOST}/{c['tenant_id']}/oauth2/v2.0/authorize?{query}", flow


# ---------------------------------------------------------------------------------------------- step 2: callback
def _read_flow(flow_cookie: str) -> dict:
    if not flow_cookie:
        raise EntraError("expired", "The sign-in took too long or started in another browser. Try again.")
    try:
        return json.loads(crypto._fernet().decrypt(flow_cookie.encode(), ttl=FLOW_SECONDS).decode())
    except Exception:  # noqa: BLE001 - tampered, from another server, or older than FLOW_SECONDS
        raise EntraError("expired", "The sign-in took too long or started in another browser. Try again.") from None


def _redeem(code: str, verifier: str) -> str:
    c = config()
    try:
        r = httpx.post(f"{LOGIN_HOST}/{c['tenant_id']}/oauth2/v2.0/token", timeout=15, verify=_verify(), data={
            "client_id": c["client_id"], "client_secret": c["client_secret"], "grant_type": "authorization_code",
            "code": code, "redirect_uri": c["redirect_uri"], "code_verifier": verifier, "scope": "openid profile email"})
    except httpx.HTTPError as e:
        log.warning("Entra token endpoint unreachable: %s", type(e).__name__)
        raise EntraError("unreachable", "Could not reach Microsoft to finish signing in. Try again.") from None
    if r.status_code != 200:
        err = (r.json() if r.headers.get("content-type", "").startswith("application/json") else {}).get("error", "")
        log.warning("Entra token endpoint returned HTTP %s %s", r.status_code, err)   # error code only, never the body
        raise EntraError("token", "Microsoft did not accept the sign-in. Ask an admin to check the Entra app settings.")
    token = (r.json() or {}).get("id_token")
    if not token:
        raise EntraError("token", "Microsoft did not return an identity token.")
    return token


_jwks_lock = threading.Lock()
_jwks: dict[str, Any] = {"keys": None, "at": 0.0}


def _signing_key(kid: str) -> Any:
    import jwt

    def load() -> dict:
        r = httpx.get(f"{LOGIN_HOST}/{config()['tenant_id']}/discovery/v2.0/keys", timeout=15, verify=_verify())
        r.raise_for_status()
        return {k.key_id: k.key for k in jwt.PyJWKSet.from_dict(r.json()).keys if k.key_id}

    with _jwks_lock:
        keys = _jwks["keys"]
        if keys is None or kid not in keys or time.time() - _jwks["at"] > 24 * 3600:   # Microsoft rolls keys: refetch on a new kid
            try:
                keys = load()
            except Exception as e:  # noqa: BLE001
                log.warning("Entra signing keys unavailable: %s", type(e).__name__)
                raise EntraError("unreachable", "Could not reach Microsoft to check the sign-in. Try again.") from None
            _jwks.update(keys=keys, at=time.time())
    if kid not in keys:
        raise EntraError("invalid", "The sign-in could not be verified.")
    return keys[kid]


def validate_id_token(id_token: str, nonce: str) -> dict:
    """Signature (RS256, Microsoft's published keys), audience, issuer, expiry, tenant and nonce."""
    import jwt

    c = config()
    try:
        kid = jwt.get_unverified_header(id_token).get("kid", "")
        claims = jwt.decode(id_token, _signing_key(kid), algorithms=["RS256"], audience=c["client_id"], issuer=issuer(),
                            leeway=60, options={"require": ["exp", "iat", "aud", "iss", "sub"]})
    except EntraError:
        raise
    except Exception as e:  # noqa: BLE001 - any jwt.InvalidTokenError or a malformed token
        log.warning("Entra id_token rejected: %s", type(e).__name__)
        raise EntraError("invalid", "The sign-in could not be verified.") from None
    if not secrets.compare_digest(str(claims.get("nonce", "")), nonce):
        raise EntraError("invalid", "The sign-in could not be verified.")
    if str(claims.get("tid", "")).lower() != c["tenant_id"].lower() or not claims.get("oid"):
        raise EntraError("invalid", "This account is not from the organisation QAForge is set up for.")
    return claims


def finish(flow_cookie: str, state: str, code: str) -> dict:
    flow = _read_flow(flow_cookie)
    if not state or not secrets.compare_digest(state, flow["state"]):
        raise EntraError("state", "The sign-in response did not match this browser. Try again.")
    if not code:
        raise EntraError("token", "Microsoft did not return a sign-in code.")
    return validate_id_token(_redeem(code, flow["verifier"]), flow["nonce"])


# ----------------------------------------------------------------------------------------------- claims -> person
def role_from(claims: dict) -> Optional[str]:
    """The highest QAForge role among the Entra app roles assigned to the person (values admin / lead / tester)."""
    given = {str(r).strip().lower() for r in (claims.get("roles") or []) if isinstance(r, str)}
    for role in reversed(ROLES_LOW_TO_HIGH):
        if role in given:
            return role
    return None


def subject(claims: dict) -> str:
    return f"entra:{str(claims['tid']).lower()}:{str(claims['oid']).lower()}"


def email_of(claims: dict) -> str:
    v = str(claims.get("email") or claims.get("preferred_username") or "").strip().lower()
    return v if "@" in v else ""


def username_hint(claims: dict) -> str:
    """A QAForge username (3-40 of a-z 0-9 . _ -) from the part of the email before @, or from the object id."""
    base = email_of(claims).split("@")[0]
    base = re.sub(r"[^a-z0-9._-]+", "-", base).strip("._-")[:34]
    if len(base) < 3:
        base = "user-" + str(claims.get("oid", ""))[:8].lower()
    return base
