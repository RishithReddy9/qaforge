# Prompt: generate the QAForge architecture diagrams

Copy everything below the line into a diagram-capable AI tool (Claude, ChatGPT, Eraser.io, Napkin, Lucid AI, draw.io AI,
Mermaid Live). Every fact, path and line number was read from the repository on 2026-12-12. Paths are relative to the repo
root `qaforge/`. Line numbers are written `L123`. They move when code changes, so check them again before a final release.

---

## 1. ROLE AND GOAL

You are a senior solution architect and technical illustrator. Produce a **set of detailed, accurate and easy-to-read
architecture diagrams** for **QAForge**, an agentic QA platform. Someone who has never seen the code should understand from the
diagrams alone:

- what the product does, end to end;
- every main component and **which source file implements it**;
- how requests, data and control flow between components;
- **where every human approval happens, who may give it, and which outside write it unlocks**;
- which safety, security, evaluation, governance and reporting controls apply, and where.

Use ONLY the facts in this prompt. Do not invent components, clouds, queues, databases or arrows. If something is unclear,
label it "(see code)" instead of guessing. **Do not draw anything listed in section 12 ("Not in the product").**

## 2. OUTPUT FORMAT

1. Draw the **8 diagrams** listed in section 13, each in its own **Mermaid** code block (`flowchart`, `sequenceDiagram` or
   `erDiagram` as stated). Mermaid must render without errors:
   - put every label in double quotes, use `<br/>` for line breaks, and no other HTML except `<code>` / `<b>` / `<i>`;
   - give nodes short ids (`LLMGW`, `MCPGW`), never ids with spaces or dots;
   - use `subgraph id["Title"]` for layers.
2. Each component box has **two lines**: its plain name, then its code reference in monospace, for example
   `"LLM gateway<br/><code>backend/app/llm/gateway.py → LLMGateway.complete() L158</code>"`.
3. Each arrow has a **short verb label** ("calls tool", "writes audit", "pauses for approval", "polls every 60 s").
4. Use one **colour legend** in every diagram (include a small legend subgraph). Use `classDef`:
   - **Blue** `#2563eb` — people and the web app (experience)
   - **Teal** `#0d9488` — API, middleware, workflow engine, agents (orchestration)
   - **Amber** `#d97706` — AI platform: LLM gateway, model tiers, RAG, memory, evals
   - **Red** `#dc2626` — safety, security, guardrails and **human approval gates** (draw gates as hexagons `{{"..."}}`)
   - **Green** `#16a34a` — MCP tool layer and outside systems (Jira, Confluence, GitHub, GitHub Actions, LLM providers, Azure)
   - **Grey** `#64748b` — data stores (cylinders `[("...")]`)
   - **Solid arrows** = synchronous request flow; **dashed arrows** `-.->` = background jobs, polling, traces, audit.
5. After each diagram write:
   - **"How to read this"**: 3–6 plain-English bullets;
   - **"Code map"**: a table `Component | File | Key function / class`.
6. Finish with a **glossary** (section 14) and a **one-paragraph summary** fit for a slide.

## 3. SYSTEM SUMMARY

QAForge is a web-only platform that testers and QA leads use against **real Jira/Confluence Cloud, GitHub and GitHub Actions**.

**Core flow:** Jira story → clarifying questions → test conditions → test cases + test data (critic loop) → human review →
**QAForge's own test library** → (a person starts) automation scripts → pull request → CI test results → CI failure sorting
(triage) → test evidence.

**Core rule:** **a person approves every step that writes to an outside system.** The only exception is rerunning a CI job.

**Priorities, in order:** Safety · Security · Evals · Governance · Reporting.

**Stack:** Python 3.12+ · FastAPI · SQLAlchemy on SQLite · LangGraph with a SQLite checkpointer · MCP Python SDK v2
(`MCPServer`, stdio) · OpenAI-compatible clients for TCS GenAI Lab, Azure AI Foundry, Groq and Gemini · numpy vectors + SQLite
FTS5 for retrieval · Next.js 16 + React 19 + Tailwind 4 + shadcn/ui · Docker Compose + Caddy on one Azure VM.

**Nothing calls into QAForge from outside:** no webhooks, no machine tokens, no MCP server of its own. Jira changes, CI results
and pull requests arrive by **polling and background sync**.

## 4. ACTORS

| Actor | What they do | Code that enforces it |
|---|---|---|
| **Tester** | Generates and reviews test cases, answers clarifying questions, files bugs, records manual results, asks questions | role `tester` in `backend/app/governance/policy.yaml → roles` |
| **QA lead** | Everything a tester does, plus code gates (automation, heal, publish PR, quarantine) as the **second person** | `gate_permissions`, `four_eyes_gates` in `policy.yaml`; `backend/app/governance/roles.py → can_decide() L76` |
| **Admin** | Users, MFA, kill switch, budgets, retention, governance approvals, setup | `admin_actions` in `policy.yaml`; `/users`, `/oversight` pages |
| **Product Owner** | Answers the few questions QAForge posts on the Jira story (read back by sync, confirmed by a tester) | `backend/app/api/work_routes.py → /work/stories/{key}/po-replies` |
| **Developer** | Merges the QAForge pull request in GitHub; CI then runs the tests | GitHub (outside QAForge) |

## 5. COMPONENT INVENTORY BY LAYER (with code references)

