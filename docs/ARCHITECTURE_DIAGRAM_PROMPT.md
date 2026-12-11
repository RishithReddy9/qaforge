> **Out of date:** this prompt still describes features that have since been removed (Jenkins, Slack, the IDE server,
> webhooks, demo mode and more). Check it against `ARCHITECTURE.md` before using it.

# Prompt: generate the QAForge architecture diagram

Copy everything below the line into your diagram tool (Claude, ChatGPT, Eraser.io, Napkin, Lucid AI, draw.io AI,
Mermaid Live, etc.). All facts and file paths were taken from the repository as of 2026-12-10; paths are relative to
the repo root `qaforge/`.

---

## ROLE AND GOAL

You are a senior solution architect and technical illustrator. Produce an **extremely detailed, accurate and
self-explanatory architecture diagram set** for **QAForge**, an agentic QA platform. A reader who has never seen the code
must understand from the diagrams alone: what the system does, every component, how data and control flow, where every
human approval happens, and **which source file implements each box**.

Use ONLY the facts given below. Do not invent components, services, databases, clouds or arrows that are not listed.
If something is ambiguous, label it "(see code)" rather than guessing.

## OUTPUT FORMAT

1. Produce **7 diagrams** (listed in "Diagrams to draw"), each as a separate **Mermaid** code block
   (`flowchart`, `sequenceDiagram` or `erDiagram` as indicated). Mermaid must render without errors: quote any label
   containing `/ ( ) : . { } [ ]`, use `<br/>` for line breaks inside labels, no HTML other than `<br/>`.
2. Every component box shows **two lines**: the component name, then its code reference in a smaller monospace style,
   e.g. `"LLM Gateway<br/><code>backend/app/llm/gateway.py</code>"`. Where a function is the key entry point, append it:
   `gateway.py → LLMGateway.complete()`.
3. Every arrow has a **short verb label** ("calls tool", "writes audit", "pauses for approval").
4. Use this **colour legend** consistently (add a legend box to each diagram):
   - Blue = user-facing / experience (web, IDE, CI callers)
   - Teal = API & orchestration (FastAPI, LangGraph workflows, agents)
   - Purple = AI platform (LLM gateway, RAG, memory, evals)
   - Red / orange = safety, security, guardrails, **human approval gates** (draw gates as hexagons `{{ }}`)
   - Green = MCP tool layer and external systems
   - Grey = data stores (cylinders `[( )]`)
   - Dashed arrows = asynchronous / background / observability flows; solid = synchronous request flow
5. After each diagram, add a **3–6 bullet "How to read this"** explanation in plain English and a **"Code map"** table
   (Component | File | Key function/class).
6. End with a single **one-page overview** (Diagram 1) suitable for a slide, and a glossary of terms
   (tier, gate, L2/L3 autonomy, four-eyes, MCP, RRF, untrusted wrap).

## SYSTEM SUMMARY (context for you)

QAForge turns Jira stories into reviewed test cases and automation, triages CI failures and gates releases:
**Jira story → clarifying questions → test conditions → test cases + test data (critic loop) → human review →
publish to TestRail + Jira → automation code + pull request → CI failure triage → release gate.**
Core principle: **a person approves every step that writes to an outside system.** Priorities: Safety, Security,
Evals, Governance, Reporting. Personal hackathon project with sample data, deployed on one Azure VM.

Stack: Python 3.12 / FastAPI / SQLAlchemy on SQLite / LangGraph with SQLite checkpointer / MCP Python SDK /
OpenAI-compatible clients for TCS GenAI Lab, Azure AI Foundry, Groq, Gemini / numpy + SQLite FTS5 for RAG /
Next.js 16 + React 19 + Tailwind 4 + shadcn/ui frontend / Docker Compose + Caddy on Azure.

## COMPONENT INVENTORY (with code references)

