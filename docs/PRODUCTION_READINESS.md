# Production readiness: Safety, Evals, Governance, Reporting

This page maps the four mandatory areas to what QAForge does, where it lives, and how to prove it.

## 1. Safety
| Control | Where | Proof |
|---|---|---|
| Prompt-injection scan on all untrusted text (tickets, logs, questions) | `app/safety`, `guardrails` | red-team suite |
| Output policy: system-prompt leak block, PII and secret redaction | `safety/output_policy.py` | `tests/test_redteam.py` |
| Optional Azure AI Content Safety on model output | `safety/content_safety.py` (`CONTENT_SAFETY_*`) | readiness check `content_safety` |
| Provider content-filter errors never fall back to another model | `llm/gateway.py` | `tests/test_safety.py` |
| Writes need a human approval (Jira create/transition, TestRail, code patches) | MCP gateway + policy | readiness check `approvals_enforced` |
| Red-team suite: 19 guard attacks (always) plus model-layer attacks (live models only) | `python -m app.safety.redteam` (run from `backend/`), Admin > Safety | eval keys `safety.*` |

## 2. Evals
`python scripts/dev.py evals` (or `check`) runs golden sets and gates on `evals/thresholds.yaml`.
With live models it also scores DeepEval metrics (faithfulness, answer relevancy, hallucination, toxicity, bias, GEval quality).
Missing required live metrics count as FAIL. Install once: `pip install -r backend/requirements-eval.txt`.
A run records `meta.llm_live`, so governance can tell a mock run from a real one.

## 3. Governance
Policy lives in `backend/app/governance/policy.yaml` (policy-as-code).
* **Registry and change control**: prompts, agent specs, model config, tool registry, policy, eval gate and golden sets are hashed. Any edit becomes a pending change with a diff (Admin > Governance). In production a change can only be approved after a passing eval run.
* **Roles**: tester, lead, admin. Heal/automation gates need lead or admin, and the person who started the run cannot approve them (four eyes). Admin actions need admin. Switch on with `GOV_ENFORCE_ROLES=true`; until then violations are only logged as `authorization_would_deny`.
* **Identity caveat**: QAForge has no login. Role checks are only as strong as the user name it receives. For production, put it behind SSO and set `GOV_TRUST_PROXY_USER=true`.
* **Autonomy cap**: policy sets the maximum level per agent; the admin API refuses higher.
* **Audit hash chain**: audit events are chained and sealed hourly (or on demand). Edited or deleted history is detected (Admin > Governance > Audit log integrity).
* **Retention**: `retention_days` in policy; dry run first. The audit log is kept by default.
* **Release readiness**: one verdict from all checks. With `GOV_ENVIRONMENT=production`, live models, enforced roles, no external providers, content safety and fresh live evals become blockers.

## 4. Reporting
Admin > Reports, or directly:
* `/api/reports/readiness.html` (and `/readiness` JSON): release readiness plus scorecard
* `/api/reports/system-card.html`: AI system card (agents, autonomy, oversight, data handling, limitations)
* `/api/reports/run/<run_id>.html`: per-run decisions, audit trail and model calls
* `/api/reports/audit.csv`: audit export

## AI applications under test
See `docs/AI_TESTING_AND_ONBOARDING.md`. Readiness warns when an application has no confirmed profile or a registered AI app has no passing AI test run.

## Go-live checklist
1. Fill `.env` (Azure, optional Content Safety), set `GOV_ENVIRONMENT=production`, `GOV_ENFORCE_ROLES=true`, `GOV_TRUST_PROXY_USER=true` behind SSO.
2. Edit `policy.yaml` roles.assignments to name your leads and admins.
3. `python scripts/dev.py check` with live models; fix failing metrics or tune thresholds with evidence.
4. Admin > Governance: approve the baseline changes, seal the audit log.
5. Open the readiness report; it must say READY.