### Layer 1 — Experience: Next.js web app (`frontend/`)
| Component | Code | Notes |
|---|---|---|
| App shell, sidebar, command palette, guided tour | `frontend/app/components/AppShell.tsx`, `Sidebar.tsx`, `CommandPalette.tsx` (Ctrl+K), `Tour.tsx`, `PageReveal.tsx` | shadcn/ui primitives in `frontend/components/ui/`; app blocks in `frontend/app/components/qf.tsx` |
| Navigation | `frontend/app/lib/nav.ts → NAV_GROUPS` | **Work:** My work `/`, Stories `/stories`, Test cases `/tests`, Failures `/triage`, Test evidence `/release-gate`, Ask `/ask`, Reports `/reports` · **Admin:** AI oversight `/oversight`, Setup `/connections`, Users `/users` |
| AI oversight hub | `frontend/app/oversight/page.tsx` | tiles: Safety `/safety`, Evals `/evals`, Governance `/governance`, Metrics `/metrics`, Observability `/metrics#observability`, Operations `/admin` |
| Approval panel | `frontend/app/components/GatePanel.tsx`, `frontend/app/lib/approvals.ts` | a tester on a code gate sees "Send approval request to lead" instead of the decision buttons |
| Run view | `frontend/app/runs/[id]/page.tsx`, `RunStepper.tsx`, `DiffView.tsx`, `Automation.tsx` | |
| Story view | `frontend/app/stories/[key]/page.tsx`, `StoryPath.tsx` | assumptions, coverage, automation |
| Workspace switcher | `frontend/app/components/WorkspaceSwitcher.tsx` | sends `X-QAForge-Workspace` |
| Sign-in and MFA | `frontend/app/login/page.tsx`, `AuthCard.tsx`, `MfaEnroll.tsx` (QR on white) | |
| API client | `frontend/app/lib/api.ts` | `credentials: "include"` (httpOnly cookie) + header `X-QAForge-CSRF: 1` |
| Other pages | `cycles/`, `review/`, `onboarding/`, `setup/`, `account/`, `security/` | |

### Layer 2 — Edge and API (`backend/app/main.py`)
- **Caddy 2 reverse proxy** (`deploy/Caddyfile`): automatic HTTPS, HSTS, `nosniff`, `X-Frame-Options DENY`; `/api/*` → `api:8000`,
  everything else → `web:3000`.
- **Middleware, outermost to innermost** (`main.py`): request log (adds `X-Request-ID`) → `CORSMiddleware` →
  **`AuthMiddleware`** (`backend/app/auth/middleware.py`) → **`WorkspaceMiddleware`** (`backend/app/workspaces/middleware.py`).
- **Startup** (`main.py → lifespan`): `init_db()`, `bootstrap_from_env()`, `pricing.backfill()`, `sync.recover_interrupted()`,
  `engine.recover_interrupted()`, then three background threads:
  - `sync.scheduler` — Jira, Confluence, code and CI sync for every workspace, every `SYNC_INTERVAL_MINUTES` (default 15) —
    `backend/app/sync/service.py → scheduler() L171`;
  - `_ci_poller` — every `CI_POLL_SECONDS` (default 60): `services/ops.py → poll_ci_once() L152` and `work/pulls.py → poll() L73`,
    then `work.announce_waiting()` / `work.snapshot_stories()`;
  - `_housekeeping` — hourly: `governance/registry.py → sync_registry() L98`, `governance/audit_seal.py → seal() L59`, daily
    retention purge (`governance/retention.py`).
- **Routers** (all under `/api`):

| Router | File | Prefix | Key endpoints |
|---|---|---|---|
| Core | `backend/app/api/routes.py` | `/api` | `GET /stories` L78, `POST /stories/{key}/generate` L154, `POST /stories/{key}/automate` L169, `GET /runs/{id}/trace` L254, `GET /approvals` L272, `POST /approvals/{id}/request-approval` L308, **`POST /approvals/{id}/decide` L354**, `POST /ci/sync` L377, `POST /ci/triage` L410, `POST /ask` L454, `GET /defects` L505, `/admin/*` (agents, llm, observability, audit, guardrails, memory, evals, knowledge, mcp) L524–L718 |
| Auth | `backend/app/api/auth_routes.py` | `/api/auth` | status, setup, login, logout, me, `mfa/verify|setup|enable|disable|recovery-codes`, password, sessions, users admin |
| Workspaces | `backend/app/api/workspace_routes.py` | `/api` | `/workspaces`, members, `/setup/health`, `/sync` |
| Test library | `backend/app/api/case_routes.py` | `/api/tests` | list, `POST /results` |
| Work | `backend/app/api/work_routes.py` | `/api` | `/work/mine`, notices, assignments, story status, PO replies, automation suggestion/targets, story code, `/workspace-settings`, `/health/details`, `/cycles` (+ results, bug draft, sign-off) |
| Governance & safety | `backend/app/api/governance_routes.py` | `/api` | `/governance/dashboard|audit/*|registry|changes|signoffs|retention/run`, `/safety/agents`, `/safety/redteam`, `/safety/latest` |
| Test evidence | `backend/app/api/gate_routes.py` | `/api/gate` | `/policy`, `/evaluate-local`, `/runs` (warn-only: nothing to override) |
| Connections | `backend/app/api/connections_routes.py` | `/api` | `/connections` get/put/reset, `/connections/test/{system}`, `/connections/discover/{what}` |
| Onboarding | `backend/app/api/onboarding_routes.py` | `/api/onboarding` | apps draft, profiles confirm/verify, revise, versions, drift |
| Reports | `backend/app/api/report_routes.py` | `/api/reports` | test coverage, metrics, detail reports, readiness, system card, audit (CSV/PDF), evidence pack (HTML/PDF), run report, online evals PDF |
| Health | `main.py` | — | `GET /health` |

