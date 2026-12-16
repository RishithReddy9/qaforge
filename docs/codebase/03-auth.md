# 3. Authentication, sessions, MFA, roles and Entra ID

Package: `backend/app/auth/` (`service.py`, `middleware.py`, `passwords.py`, `totp.py`, `crypto.py`, `entra.py`, `cli.py`),
routes in `backend/app/api/auth_routes.py`, roles in `backend/app/governance/roles.py`, rules in
`backend/app/governance/policy.yaml` (`auth:` and `roles:`). Frontend: `frontend/app/login/page.tsx`,
`frontend/app/account/page.tsx`, `frontend/app/users/page.tsx`, `frontend/app/lib/auth.tsx`, `frontend/app/components/MfaEnroll.tsx`.

> The Microsoft Entra ID sign-in (`auth/entra.py`, `entra_sign_in`, `/api/auth/entra/*`, the `ExternalIdentity` table and
> the login/account page changes) is in the working tree but **not yet committed**. It is documented here as part of the codebase.

## 3.1 Model

```mermaid
flowchart TB
  subgraph who[Who is calling]
    A1[QAFORGE_AUTH=on default:<br/>httpOnly session cookie] --> U
    A2[GOV_TRUST_PROXY_USER=true:<br/>X-Authenticated-User from your SSO proxy] --> U
    A3[QAFORGE_AUTH=off local demos:<br/>X-QAForge-User header / body name] --> U
    U[username]
  end
  U --> R[effective role:<br/>policy.yaml assignments → Users page role → default_role]
  R --> G[gate permissions, four-eyes, admin actions]
```

* Three roles, ranked `tester < lead < admin` (`governance/roles.py:20`).
* **Governance owns roles, not the auth code.** `service.py:1` says it in its docstring, and `effective_role` implements it:

```python
# backend/app/auth/service.py:54-61
def effective_role(username: str, db_role: str = "") -> tuple[str, str]:
    """(role, source). Governance wins: an assignment in policy.yaml beats what an admin set in the Users page."""
    assigned = _policy_role(username)
    if assigned:
        return assigned, "policy.yaml"
    if auth_policy()["role_source"] != "policy_only" and db_role in ROLES:
        return db_role, "set by an admin"
    return (policy().get("roles") or {}).get("default_role", "tester"), "default role"
```

`auth_policy()` merges `DEFAULTS` (`service.py:31-32`) with the `auth:` block of `policy.yaml`:

```yaml
# backend/app/governance/policy.yaml:49-57
auth:
  mfa_required_roles: [tester, lead, admin]   # these roles must use an authenticator app (TOTP); others may opt in
  session_hours: 12                           # a session ends this long after sign-in
  idle_minutes: 60                            # ... or after this long without activity
  password_min_length: 12
  max_failed_logins: 5                        # then the account is locked
  lockout_minutes: 15
  role_source: policy_then_db                 # policy_then_db: assignments below win, else the role an admin set in Users.
                                              # policy_only: only 'assignments' count; everyone else is default_role.
```

Because `policy.yaml` is a governed artifact, changing a session length or MFA rule is itself a change that needs approval
(see [16-governance.md](16-governance.md)).

## 3.2 Local accounts

### Creating the first admin

Three ways, all ending in `create_user(..., role="admin")`:

1. **Set-up page** (`POST /api/auth/setup`, `auth_routes.py:142-148`). Allowed only when there are no users. From a
   non-local address it requires `QAFORGE_BOOTSTRAP_TOKEN` (`setup_first_admin`, `service.py:131-140`), so a freshly deployed
   public VM cannot be claimed by whoever opens it first.
2. **Environment** (`bootstrap_from_env`, `service.py:143-152`): `QAFORGE_ADMIN_USER` + `QAFORGE_ADMIN_PASSWORD` at
   startup; the log tells you to remove the password afterwards.
3. **CLI** (`auth/cli.py`): `python -m app.auth.cli create-user ada --role admin`, also `reset-password`, `reset-mfa`,
   `unlock`, `list`. Anyone who can run it already controls the machine; actions are audited as actor `cli`.

### Passwords (`auth/passwords.py`)

