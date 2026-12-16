"""Accounts, sessions and MFA. Roles are NOT invented here: the effective role comes from governance (policy.yaml)."""
from __future__ import annotations

import hashlib
import logging
import re
import secrets
import threading
import time
from collections import defaultdict, deque
from datetime import timedelta
from typing import Any, Optional

from sqlalchemy import func, select

from app.auth import crypto, passwords, totp
from app.core.config import settings
from app.core.observability import audit
from app.db.base import utcnow
from app.db.models import AuditEvent, AuthSession, ExternalIdentity, User
from app.db.session import session_scope
from app.governance.policy import policy

log = logging.getLogger("qaforge.auth")

COOKIE = "qaforge_session"
ROLES = ("tester", "lead", "admin")
USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{2,39}$")
PENDING_MINUTES = 10

DEFAULTS = {"mfa_required_roles": ["tester", "lead", "admin"], "session_hours": 12, "idle_minutes": 60,
            "password_min_length": 12, "max_failed_logins": 5, "lockout_minutes": 15, "role_source": "policy_then_db"}


class AuthError(Exception):
    def __init__(self, status: int, message: str, code: str = ""):
        super().__init__(message)
        self.status, self.message, self.code = status, message, code


def auth_policy() -> dict:
    return {**DEFAULTS, **(policy().get("auth") or {})}


def norm(username: str) -> str:
    return (username or "").strip().lower()


# --------------------------------------------------------------------------------------------------------- roles
def _policy_role(username: str) -> Optional[str]:
    return ((policy().get("roles") or {}).get("assignments") or {}).get(username)


def effective_role(username: str, db_role: str = "") -> tuple[str, str]:
    """(role, source). Governance wins: an assignment in policy.yaml beats what an admin set in the Users page."""
    assigned = _policy_role(username)
    if assigned:
        return assigned, "policy.yaml"
    if auth_policy()["role_source"] != "policy_only" and db_role in ROLES:
        return db_role, "set by an admin"
    return (policy().get("roles") or {}).get("default_role", "tester"), "default role"


def db_role(username: str) -> str:
    with session_scope() as s:
        u = s.scalar(select(User).where(User.username == norm(username)))
        return u.role if u else ""


def mfa_required_for(role: str) -> bool:
    return role in auth_policy()["mfa_required_roles"]


def public_user(u: User) -> dict:
    role, src = effective_role(u.username, u.role)
    now = utcnow()
    return {"username": u.username, "display_name": u.display_name or u.username, "email": u.email, "role": role, "role_source": src,
            "disabled": u.disabled, "mfa_enabled": u.mfa_enabled, "mfa_required": mfa_required_for(role),
            "must_change_password": u.must_change_password, "locked": bool(u.locked_until and u.locked_until > now),
            "last_login_at": u.last_login_at.isoformat() + "Z" if u.last_login_at else None,
            "created_at": u.created_at.isoformat() + "Z" if u.created_at else None}


def permissions(role: str) -> dict:
    r = policy().get("roles") or {}
    return {"gates": {g: role in roles for g, roles in (r.get("gate_permissions") or {}).items()},
            "admin_actions": role in (r.get("admin_actions") or []),
            "governance_approvers": role in (r.get("governance_approvers") or []),
            "onboarding_approvers": role in (r.get("onboarding_approvers") or []),
            "release_approvers": role in (r.get("release_approvers") or []),
            "manage_users": role in (r.get("admin_actions") or [])}


# ------------------------------------------------------------------------------------------------------- accounts
def user_count() -> int:
    with session_scope() as s:
        return s.scalar(select(func.count()).select_from(User)) or 0


def needs_setup() -> bool:
    return user_count() == 0


def _check_new_password(password: str, username: str) -> None:
    bad = passwords.problems(password, username, auth_policy()["password_min_length"])
    if bad:
        raise AuthError(422, "Password not accepted: " + "; ".join(bad) + ".", "weak_password")