### Layer 1 — Experience (callers)
| Component | Code | Notes |
|---|---|---|
| Web app (Next.js 16, React 19) | `frontend/app/` (pages), `frontend/app/components/AppShell.tsx`, `Sidebar.tsx`, `CommandPalette.tsx`, `GatePanel.tsx`, `RunStepper.tsx`, `Tour.tsx` | shadcn/ui primitives in `frontend/components/ui/` |
| API client | `frontend/app/lib/api.ts` | `fetch(..., credentials:"include")` + header `X-QAForge-CSRF: 1` |
| Auth context / theme / toasts | `frontend/app/lib/auth.tsx`, `theme.tsx`, `toast.tsx` | |
| Sidebar navigation | `frontend/app/lib/nav.ts` | 3 groups — **Work**: Dashboard `/`, Stories `/stories`, Review queue `/review`, Triage board `/triage`, Ask-QA `/ask` · **Trust**: Release gate `/release-gate`, Safety `/safety`, Security `/security`, Evals `/evals`, Governance `/governance`, Reports `/reports` · **Operate**: App onboarding `/onboarding`, Connections `/connections`, Operations `/admin`, Users `/users` (admin only) |
| Other pages | `frontend/app/stories/[key]/page.tsx` (story detail + `Assumptions.tsx`), `frontend/app/runs/[id]/page.tsx` (run trace), `login/`, `setup/`, `account/` | |
| IDE assistants (Claude Code, Copilot, Cursor) via **QAForge MCP server** | `backend/app/qaforge_mcp/server.py`, registered in `.mcp.json` | Tools: `generate_tests`, `triage_failure`, `ask_qa`, `release_readiness`; calls the API over HTTP with `QAFORGE_API_TOKEN` bearer |
| CI / Jira webhooks | `backend/app/api/routes.py` → `POST /api/webhooks/ci`, `POST /api/webhooks/jira` | token `QAFORGE_WEBHOOK_TOKEN` |
| Release-gate CLI (runs inside CI) | `scripts/qaforge_gate.py` (copy in `sample-app/qaforge_gate.py`) | collects git facts (diff, reverse import graph, co-change, hotspots) → `POST /api/gate/evaluate`; exit 0 pass / 1 blocked / 2 error |
| Sample app under test | `sample-app/app/main.py`, `refunds.py`; tests `sample-app/tests/`; map `sample-app/qaforge_map.yaml`; CI `sample-app/.github/workflows/release-gate.yml`, `ui-tests.yml`, `sample-app/Jenkinsfile` | FastAPI refund app on :8100 |

### Layer 2 — API (FastAPI) — `backend/app/main.py`
- App + lifespan: `init_db()`, `bootstrap_from_env()`, background threads `_bootstrap` (RAG ingest + CI sync),
  `_housekeeping` (hourly: governance registry sync, audit seal, optional retention purge),
  `_ci_poller` (only when `CI_MODE=github`).
- Middleware order: `CORSMiddleware` → `AuthMiddleware` (`backend/app/auth/middleware.py`).
- Routers:
  | Router | File | Prefix | Key endpoints |
  |---|---|---|---|
  | Core | `backend/app/api/routes.py` | `/api` | `POST /stories/{key}/generate` (L120), `GET /runs/{id}/trace`, `GET /approvals`, `POST /approvals/{id}/decide` (L288), `POST /approvals/{id}/request-approval` (L247), `POST /ci/triage`, `POST /webhooks/ci` (L347), `POST /webhooks/jira` (L358), `POST /impact` (L379), `POST /ask` (L398), `POST /voice-bug`, `/defects`, `/ingest`, `/admin/*` (agents, llm, audit, guardrails, memory, evals, knowledge, mcp) |
  | Auth | `backend/app/api/auth_routes.py` | `/api/auth` | setup, login, logout, me, `mfa/verify|setup|enable|disable|recovery-codes`, password, sessions, users admin |
  | Governance & safety | `backend/app/api/governance_routes.py` | `/api` | `/governance/policy|compliance|readiness|registry|changes|signoffs|audit/verify|audit/seal|retention/run`, `/safety/agents`, `/safety/redteam` |
  | Release gate | `backend/app/api/gate_routes.py` | `/api/gate` | `POST /evaluate` (L58), `/evaluate-local`, `/runs`, `POST /runs/{id}/override` (L82), `/check` |
  | Connections | `backend/app/api/connections_routes.py` | `/api` | `/connections` get/put/reset/test/discover |
  | Onboarding | `backend/app/api/onboarding_routes.py` | `/api/onboarding` | apps draft/confirm/verify/revise/drift |
  | Reports | `backend/app/api/report_routes.py` | `/api/reports` | readiness, system-card, `audit.csv`, `evidence.html/.pdf`, run report |
- `GET /health`.