* scrypt from the standard library, `N=2**14, r=8, p=1`, 16-byte salt, stored as `scrypt$N$r$p$salt$hash` (lines 10-26).
  Verification uses `hmac.compare_digest`.
* `burn_time()` (lines 41-46) runs a dummy verification for an unknown user, so response time does not reveal whether an
  account exists.
* `problems()` (lines 49-60) enforces the rules: minimum length from policy, no username inside, not just a common word plus
  digits (`COMMON_WORDS`), at least 5 distinct characters, a mix of letters and non-letters.
* `temporary_password()` creates `xxxx-xxxx-xxxx7`, shown once to the admin; the user must change it (`must_change_password`).

### Sign-in flow

```mermaid
sequenceDiagram
  participant B as Browser
  participant A as /api/auth
  participant S as auth.service
  B->>A: POST /login {username,password}
  A->>S: login()
  S->>S: _throttle(ip) 30/5min
  S->>S: locked? verify scrypt
  alt MFA enabled
    S-->>B: cookie(stage=mfa_required, 10 min)
    B->>A: POST /mfa/verify {code}
    A->>S: mfa_verify(): TOTP or recovery code
    S-->>B: NEW cookie(stage=active)
  else MFA required by role but not enrolled
    S-->>B: cookie(stage=mfa_enroll)
    B->>A: GET /mfa/setup → QR, POST /mfa/enable {code}
    S-->>B: NEW cookie(stage=active) + 10 recovery codes
  else
    S-->>B: cookie(stage=active, 12 h)
  end
```

Key code (`service.py:401-428`):

```python
def login(username: str, password: str, ip: str = "", ua: str = "") -> dict:
    username = norm(username)
    _throttle(ip or "unknown")
    with session_scope() as s:
        u = s.scalar(select(User).where(User.username == username))
        if not u or u.disabled or not u.password_hash:
            passwords.burn_time()
            audit(username or "?", "login_failed", username, {"reason": "unknown or disabled", "ip": ip})
            raise AuthError(401, "Wrong username or password.")
        ...
        stage = _stage_for(u)
        if stage != "mfa_required":      # with MFA the counter is only cleared by a right code, so signing in again cannot reset it
            u.failed_count = 0
        token = _new_session(s, username, stage, "pwd", ip, ua)
```

Notable details:

* `not u.password_hash` refuses accounts created by Entra (they have no password), so a Microsoft user can never be signed in
  with a guessed local password.
* Lockout: `_register_failure` counts wrong passwords *and* wrong MFA codes; after `max_failed_logins` the account is locked
  for `lockout_minutes` (`service.py:392-398`). The failure counter is only reset by a correct MFA code, so an attacker who
  knows the password cannot reset it by signing in again.
* Per-IP throttle: 30 attempts per 5 minutes (`_throttle`, lines 375-383), in-memory.

### Sessions

* The cookie `qaforge_session` holds a random 32-byte token; **only its SHA-256 is stored** (`AuthSession.token_hash`), so a
  database leak does not leak live sessions (`service.py:250-261`).
* A session has a `stage` (`mfa_required` / `mfa_enroll` / `active`) and an `amr` ("how the person proved who they are":
  `pwd`, `pwd+totp`, `pwd+recovery`, `entra`).
* Half-signed-in sessions live 10 minutes (`PENDING_MINUTES`). Active ones end after `session_hours` or `idle_minutes` of
  inactivity; `last_seen` is only written every 30 s to avoid a write per request (`session_from_token`, lines 264-285).
* **Session fixation is prevented**: after MFA, `_promote` deletes the pre-MFA row and issues a *new* token (lines 491-496).
* Disabling a user, resetting their password or MFA revokes all their sessions. Changing your own password revokes every
  session except the current one (`change_password`, lines 610-622).
* The cookie is set in one place (`_reply`, `auth_routes.py:27-33`): `httponly=True`, `samesite` from
  `QAFORGE_COOKIE_SAMESITE` (`lax` default; `none` forces `secure`), `secure` from `QAFORGE_COOKIE_SECURE`.

### MFA (`auth/totp.py`, `auth/crypto.py`)

* RFC 6238 TOTP implemented in ~20 lines: SHA-1, 6 digits, 30 s, ±1 step window. `verify` refuses a step `<= last_step`,
  which blocks **replay** of a code already used (`totp.py:28-37`; `User.mfa_last_step`).
