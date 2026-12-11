# Production readiness: Safety, Evals, Governance, Reporting

This page maps the four mandatory areas to what QAForge does, where it lives, and how to prove it.

## 1. Safety
| Control | Where | Proof |
|---|---|---|
| Prompt-injection scan on all untrusted text (tickets, logs, questions): known English and Hindi phrasings, **incomplete** (see below) | `app/safety`, `guardrails` | red-team suite |
| Output policy on answers, bug drafts and Jira comments: system-prompt leak block, PII and secret redaction | `safety/output_policy.py` | `tests/test_redteam.py` |
| Generated test code: only listed imports, no file reads, no calls to other hosts. Run before review only in an isolated container, if one is set up | `guardrails/output_guards.py` | `tests/test_generated_code.py` |
| A workspace can be kept on internal model providers (Setup) | `llm/gateway.py` | `tests/test_model_controls.py` |
| Secrets are removed from tool inputs, results and errors before they are stored | `core/redaction.py` | `tests/test_nothing_secret_is_stored.py` |
| Optional Azure AI Content Safety on model output | `safety/content_safety.py` (`CONTENT_SAFETY_*`) | readiness check `content_safety` |
| Provider content-filter errors never fall back to another model | `llm/gateway.py` | `tests/test_safety.py` |
| Every write to Jira or GitHub needs a person, comments and quarantine included; the approval covers that exact content, once. Rerunning a CI job is the exception | MCP gateway + policy | `tests/test_approvals_are_exact.py`, readiness check `approvals_enforced` |
| Red-team suite: 19 guard attacks (always) plus model-layer attacks (live models only) | `python -m app.safety.redteam` (run from `backend/`), Safety page | eval keys `safety.*` |

### What these controls do not do
* **Prompt-injection detection is pattern matching.** A new wording gets through, in any language. The attacks marked
  `independent` in `evals/golden/redteam.json` were written without looking at the rules, and the rules do not catch them.
  What limits the damage is that ticket text is fenced as data and that a person approves every outside write. Azure Prompt
  Shields (`docs/AZURE_GUARDRAILS.md`) catches more, but not everything.
* **Names and postal addresses are not redacted** unless Azure AI Language (or Presidio) is configured.
* **Audio sent for transcription is not redacted.**
* The generated-code check reads the code; it is not a sandbox. A lead still reviews the code before it reaches a branch.

## 2. Evals
`python scripts/dev.py evals` (or `check`) runs golden sets and gates on `evals/thresholds.yaml`.
With live models it also scores DeepEval metrics (faithfulness, answer relevancy, hallucination, toxicity, bias, GEval quality).
Missing required live metrics count as FAIL. Install once: `pip install -r backend/requirements-eval.txt`.
A run records `meta.llm_live`, so governance can tell a run on real models from one that never reached them.

## 3. Governance
Policy lives in `backend/app/governance/policy.yaml` (policy-as-code).
* **Registry and change control**: prompts, agent specs, model config, tool registry, policy, eval gate and golden sets are hashed. Any edit becomes a pending change with a diff (Governance page). In production a change can only be approved after a passing eval run.
* **Roles**: tester, lead, admin. Heal, automation, publish_pr and quarantine gates need lead or admin, and the person who started the run cannot approve them (four eyes). Admin actions need admin. Enforced whenever sign-in is on (the default). With `QAFORGE_AUTH=off`, set `GOV_ENFORCE_ROLES=true`; until then violations are only logged as `authorization_would_deny`.
* **Identity**: built-in sign-in with MFA ([ADMIN_SETUP.md](ADMIN_SETUP.md)). For company SSO, put an identity-aware proxy in front and set `GOV_TRUST_PROXY_USER=true`; the proxy must be the only way to reach the API and must overwrite any identity header the browser sends.
* **Audit hash chain**: audit events are chained and sealed hourly (or on demand). Each seal is also written to an anchor file outside the database (`data/audit_anchor.jsonl`, or `AUDIT_ANCHOR_FILE`) and to the application log, so edited history, deleted history and deleted-then-recreated seals are detected (Governance page, audit log integrity).
  **The limit:** someone who can rewrite both the database and the anchor file, or who deletes the anchor file, is not caught. For a real deployment put `AUDIT_ANCHOR_FILE` on storage the application's operators cannot edit, or compare it with the seal lines in your log system.
* **Retention**: `retention_days` in policy, applied once a day (`retention_autorun`). The audit log is never purged automatically.
* **System checks**: one verdict from all checks on the AI system. With `GOV_ENVIRONMENT=production`, live models, enforced roles, no external providers, content safety and fresh live evals become blockers.

## 4. Reporting
Reports page, or directly:
* `/api/reports/readiness.html` (and `/readiness` JSON): release readiness plus scorecard
* `/api/reports/system-card.html`: AI system card (agents, oversight, data handling, limitations)
* `/api/reports/run/<run_id>.html`: per-run decisions, audit trail and model calls
* `/api/reports/audit.csv`: audit export

## Application onboarding
See `docs/ADMIN_SETUP.md`. Readiness warns when an application has no confirmed profile.

## Go-live checklist
1. Fill `.env` (Azure, optional Content Safety), set `GOV_ENVIRONMENT=production` and `GOV_ENFORCE_ROLES=true`, and keep `QAFORGE_AUTH=on` (set `GOV_TRUST_PROXY_USER=true` only behind SSO).
2. Edit `policy.yaml` roles.assignments to name your leads and admins.
3. `python scripts/dev.py check` with live models; fix failing metrics or tune thresholds with evidence.
4. Governance page: approve the baseline changes, seal the audit log.
5. Open the readiness report; it must say READY.