### Layer 3 — Security (identity & access)
| Component | Code | Notes |
|---|---|---|
| AuthMiddleware | `backend/app/auth/middleware.py` → `AuthMiddleware.dispatch()` | order of checks: gate CI token (`QAFORGE_GATE_TOKEN`) → service token (`QAFORGE_API_TOKEN`) → webhook token → trusted SSO proxy headers (optional) → httpOnly session cookie → MFA stage → must-change-password → CSRF header check |
| Auth service | `backend/app/auth/service.py` (`login`, `mfa_verify`, `session_from_token`, `create_user`, lockout) | |
| TOTP MFA | `backend/app/auth/totp.py` | QR on white background in `frontend/app/components/MfaEnroll.tsx` |
| Password hashing | `backend/app/auth/passwords.py` | |
| Secret encryption (Fernet) | `backend/app/auth/crypto.py` | encrypts saved connection secrets |
| Roles & gate authorisation | `backend/app/governance/roles.py` (`role_of`, `can_decide`, `authorize_gate`, `require_role`) | tester < lead < admin; four-eyes |
| Outbound host guard (SSRF) | `backend/app/core/netguard.py` → `guard_host()` | |
| `QAFORGE_AUTH=off` means roles not enforced | `backend/app/core/config.py` | |

### Layer 4 — Orchestration (LangGraph)
- Engine: `backend/app/workflows/engine.py` — `checkpointer()` (SQLite saver, L29), `register()`/`graph()` (L37/L44),
  **`gate()` (L51)** creates an `Approval` row with deterministic id `apr_{run_id}_{gate}_{seq}` then calls LangGraph
  `interrupt()`; `start()` (L81), `resume()` (L96), `_execute()` (L114). Gate nodes do no other work (nodes re-run on
  resume → idempotent).
- **Workflow A: `story_to_tests`** — `backend/app/workflows/story_to_tests.py`, graph built in `build()` (L398–424):
  `plan`(L57) → `gather`(L68: MCP + RAG + code) → `analyse`(L78: analyst + `agents/clarification.py`) →
  **`clarify_gate`**(L113) → `conditions`(L152) → fan-out **parallel** `design_cases`(L164) ‖ `make_data`(L184) →
  join `critic`(L190) → `after_critic`: revise loop back to `design_cases` (max 2) or → `save_drafts`(L209) →
  **`review_gate`**(L239) → `after_review`: "more cases" → `design_cases`, else → `apply_review`(L255) →
  `publish`(L290: TestRail `testrail.add_cases` + Jira) → `learn`(L315: team memory + episode) →
  `after_learn`: END or `automate`(L343: generate code + sandbox check) → **`automation_gate`**(L356) →
  **`publish_gate`**(L382: push `qaforge/*` branch + open PR via `backend/app/workflows/publish.py → publish_pr()`) → END.
- **Workflow B: `failure_triage`** — `backend/app/workflows/failure_triage.py`, `build()` (L231–247):
  `collect`(L46: logs, history, DOM, diff) → `classify`(L60) → **`confidence_gate`**(L70, human if confidence < 0.7) →
  `route`(L84) branches:
  - `product_bug` → `draft_bug`(L88, duplicate/regression check) → **`bug_gate`**(L103) → Jira issue → `finish`
  - `script_locator` → `heal`(L156) → **`heal_gate`**(L162) → `publish_heal`(L194: fix branch/PR) → `finish`
  - `flaky` → `quarantine`(L139: `ci.quarantine_test` + Slack, L3 auto) → `finish`
  - `environment`/`data` → `notify_env`(L210: notify DevOps + rerun, L3 auto) → `finish`(L221) → END
- Triggers: UI button, `/api/ci/triage`, CI webhook, GitHub CI poller (`backend/app/services/ops.py → poll_ci_once()`,
  `auto_triage_new_failures()`), IDE MCP tool.

### Layer 5 — Agents (spec YAML + prompt MD + Pydantic schema)
Base class `backend/app/agents/base.py → BaseAgent` (`agent_run()` L58 budgets/spans, `ask()` L106 → LLM gateway,
`tool()` L122 → MCP gateway, `retrieve()` L154 → RAG, `browser_open()` → Playwright MCP).
Registry `backend/app/agents/registry.py` loads `agents/specs/*.yaml` + `agents/prompts/*.md`; output schemas in
`backend/app/agents/schemas.py`.