### Layer 3 — Security: identity, access, workspaces
| Component | Code | Notes |
|---|---|---|
| AuthMiddleware | `backend/app/auth/middleware.py → AuthMiddleware.dispatch()` | open paths: `/api/auth/status|login|setup`; optional trusted SSO proxy headers; otherwise httpOnly session cookie → MFA stage → must-change-password → **CSRF header** on non-GET |
| Auth service | `backend/app/auth/service.py → login() L399, mfa_verify() L437, session_from_token() L262, create_user() L110` | lockout after `max_failed_logins` (5) for 15 min; session 12 h, idle 60 min |
| TOTP MFA | `backend/app/auth/totp.py` | required for tester, lead, admin (`policy.yaml → auth.mfa_required_roles`) |
| Passwords | `backend/app/auth/passwords.py` | minimum length 12 |
| Secret encryption | `backend/app/auth/crypto.py`; `backend/app/connections/persistence.py` | saved Jira/GitHub tokens encrypted in `connections.json`; secrets are write-only in the API |
| Roles and gate permissions | `backend/app/governance/roles.py → role_of() L28, authorize_gate() L65, can_decide() L76, require_role() L99` | tester < lead < admin; **four-eyes** on `heal`, `automation`, `publish_pr`, `quarantine` |
| Workspace isolation | `backend/app/workspaces/middleware.py`, `workspaces/context.py → current() L65, check() L74, use() L35, mapping() L83` | a workspace = one Jira project key; the server, not the browser, decides the workspace; every object found by id is checked |
| Outbound host guard | `backend/app/core/netguard.py` | blocks calls to internal addresses (SSRF) |
| Repository clone | `backend/app/workspaces/repo.py → ensure() L93` | QAForge clones each workspace's repo into `data/repos/`; token via env, symlinks checked out as plain files; never touches a folder a person chose (`source_path`) |
| `QAFORGE_AUTH=off` | `backend/app/core/config.py` | roles are not enforced (local use) |

### Layer 4 — Orchestration: LangGraph workflow engine
**Engine** — `backend/app/workflows/engine.py`
- `checkpointer()` L30 (SQLite saver = working memory), `register()` L38, `graph()` L45.
- **`gate()` L52**: creates an `Approval` row with the deterministic id `apr_{run_id}_{gate}_{seq}`, payload + the list of tools it
  unlocks, marks the run `waiting_approval`, then calls LangGraph `interrupt()`. Gate nodes do no other work because nodes run
  again on resume.
- `start()` L82 (creates `WorkflowRun`, audits `workflow_started`, runs in a thread pool), **`resume()` L97** (rejects empty
  decisions, records decider, **seals** the approval content hash via `mcp_client/approvals.py → seal()`, resumes with
  `Command(resume=…)`), `_execute()` L128 (RunContext with token budget, `span("workflow:…")`, cost roll-up from `llm_calls`),
  `recover_interrupted()` L164 (runs that lost their thread on restart are marked failed; runs waiting for a person resume from
  their checkpoint).

**Workflow A — `story_to_tests`** — `backend/app/workflows/story_to_tests.py`, graph `build()` L380–L402:

```
START → gather L64 (RequirementsAnalyst.gather_context: Jira + Confluence + code + RAG,
existing library cases) → analyse L86 (RequirementsAnalyst.analyse + clarify → clarification pipeline, saves assumptions)
→ comment_gate L125  {{analysis_comment: tester+ · unlocks jira.add_comment}}   (skipped if nothing to post)
→ clarify_gate L136  {{clarify: tester+ · answers / proceed with assumptions}}   (skipped if no questions or mismatches)
→ conditions L180 (TestDesigner.conditions + NFR checks + AI-feature checks)
→ design_cases L192 (TestDesigner.cases) → critic L218 (Critic.review)
     └─ after_critic L233: verdict "revise" → back to design_cases (MAX_CRITIC_LOOPS = 2, L28)
→ make_data L212 (TestDataAgent.build: made-up data for the final case list)
→ save_drafts L237 (TestCase drafts, CaseCodeRef, TestDataSet)
→ review_gate L276  {{review: tester+ · per-case approve / edit / reject · unlocks jira.add_comment}}
     └─ after_review L287: "more cases" requested → back to design_cases
→ apply_review L293 (statuses + Feedback rows) → publish L332 (testing/library.py → publish(): refused unless the review was
approved; trace links; Jira comment listing new case ids) → learn L351 (memory/service.py → learn_from_feedback, add_episode) → END
```
Note: test data is made **after** the critic loop, not in parallel with case design.

**Workflow B — `automate_story`** — `backend/app/workflows/automation.py`, graph `build()` L163–L170. Started only by a person
(`POST /stories/{key}/automate` → `begin()` L67) for published manual cases, at most `BATCH = 8` per run:

```
START → write_scripts L88 (AutomationEngineer.generate: frameworks.detect → optional live page snapshot via Playwright MCP →
model (code tier) → testing/script_validation.validate → testing/isolated_runner.run_tests in a no-network Docker image)
→ automation_gate L118  {{automation: lead/admin + four-eyes · unlocks code.create_branch_with_patch}}
   approved → mcp_gateway.call("automation_engineer", "code.create_branch_with_patch", approval_id=…) → local branch
   qaforge/<story>-tests-<run>
→ publish_gate L147 → workflows/publish.py → publish_pr() L31
   {{publish_pr: lead/admin + four-eyes · unlocks code.publish_branch_pr}} → push branch + open GitHub PR → END
```
If GitHub is not configured (`publish.py → configured() L19`) the PR gate is not offered and the branch stays local. If the
branch could not be created, no PR is attempted and the reason is saved on the run.

**Workflow C — `failure_triage`** — `backend/app/workflows/failure_triage.py`, graph `build()` L286–L304. Started by the CI
poller (`services/ops.py → auto_triage_new_failures() L119`) or by a person (`POST /ci/triage`):

```
START → collect L49 (FailureTriage.collect: CI logs, history, evidence, diff) → classify L63 (fast tier)
→ confidence_gate L73  {{low_confidence: tester+ · only if confidence < TRIAGE_CONFIDENCE_THRESHOLD (0.7) · person picks category}}
→ route L87:
   product_bug     → draft_bug L106 (BugReporter: duplicate / regression check) → bug_gate L121 {{bug: tester+ · jira.create_issue}} → finish
   flaky           → quarantine L157 (flakiness score) → quarantine_gate L164 {{quarantine: lead/admin + four-eyes · ci.quarantine_test
                     (commits quarantine.json)}} → finish
   script_locator  → heal L201 (SelfHealing.propose) → heal_gate L207 {{heal: lead/admin + four-eyes · code.create_branch_with_patch}}
                     → publish_heal L239 → publish_pr {{publish_pr · code.publish_branch_pr}} → finish
   environment / test_data → notify_env L255 (in-app notice + ci.rerun_job — the ONLY write without approval) → finish
→ finish L276 (episode + audit) → END
```

