# 16. Governance: policy, change control, audit chain, retention, sign-off

Package: `backend/app/governance/` — `policy.yaml`, `policy.py`, `roles.py`, `registry.py`, `audit_seal.py`, `retention.py`,
`release.py`, `readiness.py`, `dashboard.py`. Routes: `backend/app/api/governance_routes.py`. Frontend: Admin → AI oversight →
Governance & security (`frontend/app/governance/page.tsx`, `frontend/app/components/governance/*`,
`frontend/app/components/admin/ReleaseSignoff.tsx`, `SignIns.tsx`).

Roles, gate permissions and four-eyes are covered in [03-auth.md](03-auth.md#34-roles-and-permissions-governancerolespy);
approval sealing in [08](08-mcp-gateway-and-servers.md#approval-sealing-approvalspy). This section covers the rest.

## 16.1 Policy as code (`policy.yaml`, `policy.py`)

One YAML file holds the rules: production requirements, which tools must require approval, roles and gate permissions, PII
allow-names, sign-in rules, retention, and the test-evidence thresholds. `policy()` loads it with an `lru_cache` keyed on the
file's **mtime**, so edits apply without a restart; `GOVERNANCE_POLICY_FILE` moves it. `is_production()` is
`GOV_ENVIRONMENT == "production"`.

```yaml
# backend/app/governance/policy.yaml:6-12
# Checked as BLOCKERS when GOV_ENVIRONMENT=production, shown as warnings otherwise.
production_requirements:
  roles_enforced: true                        # GOV_ENFORCE_ROLES=true
  external_providers_allowed: false           # ALLOW_EXTERNAL_FALLBACK must be false
  content_safety_configured: true             # CONTENT_SAFETY_ENDPOINT / CONTENT_SAFETY_KEY set
  eval_max_age_days: 7                        # the last passing eval run must be this recent
  require_eval_before_change_approval: true   # a prompt/model change can only be approved after a passing eval run
```

## 16.2 Registry and change control (`registry.py`)

"Registry and change control for everything that shapes the AI's behaviour."

```python
# backend/app/governance/registry.py:29-50
def artifacts() -> list[dict]:
    ...
    for p in sorted((APP / "agents" / "prompts").glob("*.md")):
        add("prompt", p)
    for p in sorted((APP / "agents" / "specs").glob("*.yaml")):
        add("agent_spec", p)
    add("model_config", APP / "llm" / "models.yaml")
    add("tool_registry", APP / "mcp_client" / "servers.yaml")
    add("policy", policy_path(), "policy.yaml")
    add("eval_gate", ROOT_DIR / "evals" / "thresholds.yaml")
    add("eval_gate", ROOT_DIR / "evals" / "score_contracts.py")
    add("guardrails", APP / "safety" / "nemo.py")
    for p in sorted((ROOT_DIR / "evals" / "golden").glob("*.json")):
        add("golden_set", p)
    ctx = Path(settings.project_context_file) if settings.project_context_file else ROOT_DIR / "project_context.yaml"
    add("project_context", ctx, "project_context.yaml")
    return out
```

```mermaid
stateDiagram-v2
  [*] --> baseline: first seen (approved as-is)
  baseline --> pending: content hash changed (hourly sync or "Check now")
  pending --> approved: lead/admin approves — in production only after a passing eval run since the change
  pending --> rejected
  pending --> reverted: file edited back to the approved text
  approved --> pending: next edit
```

* `sync_registry()` (lines 98-125) runs hourly in housekeeping and on `POST /api/governance/registry/sync`. A first sighting is
  a **baseline**; a different hash creates a `ChangeRecord(status="pending")` with old and new content (so the page shows a
  diff), bumps the item's version and audits `governance_changes_detected`. Editing back to the approved text marks pending
  changes `reverted`.
* `decide_change()` (lines 168-195), `governance_approvers` only: **in production a change can only be approved after an eval
  run that started after the change and passed** (`require_eval_before_change_approval`). The evidence the person had — the
  eval run's results — is frozen in `ChangeEvidence` (written once). Approving a change also approves earlier pending changes of
  the same artifact ("covered by …").
* Pending changes are a **blocker in the sign-off checks** ("No unapproved changes to prompts, models, tools, policy or eval
  gate"). This is what makes "change a prompt in production without evidence" impossible to do silently.

## 16.3 Tamper-evident audit log (`audit_seal.py`)

Every important action calls `audit(actor, action, target, details)` (`core/observability.py:338-347`) → `AuditEvent`. The log
is a hash chain:

```python
# backend/app/governance/audit_seal.py:30-39
def _chain(limit: int | None = None) -> tuple[int, str]:
    h, n = "0" * 64, 0
    with session_scope() as s:
        q = select(AuditEvent).order_by(literal_column("audit_events.rowid"))
        if limit is not None:
            q = q.limit(limit)
        for e in s.scalars(q):
            h = hashlib.sha256((h + _canon(e)).encode("utf-8")).hexdigest()
            n += 1
    return n, h
```

* `seal()` (hourly and on demand) stores `(count, head_hash)` in `gov_audit_seals` **and appends it to an anchor file outside
  the database** (`AUDIT_ANCHOR_FILE`, default `data/audit_anchor.log`).
* `verify()` recomputes the chain up to each seal's count: an edited or deleted event changes the hash; fewer events than sealed
  means deletion; a seal in the anchor file but not in the database means seals were deleted or recreated.
* Stated limit (module docstring): someone who can rewrite both the database and the anchor file can still forge history — put
  the file on separate or append-only storage.
* The audit log is **never purged by default** (`retention_days.audit_events: null`); purging it would invalidate older seals.

Audit endpoints: `GET /api/governance/audit/events`, `GET /api/governance/audit/export.csv` (CSV cells are escaped against
formula injection, `dashboard._cell`), `GET /api/governance/audit/verify`, `POST /api/governance/audit/seal`.

## 16.4 Retention (`retention.py`)

`purge(dry_run)` deletes rows older than `retention_days` for `llm_calls` (90), `llm_cache` (30), `spans` (30),
`guardrail_events` (180), `ask_evaluations` (90); `audit_events` only if a number is set. `retention_autorun: true` runs it daily
from housekeeping; `POST /api/governance/retention/run` (admin) runs it or previews it. Each real purge is audited with counts.

## 16.5 Sign-off checks (`readiness.py`) and release sign-off (`release.py`)

`compliance_checks()` produces a list of checks, each a **blocker** or a **warning**; production-only checks are blockers only
when `GOV_ENVIRONMENT=production` "so the demo stays usable but the gap is visible":

| Check | Meaning |
|---|---|
| `approvals_enforced` | every tool in `policy.yaml: must_require_approval` is in `servers.yaml: approval_required` |
| `models_configured` | a real model provider is configured |
| `roles_enforced` | roles enforced (sign-in on or `GOV_ENFORCE_ROLES`) |
| `sign_in_with_mfa` | sign-in on and approver roles must use MFA |
| `auth_cookie_secure` | session cookie marked Secure |
| `no_external_providers` | `ALLOW_EXTERNAL_FALLBACK=false` |
| `content_safety` | Azure Content Safety configured |
| `azure_guardrails` | if Azure guardrails are enabled, they are fully configured |
| `presidio`, `nemo_guardrails` | managed-safety packages and policy model installed/configured |
| `registry_clean` | no pending governed changes |
| `audit_chain` | audit chain verifies |
| `evals_passing`, `evals_fresh` | latest eval run passed and is within `eval_max_age_days` |
| `redteam_guard` | red-team guard layer blocked 100% |
| `app_onboarded` | application profile confirmed (warning only) |

`release_readiness()` returns `ready` (no blockers), blockers, warnings and all checks. (The function keeps its historical
name; on screen these are the **sign-off checks** — CLAUDE.md reserves "release readiness" wording.)

**Release sign-off** (`release.sign_off`, `POST /api/governance/signoffs`, `release_approvers`): a named person approves or
rejects a release; the full evidence pack (`reporting/evidence_pack.collect`) is **frozen** in the record. Approval is refused
while not ready (and the refusal is audited); rejection needs a reason. Records are append-only; each record's SHA-256 goes into
the hash-chained audit log, so an edited record shows as altered.

## 16.6 The Governance & security page (`dashboard.py`)

`dashboard(project, days)` returns everything in one call: readiness verdict with "what is stopping it and how to fix it",
the controls in force (`controls()`: gates and who may decide them, four-eyes gates, approval-required tools, agents with their
tools, budgets and kill switches, guardrail provider), pending changes, seals, sign-in events and the audit trail
(`audit_rows`, searchable). The frontend splits it into Overview, Controls, Changes and Audit trail tabs
(`frontend/app/components/governance/*`).

## 16.7 Endpoints

| Endpoint | Who | Purpose |
|---|---|---|
| `GET /api/governance/dashboard` | any member | the page |
| `GET /api/governance/registry`, `POST …/registry/sync` | any / approvers | artifacts and versions; check now |
| `GET /api/governance/changes[/{id}]`, `POST …/changes/{id}/decision` | any / `governance_approvers` | change list, diff, decide |
| `GET/POST /api/governance/signoffs` | any / `release_approvers` | release sign-offs |
| `GET …/audit/events`, `…/audit/export.csv`, `…/audit/verify`, `POST …/audit/seal` | admins for seal | audit |
| `POST /api/governance/retention/run` | `admin_actions` | purge / dry run |
| `GET /api/safety/agents`, `POST /api/safety/agents/all` | admin | agent kill switches and budgets (also `PATCH /api/admin/agents/{name}`) |
| `POST /api/safety/redteam`, `GET /api/safety/latest` | admin | run the red-team suite, latest result |