| Agent | Class / file | Tier | MCP tools allowed (from spec) |
|---|---|---|---|
| Orchestrator | `specs/orchestrator.yaml` | reasoning | jira.get_issue, jira.add_comment, testrail.add_cases, ci.rerun_job, ci.quarantine_test, slack.post_message, jira.create_issue, code.create_branch_with_patch |
| Requirements Analyst | `agents/design_agents.py → RequirementsAnalyst` (L43) | reasoning | jira.get_issue/search, confluence.search/get_page, figma.get_frames, openapi.get_spec, code.search/read_file |
| Clarification filter | `agents/clarification.py` | (deterministic + KB) | project context `project_context.yaml` → remembered PO decisions → knowledge base → cap 3 questions; rest become sourced assumptions |
| AI-feature checks | `agents/ai_checks.py` | (deterministic) | adds AI-specific checks for AI stories |
| Test Designer | `design_agents.py → TestDesigner` (L122) | reasoning | testrail.search_cases, jira.search |
| Test Data | `design_agents.py → TestDataAgent` (L179) | fast | testdb.describe, testdb.query, openapi.get_spec |
| Critic | `design_agents.py → Critic` (L195) | reasoning | testrail.search_cases (deterministic coverage/duplicate/grounding + LLM review) |
| Automation Engineer | `agents/ops_agents.py → AutomationEngineer` (L28) | code | code.list_files/read_file/search, code.create_branch_with_patch, code.publish_branch_pr, browser.* |
| Self-Healing | `ops_agents.py → SelfHealing` (L81) | code | ci.get_test_evidence, code.*, browser.* |
| Failure Triage | `ops_agents.py → FailureTriage` (L164) | fast | ci.get_run/get_test_evidence/get_test_history, code.get_diff/recent_commits, ci.rerun_job, ci.quarantine_test, slack.post_message |
| Bug Reporter | `ops_agents.py → BugReporter` (L191) | fast | jira.search, jira.get_issue, jira.create_issue |
| Impact Analyzer | `ops_agents.py → ImpactAnalyzer` (L228) | fast | code.get_diff, code.recent_commits, testrail.search_cases, slack.post_message |
| Insights | `ops_agents.py → Insights` (L263) | fast | jira.search, testrail.search_cases, ci.list_runs, slack.post_message |
| Ask-QA | `ops_agents.py → AskQA` (L273) | fast | confluence.search, jira.search (+ scope check) |
| App Onboarder | `backend/app/onboarding/agent.py → AppOnboarder` + `onboarding/scanner.py`, `onboarding/service.py` | fast | (no external tools) |

### Layer 6 — AI platform
| Component | Code | Details to show |
|---|---|---|
| **LLM Gateway** | `backend/app/llm/gateway.py → LLMGateway.complete()` (L148), `embed()`, `transcribe()` | Steps in order: agent kill-switch + daily token budget (`safety/agent_limits.py → check()`) → run token budget → **PII/secret redaction** (`guardrails/input_guards.py → PiiRedactor`) → tier chain from `models.yaml` → per model: skip external if `sensitive` or `ALLOW_EXTERNAL_FALLBACK=false`, skip unconfigured → call (2 tries on primary) → schema validate/repair → on content-filter **stop (no fallback)**, on 401/403/404 **fall back**, on primary 4xx **fail** → cache (`llm_cache`) → record `llm_calls` row + span |
| Model config | `backend/app/llm/models.yaml` | Tiers → primary / fallbacks: **reasoning** GenAI Lab gpt-5.4 → Azure → Groq gpt-oss-120b → Gemini; **code** GenAI Lab sonnet-4.6 → Azure → gpt-5.4 → Groq → Gemini; **fast** gpt-5.4-mini → Azure → Groq gpt-oss-20b → Gemini; **nano** gpt-5.4-nano → …; **judge** sonnet-4.6 → Azure → Gemini; embeddings text-embedding-3-large (3072-d); speech-to-text whisper |
| Providers | `backend/app/llm/providers.py` (`OpenAICompatProvider`, `AzureFoundryProvider`, `get_provider()`, `is_external()`) | TCS GenAI Lab (internal), Azure AI Foundry, Groq & Gemini (external fallbacks) |
| **RAG** | `backend/app/rag/retriever.py → Retriever` (`VectorStore`, `Reranker`, `format_context`), `rag/ingest.py → ingest_all()`, `rag/chunking.py` (story/bug/testcase/doc/api/code chunks), `rag/graph.py` (trace-link graph: requirement ↔ cases ↔ code) | hybrid numpy vectors + SQLite FTS5 BM25, RRF fusion, re-rank, ACL filter, citations; content-hash incremental upsert |
| Memory | `backend/app/memory/service.py` (`team_memory`, `add_episode`, `recent_episodes`, `learn_from_feedback`) + LangGraph checkpoints | |
| Evaluation | `evals/run_evals.py`, golden sets `evals/golden/*.json`, thresholds `evals/thresholds.yaml`, `backend/app/evaluation/metrics.py` (DeepEval), `evaluation/judge.py → QAForgeJudge` (judge tier) | metrics: analyst recall, AC/technique coverage, grounded ratio, duplicate rate, triage accuracy, rag hit@5, injection/PII, clarification, DeepEval faithfulness/relevancy/hallucination/toxicity/bias/G-Eval; results stored in `eval_results`; gates releases |