* The QR image is an inline SVG from the optional `segno` package, dark on **white** so phones can scan it in dark mode
  (`totp.py:44-50`). Without `segno` the manual key still works.
* 10 recovery codes (`xxxx-xxxx-xxxx-xxxx`), stored only as SHA-256 hashes and removed when used (`mfa_verify`,
  `service.py:509-516`).
* TOTP secrets are encrypted at rest with Fernet; the key is derived from `QAFORGE_SECRET_KEY`, or a random key created once in
  `data/secret.key` with mode `0600` (`crypto.py:17-35`). The same Fernet key also encrypts saved connection tokens and the
  Entra flow cookie.
* Turning MFA off or regenerating recovery codes needs the current password *and* a current code (`_confirm_sensitive`), and
  is refused for roles in `mfa_required_roles`.

## 3.3 The middleware (`auth/middleware.py`)

Every `/api` request passes through `AuthMiddleware.dispatch`:

```python
# backend/app/auth/middleware.py:14-51
OPEN = {"/api/auth/status", "/api/auth/login", "/api/auth/setup",
        "/api/auth/entra/start", "/api/auth/entra/callback"}         # Microsoft sign-in: both are top-level GET navigations
ANY_STAGE = {"/api/auth/me", "/api/auth/logout"}            # a half-signed-in session may call these
# ... and only these MFA steps: /mfa/disable and /mfa/recovery-codes need a fully signed-in session
MFA_STEPS = {"/api/auth/mfa/verify", "/api/auth/mfa/setup", "/api/auth/mfa/enable"}
SAFE = {"GET", "HEAD", "OPTIONS"}
...
        sess = service.session_from_token(request.cookies.get(service.COOKIE, ""))
        if not sess:
            return _deny(401, "Sign in to continue.", "unauthenticated")
        request.state.auth_session = sess
        if sess["stage"] != "active":
            if path in ANY_STAGE or path in MFA_STEPS:
                request.state.auth_user = sess["username"]
                return await self._csrf_then(request, call_next)
            return _deny(401, "Finish signing in (authenticator code).", sess["stage"])
        if sess["must_change_password"] and not (path in ANY_STAGE or path == "/api/auth/password"):
            return _deny(403, "You must choose a new password before continuing.", "must_change_password")
```

* **CSRF**: every non-GET request must carry `X-QAForge-CSRF: 1` (`_csrf_then`, lines 53-56). A cross-site form or `<img>`
  cannot set a custom header, and a cross-site `fetch` with a custom header triggers a CORS preflight that the CORS allow-list
  refuses. Combined with `SameSite=Lax` cookies this is the CSRF defence. The frontend's `get()`/`send()` helpers always add the header
  (`headers()`, `frontend/app/lib/api.ts:27-33`).
* **No machine tokens, no webhooks.** The docstring is explicit: there is no API token path; `/health` and the sign-in
  endpoints are the only unauthenticated routes.
* `request.state.auth_user` is what `governance.roles.resolve_user` reads; when auth is on, names in headers or bodies are
  ignored, so nobody can act as someone else (`roles.py:45-58`).

## 3.4 Roles and permissions (`governance/roles.py`)

```yaml
# backend/app/governance/policy.yaml:24-41
roles:
  default_role: tester     # anyone not listed below. Order: tester < lead < admin
  assignments: {}          # e.g.  priya: lead   ravi: admin
  gate_permissions:
    clarify: [tester, lead, admin]
    review: [tester, lead, admin]
    analysis_comment: [tester, lead, admin]   # posting the analysis comment on the Jira story
    quarantine: [lead, admin]                 # commits to the repository
    bug: [tester, lead, admin]
    low_confidence: [tester, lead, admin]
    heal: [lead, admin]
    automation: [lead, admin]
    publish_pr: [lead, admin]            # push the branch to GitHub and open the pull request
  admin_actions: [admin]                 # agent kill switch / budgets, team-memory edits, retention, sealing
  governance_approvers: [lead, admin]    # approve or reject registry changes
  onboarding_approvers: [lead, admin]    # confirm an application profile (one-time onboarding)
  release_approvers: [lead, admin]       # sign off a release and check test evidence on the server's copy of the code
  four_eyes_gates: [heal, automation, publish_pr, quarantine]    # the decider must not be the person who started the run
```