def create_user(username: str, password: str, display_name: str = "", email: str = "", role: str = "tester",
                created_by: str = "", must_change: bool = False) -> dict:
    username = norm(username)
    if not USERNAME_RE.match(username):
        raise AuthError(422, "Username: 3 to 40 characters, lower-case letters, digits, dot, dash or underscore.")
    if role not in ROLES:
        raise AuthError(422, f"Role must be one of: {', '.join(ROLES)}.")
    _check_new_password(password, username)
    with session_scope() as s:
        if s.scalar(select(User).where(User.username == username)):
            raise AuthError(409, "That username is taken.")
        u = User(username=username, display_name=(display_name or username).strip()[:120], email=(email or "").strip()[:200], role=role,
                 password_hash=passwords.hash_password(password), must_change_password=must_change, created_by=created_by,
                 password_changed_at=utcnow())
        s.add(u)
        s.flush()
        out = public_user(u)
    audit(created_by or username, "user_created", username, {"role": role, "must_change": must_change})
    return out


def setup_first_admin(username: str, password: str, display_name: str, token: str, remote: bool) -> dict:
    if not needs_setup():
        raise AuthError(409, "Setup is already done. Sign in instead.")
    need = settings.bootstrap_token
    if need and not secrets.compare_digest(token or "", need):
        raise AuthError(403, "The setup token is wrong.")
    if remote and not need:
        raise AuthError(403, "Creating the first admin from another machine needs QAFORGE_BOOTSTRAP_TOKEN (or create the admin with "
                             "QAFORGE_ADMIN_USER / QAFORGE_ADMIN_PASSWORD or `python -m app.auth.cli create-user`).")
    return create_user(username, password, display_name, role="admin", created_by="setup")


def bootstrap_from_env() -> None:
    u, p = settings_env("QAFORGE_ADMIN_USER"), settings_env("QAFORGE_ADMIN_PASSWORD")
    if u and p and needs_setup():
        try:
            create_user(u, p, u, role="admin", created_by="env-bootstrap")
            log.warning("Created the first admin '%s' from QAFORGE_ADMIN_USER. Remove QAFORGE_ADMIN_PASSWORD from .env now.", u)
        except AuthError as e:
            log.error("Could not create the admin from QAFORGE_ADMIN_USER/PASSWORD: %s", e.message)
    elif settings.auth_enabled and needs_setup():
        log.warning("No users yet: open the web app and create the first admin on the Set-up page.")


def settings_env(name: str) -> str:
    import os
    return os.getenv(name, "").strip()


def list_users() -> list[dict]:
    with session_scope() as s:
        return [public_user(u) for u in s.scalars(select(User).order_by(User.username))]


def _active_admins(s, excluding: str = "") -> int:
    n = 0
    for u in s.scalars(select(User).where(User.disabled == False)):  # noqa: E712
        if u.username != excluding and effective_role(u.username, u.role)[0] == "admin":
            n += 1
    return n


def admin_update(actor: str, username: str, role: Optional[str] = None, disabled: Optional[bool] = None,
                 display_name: Optional[str] = None, email: Optional[str] = None) -> dict:
    username = norm(username)
    if username == actor and (role is not None or disabled is not None):
        raise AuthError(422, "You cannot change your own role or disable yourself. Ask another admin.")
    with session_scope() as s:
        u = s.scalar(select(User).where(User.username == username))
        if not u:
            raise AuthError(404, "User not found.")
        was_admin = effective_role(u.username, u.role)[0] == "admin" and not u.disabled
        changes: dict[str, Any] = {}
        if role is not None and role != u.role:
            if role not in ROLES:
                raise AuthError(422, f"Role must be one of: {', '.join(ROLES)}.")
            changes["role"] = [u.role, role]
            u.role = role
        if disabled is not None and disabled != u.disabled:
            changes["disabled"] = disabled
            u.disabled = disabled
        if display_name is not None:
            u.display_name = display_name.strip()[:120]
        if email is not None:
            u.email = email.strip()[:200]
        s.flush()
        if was_admin and (effective_role(u.username, u.role)[0] != "admin" or u.disabled) and _active_admins(s, excluding=username) == 0:
            raise AuthError(409, "There must always be one active admin.")
        out = public_user(u)
    if changes.get("disabled"):
        revoke_sessions(username)
    if changes:
        audit(actor, "user_updated", username, changes)
    return out