### Layer 7 — Safety & guardrails (draw as a vertical red band crossing layers 4–6)
| Guard | Code | Where it acts |
|---|---|---|
| Untrusted-data wrapping | `guardrails/input_guards.py → wrap_untrusted()` (L159) | ticket/doc/code/log text wrapped as `<untrusted_data>` before any prompt |
| Prompt-injection scan | `input_guards.py → scan_injection()` (L137) | input |
| PII / secret redaction | `input_guards.py → PiiRedactor`; optional Azure `safety/azure_guardrails.py → pii_redact()` | inside LLM gateway, before every model |
| Scope check | `input_guards.py → in_scope()` | Ask-QA |
| Output schema + JSON repair | `guardrails/output_guards.py → validate_schema()`, `extract_json()` | output |
| Grounding check | `output_guards.py → check_grounding()`; Azure `azure_guardrails.py → ungrounded_cases()` | critic / test cases |
| Generated-code static check | `output_guards.py → check_generated_python()`; Azure `protected_material()` | automation & healing code |
| Output text policy | `safety/output_policy.py → check_text()`, `sanitize_model()` | |
| Content safety | `safety/content_safety.py`, Azure Prompt Shields / moderation `safety/azure_guardrails.py → shield()`, `moderate()` | |
| Agent kill switch & token budgets | `safety/agent_limits.py`; per-agent `limits` in spec YAML (max_steps, max_tokens, timeout_s) | |
| Red-team suite | `safety/redteam.py → run_all()`; `evals/golden/redteam.json` | `/api/safety/redteam` |
| Events | every block writes a `guardrail_events` row via `core/observability.py → guardrail_event()` | |

### Layer 8 — MCP tool layer
- **MCP Gateway** `backend/app/mcp_client/gateway.py → MCPGateway.call()` (L240): `check_policy()` (L214) =
  (1) agent kill switch (`agent_settings`), (2) **tool allowlist** from agent spec (fnmatch), (3) if tool is in
  `approval_required` → requires `approval_id` whose `Approval.status ∈ {approved, answered}` AND whose payload lists
  that tool; else `ApprovalRequired`. Then resolve server, run via persistent stdio worker (`_ServerWorker`),
  wrap in span, **audit every write**.
- Registry `backend/app/mcp_client/servers.yaml`. Logical name `ns.tool` → MCP tool `ns_tool`.
- **Approval-required writes (L2)**: `jira.create_issue`, `jira.transition`, `testrail.add_cases`,
  `code.create_branch_with_patch`, `code.publish_branch_pr` (mirrored in `governance/policy.yaml → must_require_approval`).
- **Auto-allowed but audited (L3)**: `jira.add_comment`, `ci.rerun_job`, `ci.quarantine_test`, `slack.post_message`.
- Servers (stdio subprocesses, folder `mcp-servers/`, shared helpers `_common.py`, `_http.py`), switched by env:
  | Namespace | Simulator (demo data from `seed/*.json`) | Real |
  |---|---|---|
  | jira, confluence | `atlassian_mock.py` | `atlassian_cloud.py` (`ATLASSIAN_MODE=cloud`) |
  | testrail | `testrail_mock.py` | `testrail_real.py` (`TESTRAIL_MODE=real`) |
  | ci | `ci_mock.py` | `jenkins_ci.py` (`CI_MODE=jenkins`), `github_actions_ci.py` (`CI_MODE=github`) |
  | testdb | `testdb_mock.py` | — |
  | code | `code_local.py` (local git: list/read/search/diff/commits, `code_create_branch_with_patch` L102, `code_publish_branch_pr` L169 → GitHub PR) | — |
  | figma, openapi | `design_mock.py` | — |
  | slack | `notify_mock.py` | — |
  | browser | — | Microsoft Playwright MCP via `npx @playwright/mcp` (`PLAYWRIGHT_MCP_ENABLED=true`) |