```python
# backend/app/governance/roles.py:65-80
def authorize_gate(user: str, gate: str, run_started_by: str = "") -> tuple[bool, str]:
    r = policy().get("roles", {})
    role = role_of(user)
    allowed = (r.get("gate_permissions") or {}).get(gate)
    if allowed is not None and not _allowed(role, allowed):
        return False, f"role '{role}' may not decide '{gate}' gates (allowed: {', '.join(allowed)})"
    if gate in (r.get("four_eyes_gates") or []) and run_started_by and person(user) == person(run_started_by):
        return False, f"'{gate}' needs a second person: {user} started this run and cannot approve it"
    return True, ""


def can_decide(user: str, gate: str, run_started_by: str = "") -> tuple[bool, str]:
    """What the UI asks before showing approve buttons. Always true when roles are not enforced (demo mode)."""
    if not enforced():
        return True, ""
    return authorize_gate(user, gate, run_started_by)
```

* **Four-eyes**: code-touching gates (`heal`, `automation`, `publish_pr`, `quarantine`) need a lead/admin *who did not start
  the run*. `person()` strips `service:`/`ci:` prefixes so a machine label cannot be used to get round it.
* `can_decide` is what the API reports to the browser; a tester sees "Send approval request to lead" instead of the decision
  buttons (rendered read-only with `<fieldset disabled>`, see [18-frontend.md](18-frontend.md)).
* `authorize_gate_or_403` audits `authorization_denied`, or `authorization_would_deny` when roles are not enforced (useful to
  see what *would* break before switching enforcement on).
* `require_role(request, "admin_actions" | "governance_approvers" | ...)` guards admin endpoints.
* `enforced()` is true whenever sign-in is on, or `GOV_ENFORCE_ROLES=true` for the proxy/off modes.

`service.permissions(role)` (`service.py:84-91`) turns this into a dict the frontend uses to show or hide controls
(`/api/auth/me` → `permissions`).

### User administration

`/api/auth/users*` (admin only): list, create (with a temporary password), change role/disable, reset password, reset MFA,
unlock, revoke sessions. Guards in `admin_update` (`service.py:173-204`): you cannot change your own role or disable yourself,
and **there must always be one active admin** (409 otherwise). Admin views of every live session and the last 7 days of
sign-in events (`list_all_sessions`, `sign_in_events`) feed the "Sign-ins" panel under Governance & security
(`frontend/app/components/admin/SignIns.tsx`).

## 3.5 Sign in with Microsoft Entra ID (`auth/entra.py`) — uncommitted

OpenID Connect, authorization-code flow with PKCE, **single tenant only**. Switched on when all four of `ENTRA_TENANT_ID`,
`ENTRA_CLIENT_ID`, `ENTRA_CLIENT_SECRET`, `ENTRA_REDIRECT_URI` are set:

```python
# backend/app/auth/entra.py:49-53
def enabled() -> bool:
    c = config()
    # one named tenant only: "common" / "organizations" would let any Microsoft account in
    return bool(_GUID.match(c["tenant_id"]) and c["client_id"] and c["client_secret"]
                and c["redirect_uri"].startswith(("https://", "http://localhost", "http://127.0.0.1")))
```

```mermaid
sequenceDiagram
  participant B as Browser
  participant Q as QAForge /api/auth/entra
  participant M as login.microsoftonline.com
  B->>Q: GET /start
  Q->>Q: state, nonce, PKCE verifier → Fernet-encrypted cookie qaforge_oidc (10 min, path=/api/auth/entra)
  Q-->>B: 302 to /{tenant}/oauth2/v2.0/authorize?code_challenge=S256…
  B->>M: sign in (MFA = Entra Conditional Access)
  M-->>B: 302 /callback?code&state
  B->>Q: GET /callback (cookie comes along: SameSite=Lax top-level GET)
  Q->>Q: decrypt cookie (ttl 600 s), compare state
  Q->>M: POST /token (code + verifier + client secret)
  M-->>Q: id_token
  Q->>M: GET /discovery/v2.0/keys (cached 24 h, refetch on unknown kid)
  Q->>Q: validate RS256, aud, iss, exp, nonce, tid, oid
  Q->>Q: entra_sign_in(claims): role from app roles, link by tid+oid
  Q-->>B: 302 / + qaforge_session cookie (stage=active, amr=entra)
```