def admin_reset_password(actor: str, username: str) -> dict:
    username = norm(username)
    if is_entra_user(username):
        raise AuthError(409, "This person signs in with Microsoft. Reset their password in Entra ID.", "entra_user")
    temp = passwords.temporary_password()
    with session_scope() as s:
        u = s.scalar(select(User).where(User.username == username))
        if not u:
            raise AuthError(404, "User not found.")
        u.password_hash, u.must_change_password = passwords.hash_password(temp), True
        u.failed_count, u.locked_until, u.password_changed_at = 0, None, utcnow()
    revoke_sessions(username)
    audit(actor, "password_reset_by_admin", username)
    return {"username": username, "temporary_password": temp}


def admin_reset_mfa(actor: str, username: str) -> dict:
    username = norm(username)
    if username == actor:
        raise AuthError(422, "Reset your own MFA from the Account page; another admin must reset it if you are locked out.")
    with session_scope() as s:
        u = s.scalar(select(User).where(User.username == username))
        if not u:
            raise AuthError(404, "User not found.")
        u.mfa_enabled, u.mfa_secret_enc, u.mfa_pending_enc, u.recovery_hashes, u.mfa_last_step = False, "", "", [], 0
        out = public_user(u)
    revoke_sessions(username)
    audit(actor, "mfa_reset_by_admin", username)
    return out


def admin_unlock(actor: str, username: str) -> dict:
    with session_scope() as s:
        u = s.scalar(select(User).where(User.username == norm(username)))
        if not u:
            raise AuthError(404, "User not found.")
        u.failed_count, u.locked_until = 0, None
        out = public_user(u)
    audit(actor, "user_unlocked", norm(username))
    return out


# -------------------------------------------------------------------------------------------------------- sessions
def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _new_session(s, username: str, stage: str, amr: str, ip: str, ua: str) -> str:
    pol = auth_policy()
    token = secrets.token_urlsafe(32)
    life = timedelta(minutes=PENDING_MINUTES) if stage != "active" else timedelta(hours=pol["session_hours"])
    now = utcnow()
    s.add(AuthSession(token_hash=_hash(token), username=username, stage=stage, amr=amr, ip=ip[:64], user_agent=(ua or "")[:300],
                      created_at=now, last_seen=now, expires_at=now + life))
    return token


def session_from_token(token: str) -> Optional[dict]:
    if not token:
        return None
    pol = auth_policy()
    with session_scope() as s:
        row = s.scalar(select(AuthSession).where(AuthSession.token_hash == _hash(token)))
        if not row:
            return None
        now = utcnow()
        idle = timedelta(minutes=pol["idle_minutes"]) if row.stage == "active" else timedelta(minutes=PENDING_MINUTES)
        if row.expires_at <= now or row.last_seen + idle <= now:
            s.delete(row)
            return None
        u = s.scalar(select(User).where(User.username == row.username))
        if not u or u.disabled:
            s.delete(row)
            return None
        if (now - row.last_seen).total_seconds() > 30:
            row.last_seen = now
        user = public_user(u)
        return {"id": row.id, "stage": row.stage, "amr": row.amr, "username": u.username, "expires_at": row.expires_at.isoformat() + "Z",
                "user": user, "must_change_password": u.must_change_password}


def revoke_session(username: str, session_id: str) -> bool:
    with session_scope() as s:
        row = s.scalar(select(AuthSession).where(AuthSession.id == session_id, AuthSession.username == norm(username)))
        if row:
            s.delete(row)
        found = bool(row)
    if found:
        audit(norm(username), "session_revoked", norm(username), {"session": session_id, "by": "owner"})
    return found