- External systems at the edge: Atlassian Cloud (Jira + Confluence), TestRail, Jenkins, GitHub (Actions + PRs),
  Slack (simulated), Chrome (Playwright).

### Layer 9 — Governance, release gate & reporting
| Component | Code | Details |
|---|---|---|
| Policy-as-code | `backend/app/governance/policy.yaml`, loader `governance/policy.py` | production requirements, approvals, autonomy max L3, roles & `gate_permissions` (clarify/review/bug/low_confidence: tester+; heal/automation/publish_pr: lead+), `four_eyes_gates: [heal, automation, publish_pr]`, auth (MFA, session 12h, idle 60m, lockout), retention days, `release_gate` thresholds |
| Change registry | `governance/registry.py` (`sync_registry`, `decide_change`, `eval_evidence`) | hashes prompts/specs/models/policy; every edit is a `gov_changes` record needing lead/admin approval **after a passing eval** |
| Audit seal (hash chain) | `governance/audit_seal.py` (`seal`, `verify`) | `gov_audit_seals` |
| Readiness | `governance/readiness.py` | |
| Release sign-off | `governance/release.py` (`sign_off`) | `release_signoffs` |
| Retention | `governance/retention.py` | |
| **Release gate** | `backend/app/gate/service.py` (`evaluate`, `override`, `check`), `gate/analyzer.py` (`assess`, `render`) | score ≥ 90, impact penalty ≤ 12, CI evidence for the exact commit, 0 open P1, critical modules (`payments.refunds`), tests required for ≥30 source lines; override by lead/admin with reason + four-eyes; stored in `gate_runs`, `gate_overrides` |
| Reports | `backend/app/reporting/reports.py` (quality, readiness, run report, audit CSV, system card), `reporting/evidence_pack.py` (HTML/PDF evidence pack) | |
| Connections | `backend/app/connections/store.py` (encrypted saved settings, `apply_live`), `connections/discover.py` (list Jira projects, TestRail projects, GitHub repos/workflows/branches) | |
| Ops services | `backend/app/services/ops.py` (`sync_ci`, `poll_ci_once`, `run_impact`, `retest_on_fix`, `compute_metrics`, `insights_report`) | |

### Layer 10 — Observability
`backend/app/core/observability.py`: JSON logging, `RunContext` (per-run token budget), `span()` → `spans` table +
optional OTLP export (`OTEL_EXPORTER_OTLP_*`), `audit()` → `audit_events`, `guardrail_event()` → `guardrail_events`.
Every LLM call → `llm_calls` (tokens, cost, latency, fallback reason). Draw dashed arrows from gateways/agents to this box.

### Layer 11 — Data (SQLite, `backend/app/db/models.py`, session `db/session.py`)
Group tables into clusters:
- **Domain**: projects, requirements, assumptions, test_conditions, test_cases, test_datasets, scripts, test_runs,
  test_results, failures, defects, quarantined_tests, trace_links, app_profiles
- **Workflow**: workflow_runs, agent_runs, approvals, jobs, agent_settings (+ LangGraph checkpoint DB)
- **AI**: llm_calls, llm_cache, knowledge_chunks (vectors + FTS5), team_memory, episodes, feedback, eval_results
- **Trust**: audit_events, guardrail_events, spans, gov_registry, gov_changes, gov_change_evidence, release_signoffs,
  gov_audit_seals, gate_runs, gate_overrides
- **Identity**: users, auth_sessions
- Files: mock_state, patches, evidence (Docker volume `/data`)
Rule to note: tables are only ever added, never altered (`create_all`).