**Workflow D — `manual_bug`** — `backend/app/workflows/manual_bug.py`: a failed manual test result → `draft` L35 →
`approve` L55 `{{bug · jira.create_issue}}` → END.

### Layer 5 — Agents (spec YAML + prompt MD + Pydantic schema)
- Base class: `backend/app/agents/base.py → BaseAgent` — `agent_run()` L52 (kill switch, step budget, span), `ask()` L100 →
  LLM gateway, `tool()` L116 → MCP gateway, `retrieve()` L148 → RAG, `browser_open()` L139 → Playwright MCP.
- Registry: `backend/app/agents/registry.py` loads `backend/app/agents/specs/*.yaml` + `backend/app/agents/prompts/*.md` (agents that call a model have a prompt).
  Output schemas: `backend/app/agents/schemas.py`. Agents ask for a **tier**, never a model.

| Agent | Class / file | Tier | MCP tools allowed (spec `mcp_tools`) |
|---|---|---|---|
| Orchestrator | `specs/orchestrator.yaml` (workflow actor, no model calls: `story_to_tests._comment`, `ops.retest_on_fix`) | — | jira.add_comment, ci.rerun_job |
| Requirements Analyst | `agents/design_agents.py → RequirementsAnalyst` L90 | reasoning | jira.get_issue (the rest comes from RAG) |
| Clarification pipeline | `agents/clarification.py` (+ `specs/question_resolver.yaml`, fast) | fast | — · already answered → `project_context.yaml` → remembered PO decisions → knowledge base (must cite retrieved evidence) → cap `MAX_BLOCKING_QUESTIONS` (3) → rest become sourced assumptions |
| Test Designer | `design_agents.py → TestDesigner` L187 (+ `agents/nfr_checks.py`, `agents/ai_checks.py`) | reasoning | — |
| Test Data | `design_agents.py → TestDataAgent` L260 | fast | — |
| Critic | `design_agents.py → Critic` L275 (deterministic coverage / duplicate / grounding checks + model review) | reasoning | — |
| Automation Engineer | `agents/ops_agents.py → AutomationEngineer` L23 | code | code.list_files, code.read_file, code.create_branch_with_patch, code.publish_branch_pr, browser.* |
| Self-Healing | `ops_agents.py → SelfHealing` L87 | code | code.read_file, code.search, code.create_branch_with_patch, code.publish_branch_pr, browser.* |
| Failure Triage | `ops_agents.py → FailureTriage` L175 | fast | ci.get_test_evidence, ci.get_test_history, code.get_diff, code.recent_commits, ci.rerun_job, ci.quarantine_test |
| Bug Reporter | `ops_agents.py → BugReporter` L205 | fast | jira.create_issue |
| Ask (Q&A) | `ops_agents.py → AskQA` L287 | fast | — (answers from the knowledge base) |
| App Onboarder | `backend/app/onboarding/agent.py → AppOnboarder` + `onboarding/scanner.py → scan() L81`, `onboarding/service.py` | fast | — |
| Memory | `specs/memory.yaml`, `backend/app/memory/service.py → learn_from_feedback() L40` | fast | — (turns reviewer edits into writing conventions) |
| Re-ranker | `specs/reranker.yaml`, `rag/retriever.py → _llm_rerank()` | fast | — |
| Context drafter | `specs/context_drafter.yaml` | fast | — (drafts `project_context.draft.yaml`, never applied automatically) |
| DeepEval judge | `specs/deepeval_judge.yaml`, `backend/app/evaluation/judge.py` | judge | — |

System actors with fixed allowlists (`backend/app/mcp_client/gateway.py → SYSTEM_ALLOWLISTS` L49): `ingestion`, `api`,
`connect_check`, `evals` — read tools only.

### Layer 6 — AI platform
| Component | Code | Details to show |
|---|---|---|
| **LLM gateway** | `backend/app/llm/gateway.py → LLMGateway.complete()` L158, `embed()` L317 | **in order:** agent kill switch + daily token budget (`safety/agent_limits.py → check()`) → run token budget (`RUN_TOKEN_BUDGET`, 400 000) → workspace "keep data internal" makes the call sensitive → **PII / secret redaction** (`guardrails/input_guards.py → PiiRedactor`) → when managed safety is required: Prompt Shields on `<untrusted_data>` + NeMo input rail → schema instruction → **tier chain**: skip external providers if sensitive or `ALLOW_EXTERNAL_FALLBACK=false`, skip unconfigured → call (2 tries on primary) → schema validate / repair → **content filter = stop, never retried elsewhere**; 401/403/404 = fall back; other 4xx on primary = fail → NeMo output rail → `llm_calls` row (tokens, cost, latency, fallback reason) + span; `llm_cache` |
| Model config | `backend/app/llm/models.yaml` | **reasoning** GenAI Lab gpt-5.4 → Azure → Groq gpt-oss-120b → Gemini 3.6 Flash → Gemini 3.5 Flash-Lite · **code** GenAI Lab sonnet-4.6 → Azure → gpt-5.4 → Groq → Gemini · **fast** gpt-5.4-mini → Azure → Groq gpt-oss-20b → Gemini · **nano** gpt-5.4-nano → Azure → Groq → Gemini · **judge** sonnet-4.6 → Azure → Gemini · embeddings text-embedding-3-large (3072-d) |
| Providers | `backend/app/llm/providers.py → OpenAICompatProvider` L55, `AzureFoundryProvider` L119, `get_provider()` L169, `is_external()` L157 | TCS GenAI Lab and Azure AI Foundry = internal; Groq and Gemini = external fallbacks |
| Pricing | `backend/app/llm/pricing.py → cost_of() L54` | cost = tokens × list price in `models.yaml`; a model without a price is shown as **unpriced**, never free |
| **Retrieval (RAG)** | `backend/app/rag/retriever.py → Retriever.search()`, `VectorStore`, `Reranker`, `format_context()` L213; `rag/ingest.py → ingest_all() L61`; `rag/chunking.py` (story, bug, test case, doc, API, code-symbol chunks); `rag/graph.py → link()` (trace links requirement ↔ case ↔ module ↔ defect); `rag/story_code.py` | hybrid: numpy vectors + SQLite FTS5 BM25 → **Reciprocal Rank Fusion** (1/(60+rank)) → ACL filter → model or local re-rank → citations; content-hash incremental upsert |
| Memory | `backend/app/memory/service.py → team_memory(), add_episode(), recent_episodes(), learn_from_feedback()` + LangGraph checkpoints | long-term team conventions and fix patterns; short-term run state |
| Offline evals | `evals/run_evals.py` (`eval_story`, `eval_clarification`, `eval_triage`, `eval_rag`, `eval_guardrails`, `eval_grounding`, `eval_askqa`, `eval_deepeval`, `eval_safety`), golden sets `evals/golden/*.json`, thresholds `evals/thresholds.yaml`, `backend/app/evaluation/metrics.py` (DeepEval), `evaluation/judge.py` | real models only; gate releases. Metrics: analyst recall, AC / technique / non-functional coverage, grounded ratio, duplicate rate, triage accuracy, RAG hit@5, injection & PII, clarification cap, DeepEval faithfulness / relevancy / hallucination / toxicity / bias / G-Eval, red-team block rates. Thresholds are provisional. |
| Online evals | `backend/app/evaluation/online.py → record_ask(), judge_ask(), rate_ask()` | sampled judge of Ask answers + thumbs up/down |