def admin_revoke_session(actor: str, session_id: str) -> bool:
    with session_scope() as s:
        row = s.get(AuthSession, session_id)
        if not row:
            return False
        owner = row.username
        s.delete(row)
    audit(actor, "session_revoked", owner, {"session": session_id, "by": "admin"})
    return True


def list_all_sessions(current_id: str = "") -> list[dict]:
    """Every live signed-in session, for the admin view under Governance & security. Never returns tokens or their hashes."""
    now = utcnow()
    idle = timedelta(minutes=auth_policy()["idle_minutes"])
    with session_scope() as s:
        return [{"id": r.id, "username": r.username, "ip": r.ip, "user_agent": r.user_agent, "signed_in_with": r.amr,
                 "created_at": r.created_at.isoformat() + "Z", "last_seen": r.last_seen.isoformat() + "Z", "current": r.id == current_id}
                for r in s.scalars(select(AuthSession).where(AuthSession.stage == "active").order_by(AuthSession.last_seen.desc()))
                if r.expires_at > now and r.last_seen + idle > now]


# ------------------------------------------------------------------------------------------------- sign-in events
SIGN_IN_ACTIONS = ("login_success", "login_password_ok", "login_failed", "login_blocked_locked", "account_locked", "mfa_failed",
                   "recovery_code_used", "logout", "user_unlocked", "session_revoked", "sessions_revoked", "password_reset_by_admin",
                   "mfa_reset_by_admin")


def sign_in_events(days: int = 7, limit: int = 200) -> dict:
    """Sign-in, lockout and session events from the audit log, with 24-hour counts and the accounts locked right now."""
    now = utcnow()
    with session_scope() as s:
        rows = list(s.scalars(select(AuditEvent).where(AuditEvent.action.in_(SIGN_IN_ACTIONS), AuditEvent.ts >= now - timedelta(days=days))
                              .order_by(AuditEvent.ts.desc()).limit(limit)))
        counts = dict(s.execute(select(AuditEvent.action, func.count()).where(AuditEvent.action.in_(SIGN_IN_ACTIONS),
                                AuditEvent.ts >= now - timedelta(hours=24)).group_by(AuditEvent.action)).all())
        locked = [{"username": u.username, "until": u.locked_until.isoformat() + "Z"}
                  for u in s.scalars(select(User).where(User.locked_until > now).order_by(User.username))]
        events = [{"ts": r.ts.isoformat() + "Z", "action": r.action, "actor": r.actor, "account": r.target, "ip": (r.details or {}).get("ip", ""),
                   "reason": (r.details or {}).get("reason", "")} for r in rows]
    return {"events": events, "locked": locked,
            "last_24h": {"signed_in": counts.get("login_success", 0) + counts.get("recovery_code_used", 0),
                         "failed": counts.get("login_failed", 0) + counts.get("mfa_failed", 0),
                         "lockouts": counts.get("account_locked", 0), "tried_while_locked": counts.get("login_blocked_locked", 0)}}


def revoke_sessions(username: str, except_id: str = "") -> int:
    with session_scope() as s:
        rows = [r for r in s.scalars(select(AuthSession).where(AuthSession.username == norm(username))) if r.id != except_id]
        for r in rows:
            s.delete(r)
        return len(rows)


def logout(token: str) -> None:
    with session_scope() as s:
        row = s.scalar(select(AuthSession).where(AuthSession.token_hash == _hash(token or "")))
        if row:
            audit(row.username, "logout", row.username)
            s.delete(row)


def list_sessions(username: str, current_id: str = "") -> list[dict]:
    now = utcnow()
    with session_scope() as s:
        return [{"id": r.id, "ip": r.ip, "user_agent": r.user_agent, "created_at": r.created_at.isoformat() + "Z",
                 "last_seen": r.last_seen.isoformat() + "Z", "current": r.id == current_id}
                for r in s.scalars(select(AuthSession).where(AuthSession.username == norm(username), AuthSession.stage == "active")
                                   .order_by(AuthSession.last_seen.desc())) if r.expires_at > now]