Design decisions, each visible in code:

* **No server-side state for the flow.** `begin()` puts `state`, `nonce` and the PKCE `verifier` in a Fernet-encrypted,
  httpOnly cookie scoped to `/api/auth/entra` (`entra.py:74-87`, `auth_routes.py:102-112`). `_read_flow` decrypts with
  `ttl=FLOW_SECONDS` so a cookie older than 10 minutes, tampered, or from another server is refused.
* **Full id_token validation** (`validate_id_token`, `entra.py:145-163`): signature against Microsoft's published keys
  (`PyJWKSet`, cached 24 h and re-fetched when a new `kid` appears because Microsoft rolls keys), `aud` = client id,
  `iss` = the tenant's v2.0 issuer, required `exp/iat/aud/iss/sub`, 60 s leeway, constant-time `nonce` comparison, and
  `tid` must equal the configured tenant and `oid` must be present.
* **Identity link by immutable ids, never by email.** `subject()` is `entra:<tid>:<oid>` (`entra.py:185-186`) stored in
  `ExternalIdentity.subject` (unique). A look-alike email cannot take over a local account:

```python
# backend/app/auth/service.py:444-468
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
```

* **Roles come from Entra app roles on every sign-in** (`role_from`: highest of `admin`/`lead`/`tester` in the `roles`
  claim, `entra.py:176-182`). No role → 403 `no_role`. A role change is audited as `user_updated`. A `policy.yaml`
  assignment still wins through `effective_role`.
* **MFA is Entra's job** (Conditional Access). The session is created directly in stage `active` with `amr="entra"`. Local
  accounts and their TOTP remain as the break-glass way in.
* Disabling the user in QAForge still blocks them (`disabled` check), and admins cannot reset an Entra user's password
  (`admin_reset_password` → 409 `entra_user`).
* **No personal data in URLs or logs.** Errors redirect to `/login?sso_error=<code>` with a short code (`expired`, `state`,
  `token`, `invalid`, `unreachable`, `no_role`, `disabled`, `cancelled`, `microsoft`, `not_configured`); the token-endpoint
  log line carries only the HTTP status and OAuth error code, never the body (`entra.py:109-112`).
* TLS uses the OS trust store when `truststore` is installed (`_verify`, `entra.py:64-70`), never "verify off".
* `GET /api/auth/status` reports `entra: true` so the login page shows the "Sign in with Microsoft" button.

Tests: `backend/tests/test_entra.py` (uncommitted) generates an RSA key, signs id_tokens, monkeypatches the token and keys
endpoints, and covers the flow cookie, state/nonce/tenant checks, role mapping, linking and refusal cases.

## 3.6 Endpoints

| Method + path | Stage needed | Purpose |
|---|---|---|
| `GET /api/auth/status` | none | auth on/off, needs set-up, setup token required, password length, proxy SSO, Entra on |
| `GET /api/auth/entra/start`, `/entra/callback` | none | Microsoft sign-in redirects |
| `POST /api/auth/setup` | none (only with zero users) | first admin |
| `POST /api/auth/login`, `/logout` | none / any | password sign-in, sign-out |
| `GET /api/auth/me` | any | current user, role, permissions, MFA state, session |
| `POST /api/auth/mfa/verify`, `GET /mfa/setup`, `POST /mfa/enable` | half-signed-in allowed | MFA steps |
| `POST /api/auth/mfa/disable`, `/mfa/recovery-codes`, `/password` | active | sensitive account changes |
| `GET/DELETE /api/auth/sessions[/{id}]` | active | own sessions |
| `GET/DELETE /api/auth/admin/sessions[/{id}]`, `GET /admin/events` | admin | all sessions, sign-in events |
| `GET/POST /api/auth/users`, `PATCH /users/{u}`, `POST /users/{u}/reset-password|reset-mfa|unlock|revoke-sessions` | admin | user management |