### Layer 7 — Safety and guardrails (draw as a vertical red band across layers 4–6)
| Guard | Code | Where it acts |
|---|---|---|
| Untrusted-data fence | `guardrails/input_guards.py → wrap_untrusted()` L187 | ticket, doc, code, log, PO-reply and browser text wrapped as `<untrusted_data>` before any prompt |
| Prompt-injection scan | `input_guards.py → scan_injection()` L160; Azure Prompt Shields `safety/azure_guardrails.py → shield()` L253 | input |
| PII / secret redaction | `input_guards.py → PiiRedactor` L68 (+ Presidio); Azure Language `azure_guardrails.py → pii_redact()` L349 | inside the LLM gateway, before every model |
| Scope check | `input_guards.py → in_scope()` L212 | Ask |
| NeMo Guardrails | `safety/nemo.py → required() L17, allows() L48` | input and output rails when `GOV_ENVIRONMENT=production` or `QAFORGE_REQUIRE_MANAGED_SAFETY=true` |
| Output schema + JSON repair | `guardrails/output_guards.py → validate_schema() L40, extract_json() L22` | every structured answer |
| Grounding | `output_guards.py → check_grounding() L50`; Azure `azure_guardrails.py → ungrounded_cases() L306` | critic / test cases |
| Generated-code checks | `output_guards.py → check_generated_python() L106`; `testing/script_validation.py`; Azure `protected_material()` L327; `testing/isolated_runner.py` (Docker, no network) | automation and self-healing |
| Output text policy | `safety/output_policy.py → check_text() L29` | Jira comments, answers |
| Content moderation | `azure_guardrails.py → moderate()` (the one Azure client: cached, audited; off when `GUARDRAIL_PROVIDER=local`) | |
| Kill switch + budgets | `safety/agent_limits.py → check()` L46; `AgentSetting` rows; run token budget | per agent, per run |
| Red-team suite | `safety/redteam.py → run_all()` L231; `evals/golden/redteam.json`; `POST /api/safety/redteam` | ticket / RAG injection, PII, tool policy, agent limit, token budget, unsafe code |
| Guardrail events | `core/observability.py → guardrail_event()` L328 → `guardrail_events` | every block |

### Layer 8 — MCP tool layer (the only path to outside systems)
**MCP gateway** — `backend/app/mcp_client/gateway.py → MCPGateway.call()` L254:
1. drops any `ws_context` the caller sent (only the gateway chooses the workspace);
2. **`check_policy()` L222**: (a) agent kill switch, (b) **tool allowlist** from the agent spec (fnmatch), (c) if the tool is in
   `approval_required`: an `approval_id` is required, the approval must be `approved`, **name this tool**, belong to the **same
   workspace**, and its **sealed content hash must still match** (`mcp_client/approvals.py → problem()` L40);
3. **`approvals.consume()`** L51 — each approval can be used **once per tool**;
4. runs the tool on a persistent stdio worker (`_ServerWorker` L107) with the workspace mapping, inside a `span`;
5. **audits every write** and every error (`audit_events`).

Registry: `backend/app/mcp_client/servers.yaml`. Logical name `ns.tool` → MCP tool `ns_tool`.

| Policy list | Tools |
|---|---|
| **approval_required** (mirrored in `governance/policy.yaml → approvals.must_require_approval`) | `jira.create_issue`, `jira.add_comment`, `ci.quarantine_test`, `code.create_branch_with_patch`, `code.publish_branch_pr` |
| **auto_allowed_writes** (audited) | `ci.rerun_job` |