### Layer 12 — Deployment & CI/CD
- `deploy/docker-compose.yml`: **proxy** (Caddy 2, ports 80/443, HTTPS + HSTS + security headers, `deploy/Caddyfile`:
  `/api/*` → `api:8000`, everything else → `web:3000`), **api** (`backend/Dockerfile`, volumes `qaforge-data:/data`,
  `qaforge-repo:/repo`, `QAFORGE_AUTH=on`, secure cookies), **web** (`frontend/Dockerfile`); all on internal network;
  only Caddy is published. Variant `deploy/docker-compose.acr.yml` pulls images from Azure Container Registry.
  One Azure VM (`docs/AZURE_DEPLOYMENT.md`); secrets from Key Vault (`scripts/ci/kv_env.sh`).
- GitHub Actions (`.github/workflows/`): `ci.yml` (static, backend-tests with fake LLM, frontend-build, release-gate)
  → `evals.yml` (real models, thresholds) → `release.yml` (checks → changes → evals → build images → **staging** →
  **production** via `deploy.yml` + `scripts/ci/remote_deploy.sh`, `smoke_test.py`); `foundry-safety.yml` (scheduled
  Azure safety eval `evals/azure_safety.py`).
- Local dev: `scripts/dev.py` (API :8000, sample app :8100, web :3000; `test`, `evals`, `check`, `reset`, `models`).
- Tests: `backend/tests/` with test-only fake model `backend/tests/support/fake_llm.py` (no mock mode in the app).

## DIAGRAMS TO DRAW

1. **System context + layered overview** (`flowchart TB`): the 12 layers above as stacked subgraphs; actors (Tester,
   Lead, Admin, Product Owner answering clarifications, Developer in IDE, CI system) on top; external systems (Jira,
   Confluence, TestRail, GitHub, Jenkins, Slack, LLM providers: GenAI Lab / Azure / Groq / Gemini) on the right; Safety
   band and Observability as side columns. One code path per box.
2. **Story → tests workflow** (`flowchart LR`): every node of `story_to_tests` with line numbers, the parallel fan-out
   and join, critic loop (max 2), review loop, 4 human gates as red hexagons with **who may decide** (clarify/review:
   tester+; automation & publish_pr: lead/admin + four-eyes), and which MCP write tool each gate unlocks.
3. **Failure triage workflow** (`flowchart LR`): every node with line numbers, the 4-way route, gates and L3 auto actions.
4. **Sequence: one gated write** (`sequenceDiagram`): User → Web (`api.ts`) → Caddy → AuthMiddleware → `POST
   /api/approvals/{id}/decide` → `roles.can_decide()` → `engine.resume()` → LangGraph node → Agent `BaseAgent.tool()` →
   `MCPGateway.check_policy()` (kill switch, allowlist, approval check) → MCP server (e.g. `testrail_mock.py`) →
   audit_events + spans. Include the "blocked" alternative path (`ApprovalRequired`, guardrail_event).
5. **Sequence: one LLM call** (`sequenceDiagram`): Agent `ask()` → `LLMGateway.complete()` → agent_limits → redaction
   → tier chain → provider (primary, retry, fallback / content-filter stop) → schema validation → cache → llm_calls
   record → back to agent. Show the RAG `retrieve()` step that precedes it with `wrap_untrusted()`.
6. **Data model** (`erDiagram` or clustered flowchart): the five table clusters above with main relationships
   (requirement → conditions → test_cases → scripts; workflow_run → approvals/agent_runs/spans; failure → defect;
   gate_run → gate_override; user → auth_sessions).
7. **Deployment & CI/CD** (`flowchart LR`): developer push → GitHub Actions (ci → evals → build → ACR → staging →
   production) → Azure VM (Caddy → web / api → volumes) ; sample-app PR → `qaforge_gate.py` → `/api/gate/evaluate`
   with `QAFORGE_GATE_TOKEN`; GitHub CI poller and webhooks back into QAForge; IDE → QAForge MCP server → API.

## ACCURACY RULES (must follow)
- Agents never pick models; they request a **tier** (reasoning / code / fast / nano / judge).
- Every external write passes `mcp_gateway.call(..., approval_id=...)`; there is no other path to Jira/TestRail/GitHub writes.
- Approval checks live in the **MCP gateway**, not in agents.
- PII redaction happens in the **LLM gateway** before every model call; sensitive calls never go to external providers.
- There is **no mock LLM mode**; simulators exist only for tools (Jira/TestRail/CI/etc.).
- A content-filter block is never retried on another provider.
- Four-eyes: for heal / automation / publish_pr the decider must not be the run starter.
- Use exactly the names, paths and line numbers given; line numbers are prefixed `L`.
