# Roadmap for Claude Code

> Historical. The product is now web-only: see [ARCHITECTURE.md](ARCHITECTURE.md). Items here that mention the release gate, webhooks or IDE access are out of date.

Work in this order. Each item is a separate commit/PR. Keep human approvals on, only add new DB tables, keep tests green
(`python scripts/dev.py test`) and the frontend building (`cd frontend && npm run build`).

## State of the project (verified before hand-off)
- Backend tests: pass (offline, test-only fake model). Frontend: builds; pages render (Dashboard, Security, Safety, Evals, Governance, Reports, Operations).
- **Not verified:** anything against real models, real Jira/GitHub, the Azure VM deployment after these changes, dark mode on the new pages, mobile layout of the new pages.
- Removed: mock LLM mode, Test drive, AI app testing (page, API, tables' models, demo ShopBot, runner), Notifications tab.
- Kept on purpose: built-in Jira/CI simulators (demo data), onboarding, AI-feature standard checks in the Test Designer.

## 1. UI redesign (see "Frontend aesthetics" in CLAUDE.md)
1. `cd frontend && npx shadcn@latest init` (Tailwind 4, Next 16), then add Button, Card, Dialog, Form, Tabs, Table, Badge, Tooltip, Sheet, Command, Sonner as needed.
2. Fonts via `next/font/google`: Bricolage Grotesque (body), Fraunces (display), JetBrains Mono (mono). Weight extremes, big size jumps.
3. One dominant colour + one sharp accent, all as CSS variables in `app/globals.css`; keep dark mode.
4. Replace `components/ui.tsx` primitives with shadcn, remove inline styles, one orchestrated page reveal with Motion.
5. Hierarchy: the Trust pages (Release gate, Safety, Security, Evals, Governance, Reports) are the product's headline. Dashboard leads with "what needs you" and the four trust tiles.
6. Check every page at 1360px and 390px, light and dark.

## 2. Deployment pipeline (GitHub Actions → Azure)
Stages: static checks (lint, gitleaks, pip-audit/npm audit) → tests → **eval gate** → build + Trivy scan + push to Azure Container Registry →
deploy to staging → smoke test → manual approval (GitHub Environment) → production. Rollback = redeploy the previous image tag.
- Log in to Azure with OIDC federated credentials (no stored keys). Secrets from Azure Key Vault via managed identity.
- Eval gate: `python evals/run_evals.py` needs real model keys; run it on PRs that touch `backend/app/agents/**`, `backend/app/llm/**`,
  `evals/**`, prompts or `policy.yaml`, plus nightly. Fail the build below `evals/thresholds.yaml`. Post the scorecard as a PR comment; compare with the main-branch baseline.
- Deterministic checks (guardrails, red-team *guard* layer, schema, governance readiness) run on every PR without model keys.
- The release gate (`scripts/qaforge_gate.py`) is QAForge's own CI step for application repos; use it on this repo too.
- Current deployment: one VM + Docker Compose (Caddy, api, web, SQLite volume). Keep it; change how updates arrive (pipeline pulls images).

## 3. Azure guardrails (second layer behind the existing regex guards)
_Done: `backend/app/safety/azure_guardrails.py`, see `docs/AZURE_GUARDRAILS.md`. Still to do: check current free-tier limits and the preview API versions before enabling._
`GUARDRAIL_PROVIDER=local|azure|both` (all Azure calls, moderation included, go through `azure_guardrails.py`):
| Azure service | Use |
|---|---|
| Content Safety – Prompt Shields | injection in user input and in Jira/Confluence text (document attacks) |
| Content Safety – text moderation | hate / sexual / violence / self-harm on model output |
| Content Safety – groundedness detection | generated test cases not supported by the story |
| Content Safety – protected material | generated automation code |
| Azure AI Language – PII detection | adds to regex redaction (keep regex for Aadhaar, PAN, IFSC) |
| Foundry content filters | built into the deployment; already treated as non-retriable in the gateway |
Fail closed for blocks, fall back to local guards if Azure is unreachable, log every decision to `guardrail_events` and the audit log.
Check current free-tier limits before enabling; use demo data only.

## 4. Evals
_Done: golden cases for groundedness, invented requirements, all five triage labels and Ask-QA refusals (`evals/golden/`, thresholds explained in `evals/thresholds.yaml`); per-metric trends on the Evals page; nightly Foundry job (`evals/azure_safety.py`). Not done: Langfuse experiments. Thresholds are uncalibrated until the first real-model runs._
- More golden cases: groundedness to the story, no invented requirements, triage labels, Ask-QA refusals.
- Add Azure AI Foundry safety evaluations and the AI Red Teaming Agent as a nightly job.
- Optionally log runs to Langfuse experiments. Show trend per metric on the Evals page (data is in `eval_results`).

## 5. Safety, security, governance, reporting – next increments
_Done: both Safety items (red-team attacks in `evals/golden/redteam.json`; Safety page, "Kill switch & budgets" tab), session list/revoke and login/lockout events (Security page, "Sign-ins & sessions" tab). Also done: eval evidence stored with every change approval; release sign-off record (Governance page); release evidence pack as HTML and PDF (Governance and Reports pages; needs `reportlab`, in `backend/requirements.txt`). Not done: secret scanning of ingested code, SSO, readiness profile per environment, scheduled weekly summary._
- Safety: red-team categories for tool abuse and indirect injection through RAG; per-agent budgets and a visible kill switch on the Safety page.
- Security: session list/revoke on Account, login/lockout events on Security, secret scanning of ingested code, SSO via an identity-aware proxy (`GOV_TRUST_PROXY_USER`).
- Governance: change approvals with eval evidence attached, readiness profile per environment, release sign-off record.
- Reporting: PDF/HTML "release evidence pack" (readiness, evals, red-team, approvals, audit export) per release; scheduled weekly summary.

## 6. Workspaces, sync, code security, coverage
_Done: see [ADMIN_SETUP.md](ADMIN_SETUP.md). Not done / not verified: gitleaks and the Docker build with it; the sample
workflow's coverage step on a real GitHub run; real Jira/GitHub with several workspaces; deleted issues or pages are
not removed from the index; thresholds for the security evals are uncalibrated._

## 7. Known gaps
- Real Jira/GitHub flows are only tested against fake servers.
- TestRail was removed: test cases and results live in QAForge. There is no import of existing TestRail cases.
- Release gate semantic impact review by an LLM is not implemented (deterministic only).