| MCP server (stdio, `mcp-servers/`) | Namespaces | Tools (file → line) | Outside system |
|---|---|---|---|
| `atlassian_cloud.py` | jira, confluence | `jira_get_issue` L114, `jira_search` L123, `jira_list_all` L143, `jira_add_comment` L154, `jira_create_issue` L164, `confluence_search` L218, `confluence_get_page` L246 | Jira + Confluence Cloud |
| `github_actions_ci.py` | ci | `ci_list_runs` L238, `ci_get_run` L263, `ci_get_test_evidence` L292, `ci_get_test_history` L317, `ci_rerun_job` L327, `ci_quarantine_test` L355, `ci_get_coverage` L381 | GitHub Actions |
| `code_local.py` | code | `code_list_files` L66, `code_read_file` L80, `code_search` L91, `code_get_diff` L105, `code_recent_commits` L116, `code_create_branch_with_patch` L126 (branch + patch without touching the working tree), `code_publish_branch_pr` L193 (only `qaforge/*` branches, never force, refuses `.github/workflows` changes, token via `GIT_CONFIG_*` env) | local git clone → GitHub (push + PR) |
| Microsoft Playwright MCP (`npx @playwright/mcp`, only if `PLAYWRIGHT_MCP_ENABLED=true`) | browser | `browser_navigate`, `browser_snapshot`, … (passthrough) | headless Chrome against the app under test |

Shared helpers: `mcp-servers/_common.py → ws_value() L84, workspace_tools() L50` (servers read project settings from the mapping
the gateway sends, never from env at import; only the default workspace falls back to `.env`), `mcp-servers/_http.py`.

### Layer 9 — Test library, work and test evidence
| Component | Code | Details |
|---|---|---|
| **Test library** (system of record) | `backend/app/testing/library.py → publish() L56, cases() L160, record() L211, history() L230` | a case enters only through an approved review gate; result = newest of a person's result or the CI result of a test marked `@pytest.mark.case("<id>")`; "automated" only when merged **and** passed in CI once; results older than `RESULT_MAX_AGE_DAYS` count as not run |
| Framework detection | `backend/app/testing/frameworks.py` | pytest, pytest-playwright, jest, … |
| Test cycles | `backend/app/work/cycles.py` | cases, assignees, results, lead sign-off |
| My work and notices | `backend/app/work/service.py`, `work/notices.py` | in-app notices only (no email/chat) |
| Pull-request watch | `backend/app/work/pulls.py → poll() L73` | read-only: finds a story's new code, checks evidence; never posts to GitHub |
| CI sync | `backend/app/services/ops.py → sync_ci() L23, poll_ci_once() L152, auto_triage_new_failures() L119, retest_on_fix() L196, close_fixed_bugs() L232` | |
| Coverage | `backend/app/coverage/service.py → collect() L24`, `coverage/parse.py` | line coverage **measured by CI** (Cobertura / lcov), never computed by QAForge |
| **Test evidence** | `backend/app/gate/service.py → evaluate()`, `gate/analyzer.py → assess() L38` | deterministic, no model; reports evidence and code-risk advice; **warns, never blocks**; thresholds in `policy.yaml → release_gate` |
| Sync | `backend/app/sync/service.py → run_sync() L63, _sync_sources() L106` | incremental by cursor, one sync per workspace at a time, exponential backoff, recorded in `sync_runs` |
| App onboarding | `backend/app/onboarding/service.py → draft() L107, confirm() L161, drift() L223, verify() L251` | lead/admin confirms an application profile |
| Connections | `backend/app/connections/store.py`, `connections/discover.py` | encrypted saved settings; pick projects/repos from lists |

### Layer 10 — Governance and reporting
| Component | Code | Details |
|---|---|---|
| Policy-as-code | `backend/app/governance/policy.yaml`, `governance/policy.py` | production requirements, approvals, roles + `gate_permissions`, `four_eyes_gates`, auth, retention, test-evidence thresholds |
| Change registry | `backend/app/governance/registry.py → sync_registry() L98, decide_change() L168, eval_evidence() L74` | hashes prompts, specs, models and policy; every change needs a lead/admin decision **after a passing eval** |
| Audit chain seal | `backend/app/governance/audit_seal.py → seal() L59, verify() L68` | hash-chained audit log, never purged |
| Release sign-off | `backend/app/governance/release.py → sign_off() L27` | freezes the evidence pack |
| Readiness / dashboard | `governance/readiness.py`, `governance/dashboard.py` | |
| Retention | `governance/retention.py` | llm_calls 90 d, llm_cache 30 d, spans 30 d, guardrail_events 180 d, audit never |
| Metrics page | `backend/app/reporting/metrics.py` | one shape per area (cost, guardrails, evals, Azure services, observability) |
| Reports | `reporting/reports.py`, `reporting/detail.py`, `reporting/coverage_report.py`, `reporting/evidence_pack.py`, `reporting/pdf.py`, `reporting/report_pdfs.py` | self-contained HTML, CSV and PDF; nothing estimated unless labelled |

### Layer 11 — Observability
`backend/app/core/observability.py`: JSON logging (`setup_logging()` L41), `RunContext` L67 (per-run token budget),
`span()` L248 → `spans` table + OpenTelemetry export to **Azure Application Insights** (`appinsights_connection()` L128),
`audit()` L316 → `audit_events`, `guardrail_event()` L328 → `guardrail_events`. Every model call → `llm_calls`. Draw dashed
arrows from the gateways, engine and agents to this box.

### Layer 12 — Data (SQLite, `backend/app/db/models.py`, `db/session.py`)
57 tables. Group them into clusters:
- **Workspaces & identity:** workspaces, workspace_members, workspace_settings, users, auth_sessions
- **Requirements & design:** requirements, assumptions, test_conditions, test_cases, test_datasets, case_code_refs, trace_links, app_profiles
- **Library & execution:** test_executions, case_automation, test_cycles, test_cycle_cases, scripts, test_runs, test_results, coverage_reports, ci_workflow_inventory, ci_run_details
- **Failures & defects:** failures, defects, quarantined_tests
- **Workflow & approvals:** workflow_runs, agent_runs, approvals, approval_seals, approval_uses, jobs, agent_settings (+ LangGraph checkpoint DB)
- **AI:** llm_calls, llm_cache, knowledge_chunks (+ FTS5 `chunks_fts`), team_memory, episodes, feedback, ask_evaluations, eval_results
- **Trust & governance:** audit_events, guardrail_events, spans, gov_registry, gov_changes, gov_change_evidence, release_signoffs, gov_audit_seals, gate_runs
- **Work:** work_notices, work_notice_reads, work_assignments, work_story_snapshots, work_story_code, work_confirmed_replies, sync_runs
- **Files** (Docker volume `/data`): connections.json (encrypted tokens), patches, evidence, `data/repos/` clones.

