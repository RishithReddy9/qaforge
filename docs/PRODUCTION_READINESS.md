# Production readiness: Safety, Evals, Governance, Reporting

This page maps the four mandatory areas to what QAForge does, where it lives, and how to prove it.

## 1. Safety
| Control | Where | Proof |
|---|---|---|
| Prompt-injection scan on all untrusted text (tickets, logs, questions) | `app/safety`, `guardrails` | red-team suite |
| Output policy: system-prompt leak block, PII and secret redaction | `safety/output_policy.py` | `tests/test_redteam.py` |
| Optional Azure AI Content Safety on model output | `safety/azure_guardrails.py → moderate()` (`CONTENT_SAFETY_*`, `GUARDRAIL_PROVIDER=azure\|both`) | readiness check `content_safety` |
| Provider content-filter errors never fall back to another model | `llm/gateway.py` | `tests/test_safety.py` |
| Writes need a human approval (Jira issues and comments, code patches) | MCP gateway + policy | readiness check `approvals_enforced` |
| Red-team suite: 19 guard attacks (always) plus model-layer attacks (live models only) | `python -m app.safety.redteam` (run from `backend/`), Safety page | eval keys `safety.*` |

## 2. Evals
`python scripts/dev.py evals` (or `check`) runs golden sets and gates on `evals/thresholds.yaml`.
With live models it also scores DeepEval metrics (faithfulness, answer relevancy, hallucination, toxicity, bias, GEval quality).
Missing required live metrics count as FAIL. Install once: `pip install -r backend/requirements-eval.txt`.
A run records `meta.llm_live`, so governance can tell a run on real models from one that never reached them.

## 3. Governance
Policy lives in `backend/app/governance/policy.yaml` (policy-as-code).
* **Registry and change control**: prompts, agent specs, model config, tool registry, policy, eval gate and golden sets are hashed. Any edit becomes a pending change with a diff (Governance page). In production a change can only be approved after a passing eval run.
* **Roles**: tester, lead, admin. Heal, automation and publish_pr gates need lead or admin, and the person who started the run cannot approve them (four eyes). Admin actions need admin. Enforced whenever sign-in is on (the default). With `QAFORGE_AUTH=off`, set `GOV_ENFORCE_ROLES=true`; until then violations are only logged as `authorization_would_deny`.
* **Identity**: built-in sign-in with MFA ([ADMIN_SETUP.md](ADMIN_SETUP.md)). For company SSO, put an identity-aware proxy in front and set `GOV_TRUST_PROXY_USER=true`; the proxy must be the only way to reach the API and must overwrite any identity header the browser sends.
* **Audit hash chain**: audit events are chained and sealed hourly (or on demand). Edited or deleted history is detected (Governance page, audit log integrity).
* **Retention**: `retention_days` in policy; dry run first. The audit log is kept by default.
* **Governance checks**: one verdict from all checks. With `GOV_ENVIRONMENT=production`, live models, enforced roles, no external providers, content safety and fresh live evals become blockers.

## 4. Reporting
Reports page, or directly:
* `/api/reports/readiness.html` (and `/readiness` JSON): AI system checklist (sign-off checks) plus scorecard
* `/api/reports/system-card.html`: AI system card (agents, oversight, data handling, limitations)
* `/api/reports/run/<run_id>.html`: per-run decisions, audit trail and model calls
* `/api/governance/audit/export.csv`: audit export (the one CSV of the audit log; Governance → Audit trail)

## Application onboarding
See `docs/ADMIN_SETUP.md`. Readiness warns when an application has no confirmed profile.

## Go-live checklist
1. Fill `.env` (Azure, optional Content Safety), set `GOV_ENVIRONMENT=production` and `GOV_ENFORCE_ROLES=true`, and keep `QAFORGE_AUTH=on` (set `GOV_TRUST_PROXY_USER=true` only behind SSO).
2. Edit `policy.yaml` roles.assignments to name your leads and admins.
3. `python scripts/dev.py check` with live models; fix failing metrics or tune thresholds with evidence.
4. Governance page: approve the baseline changes, seal the audit log.
5. Open the readiness report; it must say READY.
