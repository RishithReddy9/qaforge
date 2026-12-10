# Sign-in, MFA and roles

Roles and who may approve what come from governance (`backend/app/governance/policy.yaml`). The sign-in system only proves who a person is; the policy decides what they may do.

## First run
1. `pip install -r backend/requirements.txt` (adds `cryptography` and `segno`).
2. Start the backend and frontend as usual and open the app. You land on **/setup**.
3. Create the first admin, scan the QR code with an authenticator app, save the 10 recovery codes.
   - If the API is reachable from other machines, set `QAFORGE_BOOTSTRAP_TOKEN` in `.env`; the setup page then asks for it.
   - Or set `QAFORGE_ADMIN_USER` and `QAFORGE_ADMIN_PASSWORD` and the admin is created at startup (change the password at first sign-in).
4. Admin → **Users** to add people. Each gets a temporary password shown once and must choose a new one.

Demo without sign-in: `QAFORGE_AUTH=off`.

## Roles
`tester < lead < admin`. A person's role comes from, in order: `roles.assignments` in policy.yaml, the role an admin sets on the Users page (unless `auth.role_source: policy_only`), then `default_role`. Gates (clarify, review, automation, publish_pr, heal, bug...) are limited by `gate_permissions`; four-eyes gates need a second person. While sign-in is on, names sent by the browser are ignored, so nobody can approve as someone else.

Beyond the gates:

| Needs lead or admin | Needs admin |
|---|---|
| Onboarding: scan, edit, verify, revise, confirm | Test, browse and save connections; create workspaces and assign members |
| Sync status and "Sync now" | Export the audit log as CSV |
| Approve or reject a governed change (written reason) | See the setup health checklist |
| Evaluate a local repository in the release gate | Evaluate a folder other than the workspace's own |
| Override a blocked release, sign off a release, download the evidence pack | Read the audit log (page and CSV) and the model call log |
| Mark a defect fixed (re-runs CI) | Users, sessions, agent kill switch |

## Workspace membership
On top of the role, testers and leads need to be a **member** of a workspace to see anything in it (admins see all). It is
checked on the server for every request. A new user sees nothing until an admin adds them (Setup, step 3).

## MFA
Required for the roles listed in `auth.mfa_required_roles` (default: all). TOTP (RFC 6238) with replay protection; recovery codes work once each. Secrets are encrypted with `QAFORGE_SECRET_KEY` (or `data/secret.key`; back it up).

## Protections
Server-side sessions in an httpOnly cookie, rotated after MFA; CSRF header on every write; scrypt password hashing; common-password check; lockout after 5 failures in 15 minutes; per-IP throttle; every sign-in, failure, role change and reset is audited.

## Locked out?
`cd backend && python -m app.auth.cli list` / `reset-password USER` / `reset-mfa USER` / `unlock USER` (run on the server).

## Machine callers
`QAFORGE_GATE_TOKEN` (release gate in CI), `QAFORGE_API_TOKEN` (services, IDE plugin as Bearer token), `QAFORGE_WEBHOOK_TOKEN` (webhooks; without a token set, only loopback is allowed).

A token never acts as a person: the `X-QAForge-User` name is recorded as `service:<name>` or `ci:<name>`, gets the default role, and still counts as that person for four-eyes. The service token cannot decide approvals.

## Same-site note
The browser and API must share a site: use `localhost` for both, not `localhost` and `127.0.0.1`. Behind HTTPS set `QAFORGE_COOKIE_SECURE=true`.

## Guided tour and UI
New users get a skippable tour on first sign-in; replay it from the user menu. Press **Ctrl+K** to search anywhere. Review queue: **J/K** move, **A/R** open to approve/reject. Dark mode: user menu or Account.

## Sessions and sign-in events (admin)
**Security → Sign-ins & sessions** lists every active session with a Revoke button, locked accounts with Unlock, and the last
7 days of logins, failures and lockouts. Everyone can still see and end their own sessions on **Account**.
API (admin only): `GET /api/auth/admin/sessions`, `DELETE /api/auth/admin/sessions/{id}`, `GET /api/auth/admin/events`.