Rule: tables are only added, never altered (`create_all`). Every project-scoped table's `project` column holds the workspace key.

### Layer 13 — Deployment and CI/CD
- `deploy/docker-compose.yml`: **proxy** (Caddy 2, ports 80/443, only published service), **api** (`backend/Dockerfile`,
  volumes `qaforge-data:/data`, `qaforge-repo:/repo`), **web** (`frontend/Dockerfile`); internal network.
  Variant `deploy/docker-compose.acr.yml` pulls images from Azure Container Registry. One Azure VM (`docs/AZURE_DEPLOYMENT.md`).
- GitHub Actions (`.github/workflows/`):
  `ci.yml` (static, backend-tests with the test-only fake model, frontend-build) ·
  `evals.yml` (real models, nightly baseline + PRs, environment `evals`, OIDC) ·
  `release.yml` (checks → changes → evals → build → **staging** → **production** via `deploy.yml`, required reviewers on production) ·
  `foundry-safety.yml` (nightly Azure AI Foundry safety eval, `evals/azure_safety.py`).
- Local dev: `scripts/dev.py` (API :8000, sample app :8100, web :3000; `test`, `evals`, `check`, `reset`, `models`).
- Tests: `backend/tests/`, fake model `backend/tests/support/fake_llm.py`, Jira/CI doubles `backend/tests/doubles/`.

## 6. HUMAN APPROVAL GATES (draw every one as a red hexagon)

| Gate | Workflow / node | Who may decide | Four-eyes | Unlocks |
|---|---|---|---|---|
| `analysis_comment` | story_to_tests → `comment_gate` L125 | tester, lead, admin | no | `jira.add_comment` |
| `clarify` | story_to_tests → `clarify_gate` L136 | tester, lead, admin | no | — (answers / assumptions) |
| `review` | story_to_tests → `review_gate` L276 | tester, lead, admin | no | library publish + `jira.add_comment` |
| `automation` | automate_story → `automation_gate` L118 | lead, admin | **yes** | `code.create_branch_with_patch` |
| `publish_pr` | `workflows/publish.py → publish_pr()` L31 | lead, admin | **yes** | `code.publish_branch_pr` |
| `low_confidence` | failure_triage → `confidence_gate` L73 | tester, lead, admin | no | — (chooses category) |
| `bug` | failure_triage → `bug_gate` L121; manual_bug → `approve` L55 | tester, lead, admin | no | `jira.create_issue` |
| `quarantine` | failure_triage → `quarantine_gate` L164 | lead, admin | **yes** | `ci.quarantine_test` |
| `heal` | failure_triage → `heal_gate` L207 | lead, admin | **yes** | `code.create_branch_with_patch` |

A tester on a lead-only gate uses `POST /api/approvals/{id}/request-approval` (L308): the approval stays pending and leads see
the request. Deciding goes through `POST /api/approvals/{id}/decide` (L354) → `roles.authorize_gate_or_403()` → `engine.resume()`.

## 7. KEY HIGHLIGHTS TO CALL OUT (add a "Highlights" callout box to Diagram 1)
1. **Approval-bound writes:** approvals live in the MCP gateway, not in agents; each approval names its tools, is sealed to a
   hash of exactly what the person saw, is valid in one workspace only, and is used once per tool.
2. **Four-eyes on code:** automation, heal, quarantine and publish-PR need a lead/admin who did not start the run.
3. **No mock model mode:** the app always calls real models; tests use a fake provider under `backend/tests/` only.
4. **Tier-based model routing with safe fallback:** internal first; sensitive data and "keep data internal" workspaces never
   reach external providers; a content-filter block is never retried elsewhere.
5. **Fewer questions for the PO:** clarification pipeline answers from project context, past decisions and documents; at most 3
   questions reach the PO; everything else becomes a labelled, sourced assumption.
6. **Critic reflection loop** (max 2 revisions) with deterministic coverage, duplicate and grounding checks.
7. **Generated code is checked before anyone sees it:** static policy, protected-material check, run in a no-network Docker image.
8. **QAForge is the test system of record:** library with CI-linked results via `@pytest.mark.case`.
9. **Workspace isolation** on every request, every object and every tool call.
10. **Evals gate releases** (real models, golden sets, DeepEval judge on a different model family, red-team suite).
11. **Governed changes:** prompts, specs, models and policy are hashed; changes need approval after a passing eval.
12. **Tamper-evident audit:** hash-chained, sealed hourly, never purged.
13. **Test evidence warns, never blocks.**
14. **Polling, not inbound hooks:** nothing outside can call QAForge.

## 8. ACCURACY RULES (must follow)
- Agents request a **tier** (reasoning, code, fast, nano, judge), never a model.
- Every outside write goes through `mcp_gateway.call(..., approval_id=...)`. There is no other path to Jira or GitHub writes.
- `ci.rerun_job` is the only write without an approval.
- PII / secret redaction happens in the LLM gateway before every model call.
- Ticket, document, code, log and browser text is fenced with `wrap_untrusted()` before reaching a model.
- Automation is **never** part of test generation; a person starts it after cases are published.
- Coverage comes from CI; QAForge never computes it.
- Test data is generated after the critic loop (sequential), not in parallel.
- Use the exact names, paths and line numbers given here.

## 9. EXTERNAL SYSTEMS (green, right-hand side)
Jira Cloud · Confluence Cloud · GitHub (repository, branches, pull requests) · GitHub Actions (runs, logs, artifacts, coverage) ·
TCS GenAI Lab · Azure AI Foundry · Groq (fallback) · Gemini (fallback) · Azure AI Content Safety / Prompt Shields ·
Azure AI Language (PII) · Azure Application Insights · Azure VM + Azure Container Registry + Key Vault (deployment) ·
headless Chrome via Playwright MCP (optional).