# ----------------------------------------------------------------------------------------------------------- login
_ip_hits: dict[str, deque] = defaultdict(deque)
_ip_lock = threading.Lock()


def _throttle(ip: str, limit: int = 30, per: int = 300) -> None:
    now = time.time()
    with _ip_lock:
        q = _ip_hits[ip]
        while q and now - q[0] > per:
            q.popleft()
        if len(q) >= limit:
            raise AuthError(429, "Too many sign-in attempts from this address. Wait a few minutes.")
        q.append(now)


def _stage_for(u: User) -> str:
    if u.mfa_enabled:
        return "mfa_required"
    return "mfa_enroll" if mfa_required_for(effective_role(u.username, u.role)[0]) else "active"


def _register_failure(u: User, why: str) -> None:
    pol = auth_policy()
    u.failed_count = (u.failed_count or 0) + 1
    if u.failed_count >= pol["max_failed_logins"]:
        u.locked_until = utcnow() + timedelta(minutes=pol["lockout_minutes"])
        u.failed_count = 0
        audit(u.username, "account_locked", u.username, {"minutes": pol["lockout_minutes"], "after": why})


def login(username: str, password: str, ip: str = "", ua: str = "") -> dict:
    username = norm(username)
    _throttle(ip or "unknown")
    with session_scope() as s:
        u = s.scalar(select(User).where(User.username == username))
        if not u or u.disabled or not u.password_hash:
            passwords.burn_time()
            audit(username or "?", "login_failed", username, {"reason": "unknown or disabled", "ip": ip})
            raise AuthError(401, "Wrong username or password.")
        now = utcnow()
        if u.locked_until and u.locked_until > now:
            mins = int((u.locked_until - now).total_seconds() // 60) + 1
            audit(username, "login_blocked_locked", username, {"ip": ip})
            raise AuthError(423, f"This account is locked after too many wrong attempts. Try again in about {mins} minute(s), or ask an admin to unlock it.", "locked")
        if not passwords.verify_password(password or "", u.password_hash):
            _register_failure(u, "password")
            s.commit()
            audit(username, "login_failed", username, {"reason": "wrong password", "ip": ip})
            raise AuthError(401, "Wrong username or password.")
        stage = _stage_for(u)
        if stage != "mfa_required":      # with MFA the counter is only cleared by a right code, so signing in again cannot reset it
            u.failed_count = 0
        token = _new_session(s, username, stage, "pwd", ip, ua)
        if stage == "active":
            u.last_login_at = now
        out = {"stage": stage, "token": token, "user": public_user(u), "must_change_password": u.must_change_password}
    audit(username, "login_success" if stage == "active" else "login_password_ok", username, {"ip": ip, "next": stage})
    return out


def is_entra_user(username: str) -> bool:
    with session_scope() as s:
        return s.scalar(select(ExternalIdentity.id).where(ExternalIdentity.username == norm(username))) is not None


def _free_username(s, hint: str) -> str:
    for n in range(1, 1000):
        name = hint if n == 1 else f"{hint[:34]}-{n}"
        if not s.scalar(select(User.id).where(User.username == name)):
            return name
    raise AuthError(409, "Could not choose a username for this account. Ask an admin.")


def entra_sign_in(claims: dict, ip: str = "", ua: str = "") -> dict:
    """A person Microsoft Entra ID has verified (claims from a validated id_token). Their role comes from the Entra app
    roles on every sign-in; a policy.yaml assignment still wins. Never linked to an existing local account by email:
    the link is the Entra tenant + object id, so a look-alike email cannot take over a local account."""
    from app.auth import entra

    _throttle(ip or "unknown")
    sub, role = entra.subject(claims), entra.role_from(claims)
    if not role:
        audit("?", "login_failed", entra.email_of(claims) or sub, {"reason": "no QAForge app role in Entra", "ip": ip, "via": "entra"})
        raise AuthError(403, "Your Microsoft account has no QAForge role yet. Ask an admin to assign you one in Entra ID.", "no_role")
    created = False
    with session_scope() as s:
        link = s.scalar(select(ExternalIdentity).where(ExternalIdentity.subject == sub))
        u = s.scalar(select(User).where(User.username == link.username)) if link else None
        if u is None:
            username = _free_username(s, entra.username_hint(claims))
            u = User(username=username, password_hash="", created_by="entra", role=role)   # no password: local sign-in is impossible
            s.add(u)
            if link:
                link.username = username
            else:
                link = ExternalIdentity(provider="entra", subject=sub, username=username)
                s.add(link)
            created = True
        if u.disabled:
            audit(u.username, "login_failed", u.username, {"reason": "disabled in QAForge", "ip": ip, "via": "entra"})
            raise AuthError(403, "This account is disabled in QAForge. Ask an admin.", "disabled")
        changes = {"role": [u.role, role]} if not created and u.role != role else {}
        u.role = role
        u.display_name = str(claims.get("name") or u.display_name or u.username).strip()[:120]
        u.email = entra.email_of(claims)[:200] or u.email
        u.password_hash, u.must_change_password = "", False                                  # in case an old row had one
        now = utcnow()
        u.last_login_at = link.last_login_at = now
        s.flush()
        token = _new_session(s, u.username, "active", "entra", ip, ua)
        out = {"stage": "active", "token": token, "user": public_user(u), "must_change_password": False}
        username = u.username
    if created:
        audit("entra", "user_created", username, {"role": role, "via": "entra"})
    if changes:
        audit("entra", "user_updated", username, changes)
    audit(username, "login_success", username, {"ip": ip, "via": "entra"})
    return out


def _promote(s, row: AuthSession, u: User, ip: str, ua: str, amr: str) -> str:
    """After MFA: issue a fresh token (the pre-MFA one is discarded) so a session id seen earlier is worthless."""
    s.delete(row)
    s.flush()
    u.last_login_at = utcnow()
    return _new_session(s, u.username, "active", amr, ip, ua)


def mfa_verify(session_id: str, code: str, ip: str = "", ua: str = "") -> dict:
    with session_scope() as s:
        row = s.get(AuthSession, session_id)
        if not row or row.stage != "mfa_required":
            raise AuthError(409, "Start by signing in with your password.")
        u = s.scalar(select(User).where(User.username == row.username))
        now = utcnow()
        if u.locked_until and u.locked_until > now:
            raise AuthError(423, "This account is locked. Try again later or ask an admin.", "locked")
        used_recovery = False
        if totp.looks_like_recovery(code) and not code.strip().isdigit():
            h = totp.hash_recovery(code)
            hashes = list(u.recovery_hashes or [])
            ok = h in hashes
            if ok:
                hashes.remove(h)
                u.recovery_hashes = hashes
                used_recovery = True
        else:
            step = totp.verify(crypto.decrypt(u.mfa_secret_enc), code, u.mfa_last_step or 0)
            ok = step is not None
            if ok:
                u.mfa_last_step = step
        if not ok:
            _register_failure(u, "mfa")
            s.commit()
            audit(u.username, "mfa_failed", u.username, {"ip": ip})
            raise AuthError(401, "That code is not right. Check the time on your phone and try again.")
        u.failed_count = 0
        token = _promote(s, row, u, ip, ua, "pwd+recovery" if used_recovery else "pwd+totp")
        out = {"stage": "active", "token": token, "user": public_user(u), "must_change_password": u.must_change_password,
               "recovery_codes_left": len(u.recovery_hashes or [])}
    audit(out["user"]["username"], "recovery_code_used" if used_recovery else "login_success", out["user"]["username"], {"ip": ip, "mfa": True})
    return out


# ------------------------------------------------------------------------------------------------------------ MFA
def mfa_begin_setup(username: str) -> dict:
    with session_scope() as s:
        u = s.scalar(select(User).where(User.username == norm(username)))
        if u.mfa_enabled:
            raise AuthError(409, "MFA is already on. Turn it off first if you want to enrol a new phone.")
        secret = crypto.decrypt(u.mfa_pending_enc) if u.mfa_pending_enc else totp.new_secret()
        u.mfa_pending_enc = crypto.encrypt(secret)
    uri = totp.otpauth_uri(secret, u.username)
    return {"secret": secret, "uri": uri, "qr_svg": totp.qr_svg(uri)}


def _issue_recovery(u: User) -> list[str]:
    codes = totp.new_recovery_codes()
    u.recovery_hashes = [totp.hash_recovery(c) for c in codes]
    return codes


def mfa_complete_setup(session_id: str, code: str, ip: str = "", ua: str = "") -> dict:
    with session_scope() as s:
        row = s.get(AuthSession, session_id)
        if not row:
            raise AuthError(401, "Sign in again.")
        u = s.scalar(select(User).where(User.username == row.username))
        if u.mfa_enabled:
            raise AuthError(409, "MFA is already on.")
        if not u.mfa_pending_enc:
            raise AuthError(409, "Open the set-up step first to get a QR code.")
        secret = crypto.decrypt(u.mfa_pending_enc)
        step = totp.verify(secret, code, 0)
        if step is None:
            raise AuthError(401, "That code is not right. Check the time on your phone and try again.")
        u.mfa_secret_enc, u.mfa_pending_enc, u.mfa_enabled, u.mfa_last_step = crypto.encrypt(secret), "", True, step
        codes = _issue_recovery(u)
        token = None
        if row.stage != "active":
            token = _promote(s, row, u, ip, ua, "pwd+totp")
        out = {"recovery_codes": codes, "token": token, "user": public_user(u)}
    audit(out["user"]["username"], "mfa_enabled", out["user"]["username"])
    return out


def _confirm_sensitive(u: User, password: str, code: str) -> None:
    if not passwords.verify_password(password or "", u.password_hash):
        raise AuthError(401, "Your current password is not right.")
    if u.mfa_enabled:
        step = totp.verify(crypto.decrypt(u.mfa_secret_enc), code, u.mfa_last_step or 0)
        if step is None:
            raise AuthError(401, "That authenticator code is not right.")
        u.mfa_last_step = step


def mfa_disable(username: str, password: str, code: str) -> dict:
    with session_scope() as s:
        u = s.scalar(select(User).where(User.username == norm(username)))
        if mfa_required_for(effective_role(u.username, u.role)[0]):
            raise AuthError(403, "Your role must use MFA, so it cannot be turned off.")
        _confirm_sensitive(u, password, code)
        u.mfa_enabled, u.mfa_secret_enc, u.mfa_pending_enc, u.recovery_hashes, u.mfa_last_step = False, "", "", [], 0
        out = public_user(u)
    audit(username, "mfa_disabled", username)
    return out


def regenerate_recovery(username: str, password: str, code: str) -> list[str]:
    with session_scope() as s:
        u = s.scalar(select(User).where(User.username == norm(username)))
        if not u.mfa_enabled:
            raise AuthError(409, "Turn MFA on first.")
        _confirm_sensitive(u, password, code)
        codes = _issue_recovery(u)
    audit(username, "recovery_codes_regenerated", username)
    return codes


def change_password(username: str, current: str, new: str, keep_session_id: str = "") -> dict:
    _check_new_password(new, norm(username))
    with session_scope() as s:
        u = s.scalar(select(User).where(User.username == norm(username)))
        if not passwords.verify_password(current or "", u.password_hash):
            raise AuthError(401, "Your current password is not right.")
        if passwords.verify_password(new, u.password_hash):
            raise AuthError(422, "Choose a password you have not just used.")
        u.password_hash, u.must_change_password, u.password_changed_at = passwords.hash_password(new), False, utcnow()
        out = public_user(u)
    revoke_sessions(username, except_id=keep_session_id)
    audit(username, "password_changed", username)
    return out