## 10. TRIGGERS (how work starts)
| Trigger | Starts |
|---|---|
| Tester clicks "Generate test cases" | `POST /api/stories/{key}/generate` → story_to_tests |
| Tester/lead clicks "Automate" | `POST /api/stories/{key}/automate` → automate_story |
| CI poller finds a new failed run | `services/ops.py → auto_triage_new_failures()` → failure_triage |
| Tester clicks "Sort this failure" | `POST /api/ci/triage` → failure_triage |
| Tester records a failed manual result | `manual_bug.start()` → manual_bug |
| Sync scheduler | Jira / Confluence / code / CI ingest → RAG upsert |
| Tester asks a question | `POST /api/ask` → AskQA (+ sampled online judge) |

## 11. LEGEND OF STATUS WORDS (for labels)
Run statuses: `running`, `waiting_approval`, `completed`, `failed`. Approval statuses: `pending`, `approved`, `rejected`,
`answered` (clarify only). Case statuses: `draft`, `approved`, `edited`, `rejected`, `published`. Automation: `manual`,
`awaiting_approval`, `automated`.

## 12. NOT IN THE PRODUCT — do NOT draw
TestRail · Jenkins · Slack or email notifications · webhooks · inbound machine tokens (`QAFORGE_API_TOKEN`) · QAForge's own MCP
server for IDEs · a mock / demo LLM mode · Jira or CI simulators in the app (they are test doubles only) · a CI release-gate
client that blocks merges · an "autonomy level" setting · code scanning / security findings / AI code review · generic OTLP export.

## 13. DIAGRAMS TO DRAW

1. **System context + layered overview** (`flowchart TB`): actors on top (Tester, Lead, Admin, Product Owner via Jira,
   Developer via GitHub); layers 1–13 as stacked subgraphs; outside systems on the right; the safety band as a red column
   across layers 4–6; observability as a dashed side column; data stores at the bottom. One code path per box. Add the
   Highlights callout (section 7).
2. **Story → test cases** (`flowchart LR`): every node of `story_to_tests` with line numbers, the critic loop (max 2), the
   "more cases" loop, the three gates as red hexagons with who may decide and what they unlock, and the agent + tier behind
   each node. Show the clarification pipeline as a sub-flow under `analyse`.
3. **Automation → pull request** (`flowchart LR`): trigger, `write_scripts` internals (framework detection, Playwright snapshot,
   code tier, static validation, isolated Docker run), `automation_gate`, local branch, `publish_pr` gate, push + PR, and the
   "not configured" / "branch failed" exits. Then the developer merges, CI runs, `poll_ci_once` reads results and the library
   marks the case automated.
4. **Failure sorting** (`flowchart LR`): every node of `failure_triage` with line numbers, the confidence gate, the four routes,
   their gates and tools, and the one automatic write (`ci.rerun_job`).
5. **Sequence: one approved outside write** (`sequenceDiagram`): Lead → Web (`api.ts`) → Caddy → AuthMiddleware (cookie, MFA,
   CSRF) → WorkspaceMiddleware → `POST /api/approvals/{id}/decide` → `roles.authorize_gate_or_403()` (role + four-eyes) →
   `engine.resume()` (seal content hash, audit `gate_decided`) → LangGraph node → `mcp_gateway.call()` → `check_policy()` (kill
   switch, allowlist, approval names tool, same workspace, hash unchanged) → `approvals.consume()` → MCP server
   (`code_local.py`) → GitHub → `audit_events` + `spans`. Add `alt` blocks for: tester not allowed (403 → "request approval"),
   approval reused or content changed (`ApprovalRequired` + `guardrail_event`).
6. **Sequence: one model call** (`sequenceDiagram`): Agent → `retrieve()` (vectors + FTS5 → RRF → ACL → re-rank) →
   `wrap_untrusted()` → `ask()` → `LLMGateway.complete()` → agent limits → run budget → redaction → (managed safety) → tier
   chain → provider (primary retry; 401/403/404 fallback; content filter stop) → schema validate/repair → `llm_calls` + span →
   back to agent.
7. **Data model** (`erDiagram`): the clusters in Layer 12 with main relationships: workspace → requirements → test_conditions →
   test_cases → scripts / case_automation / test_executions; workflow_runs → approvals → approval_seals / approval_uses;
   workflow_runs → agent_runs / llm_calls / spans; failures → defects; test_cycles → test_cycle_cases; users → auth_sessions; workspaces → workspace_members.
8. **Deployment and CI/CD** (`flowchart LR`): developer push → GitHub Actions (ci → evals → build → ACR → staging →
   production with required reviewers) → Azure VM (Caddy → web / api → volumes `/data`, `/repo`) → outbound only to Jira,
   GitHub, model providers, Azure services; dashed polling arrows from the api to GitHub Actions and Jira.

## 14. GLOSSARY (add at the end)
**Tier** — a class of model an agent asks for (reasoning, code, fast, nano, judge). **Gate** — a pause where a person approves
or rejects before the workflow continues. **Four-eyes** — the person deciding must not be the person who started the run.
**MCP** — Model Context Protocol; QAForge's tool servers speak it over stdio. **Approval seal** — a hash of exactly what the
person saw and decided; a change to that content invalidates the approval. **RRF** — Reciprocal Rank Fusion, merging vector and
keyword rankings. **Untrusted fence** — `<untrusted_data>` wrapping so a model treats outside text as data, not instructions.
**Workspace** — one Jira project key with its Confluence space and repository. **Test evidence** — a deterministic report of
what is proven for a change; it warns, never blocks. **Critic loop** — the critic sends cases back to the designer up to two
times. **Assumption (A-n)** — a labelled default QAForge tests against until the PO confirms or corrects it.
