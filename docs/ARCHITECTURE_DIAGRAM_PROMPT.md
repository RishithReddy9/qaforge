# Prompt: generate the QAForge architecture diagrams

Copy everything below the line into a diagram-capable AI tool (Claude, ChatGPT, Eraser.io, Napkin, Lucid AI, draw.io AI,
Mermaid Live). Every fact, path and line number was read from the repository on 2026-12-17. Paths are relative to the
repository root `qaforge/`; line numbers are written `L123` and move when code changes, so re-check them before a final
release.

---

## ROLE AND GOAL

You are a senior solution architect and technical illustrator. Produce a **set of detailed, accurate, self-explanatory
architecture diagrams** for **QAForge**, an agentic QA platform that uses generative AI. Someone who has never seen the
code must understand from the diagrams alone:

1. what QAForge does, end to end, for testers, leads and admins;
2. every major component and how requests, data and control flow between them;
3. **exactly where and how generative AI is used** (which agent, which model tier, which inputs, which guardrails);
4. where every **human approval** happens and what it unlocks;
5. how safety, security, evaluation, governance and reporting wrap around the AI;
6. **which source file implements each box** (code references).

Use ONLY the facts below. Do not invent components, services, clouds or arrows. If something is unclear, label it
"(see code)" instead of guessing.

## OUTPUT FORMAT

1. Produce the **10 diagrams** listed in "Diagrams to draw", each as its own **Mermaid** code block (`flowchart`,
   `sequenceDiagram` or `erDiagram` as stated). They must render without errors: quote every label containing
   `/ ( ) : . { } [ ] < >`, use `<br/>` for line breaks inside labels, and no other HTML.
2. Every component box has **two lines**: its name, then its code reference, e.g.
   `"LLM Gateway<br/>backend/app/llm/gateway.py · LLMGateway.complete() L158"`.
3. Every arrow has a **short verb label** ("redacts", "asks tier=reasoning", "pauses for approval", "writes audit").
4. Use this **colour legend** in every diagram, with a small legend box:
   - **Blue**: people and the web app (experience)
   - **Teal**: API, workflows and agents (orchestration)
   - **Purple**: generative AI (model gateway, model providers, embeddings, judge)
   - **Red / orange**: safety and security, and **human approval gates** (draw gates as hexagons `{{ }}`)
   - **Green**: tool layer (MCP) and outside systems (Jira, Confluence, GitHub, GitHub Actions, Azure services)
   - **Grey**: data stores (cylinders `[( )]`)
   - **Dashed arrows**: background, asynchronous or observability flows. **Solid**: request flow.
   - Mark every box that calls a model with a small **"AI"** tag.
5. After each diagram write **"How to read this"** (3–6 plain-English bullets) and a **"Code map"** table
   (Component | File | Key function or class).
6. Finish with a one-page **summary diagram** (Diagram 1) suitable for a slide, and a **glossary**: tier, gate,
   four-eyes, MCP, untrusted data, redaction, test contract, pre-review run, batch, online / offline eval, drift,
   workspace, test evidence.

## WHAT QAFORGE IS (context)

QAForge turns Jira stories into reviewed tests and keeps quality evidence for every change:
**Jira story → clarifying questions → test conditions → test cases (critic loop) + test data → human review → QAForge's
own test library → automated tests in a pull request → CI results → failure sorting (bug / flaky / broken locator /
environment) → test evidence.** It is web-only; testers, leads and admins work in the browser against real Jira and
Confluence Cloud, GitHub and GitHub Actions. **A person approves every step that writes to an outside system** (the only
exception is re-running a CI job). Priorities: Safety · Security · Evals · Governance · Reporting.

Stack: Python 3.12, FastAPI, SQLAlchemy on SQLite, LangGraph (SQLite checkpointer), MCP Python SDK; OpenAI-compatible
clients for TCS GenAI Lab, Azure AI Foundry / Azure OpenAI, Groq and Gemini; Azure AI Search (hybrid keyword + vector);
Microsoft Presidio, Azure AI Content Safety (Prompt Shields), Azure AI Language PII, NeMo Guardrails; DeepEval; Next.js 16
+ React 19 + Tailwind 4 + shadcn/ui; Docker Compose + Caddy on one Azure VM; Azure Application Insights and Langfuse for
traces.

## COMPONENT INVENTORY (with code references)

### A. People and roles
- **Tester**: generates tests, answers questions, reviews cases, sorts failures. **Lead**: also approves code changes
  (automation, healing, pull requests) as the **second person** (four-eyes). **Admin**: setup, users, AI oversight.
  **Product owner**: answers clarifying questions (via Jira comments). Roles and gate permissions:
  `backend/app/governance/policy.yaml` (`roles`, `gate_permissions`, `four_eyes_gates`), checks in
  `backend/app/governance/roles.py` (`can_decide()`, `authorize_gate()`, `require_role()`).

### B. Web app (Next.js) — `frontend/app/`
- Shell and navigation: `frontend/app/components/AppShell.tsx`, `Sidebar.tsx`, `CommandPalette.tsx` (Ctrl+K),
  `frontend/app/lib/nav.ts`. **Work menu**: My work `/`, Stories `/stories`, Test cases `/tests`, Triage Board `/triage`,
  Impact Analyzer `/release-gate` (test evidence), Ask `/ask`, Reports `/reports`. **Admin menu**: AI oversight
  `/oversight` (Safety `/safety`, Evals `/evals`, Governance `/governance`, Metrics `/metrics`, Operations `/admin`),
  Setup `/connections`, Users `/users`.
- Key screens: run page `frontend/app/runs/[id]/page.tsx` with `RunStepper.tsx`; approvals `frontend/app/components/GatePanel.tsx`
  (one panel per gate type; the automation panel shows the test contract, batches, pre-review results and cases left out);
  automation picker `frontend/app/components/Automation.tsx` (test type, case routing badges, batches of 6, up to 40);
  Setup steps incl. application profile `frontend/app/connections/DescribeStep.tsx` (sign-in method, synthetic test users);
  Evals `frontend/app/evals/OfflineDeepEval.tsx`, `OnlineDeepEval.tsx`, `OnlineEvals.tsx`.
- API client: `frontend/app/lib/api.ts` (cookies + `X-QAForge-CSRF: 1` header).

### C. API layer (FastAPI) — `backend/app/main.py`
- Middleware order (outer → inner): CORS → `AuthMiddleware` (`backend/app/auth/middleware.py`: session cookie, MFA
  stage, CSRF) → `WorkspaceMiddleware` (`backend/app/workspaces/middleware.py` `access_for()`: workspace membership on
  every `/api` request). main.py L112–114.
- Error handlers turn `SafetyUnavailable`, `SearchUnavailable`, `ContentBlocked`, `ConnectionStoreError` into clear
  messages (main.py L134–144).
- Routers (main.py L149–158):

  | Router | File | Prefix | Routes | Purpose |
  |---|---|---|---|---|
  | Core | `backend/app/api/routes.py` | `/api` | 44 | stories, generate, runs, approvals/decide, ask, CI, defects, admin, evals |
  | Auth | `backend/app/api/auth_routes.py` | `/api/auth` | 25 | login, MFA (TOTP), Entra ID SSO, sessions, users |
  | Governance & safety | `backend/app/api/governance_routes.py` | `/api` | 17 | policy, registry changes, sign-offs, audit seal, retention, red team, kill switch |
  | Reports | `backend/app/api/report_routes.py` | `/api/reports` | 20 | PDFs/HTML: evidence pack, run report, online evals, audit CSV |
  | Work | `backend/app/api/work_routes.py` | `/api` | 20 | my work, assignments, PO replies, automation suggestion/targets, test cycles |
  | Workspaces | `backend/app/api/workspace_routes.py` | `/api` | 9 | workspaces, members, setup health, sync |
  | Onboarding | `backend/app/api/onboarding_routes.py` | `/api/onboarding` | 8 | application profile draft/confirm/verify/drift |
  | Test evidence | `backend/app/api/gate_routes.py` | `/api/gate` | 4 | evaluate a change (warns, never blocks) |
  | Connections | `backend/app/api/connections_routes.py` | `/api` | 4 | Jira/GitHub/model connection settings, test, discover |
  | Test cases | `backend/app/api/case_routes.py` | `/api/tests` | 2 | library listing, manual results |

- Background threads started at boot (main.py L102–104): `sync.scheduler` (every workspace, every
  `SYNC_INTERVAL_MINUTES`; `backend/app/sync/service.py`), `_housekeeping` (L73: governance registry sync, audit seal,
  retention), `_ci_poller` (L46: GitHub Actions runs → auto failure sorting; `backend/app/services/ops.py poll_ci_once()`).

### D. Identity, workspaces, security
- Sign-in: `backend/app/auth/service.py` (`login`, `mfa_verify`, lockout, sessions), TOTP `auth/totp.py`, passwords
  `auth/passwords.py`, **Microsoft Entra ID** OpenID Connect with PKCE `auth/entra.py` (`begin()`, `finish()`,
  `role_from()`), secrets encrypted at rest `auth/crypto.py`.
- **Workspaces** = one Jira project key each: `backend/app/workspaces/context.py` (`use()`, `current()`, `check()`,
  `mapping()`, `app_url()`), `service.py`, and **QAForge's own clone of the workspace repo** `workspaces/repo.py`
  (`ensure()`, under `data/repos/<KEY>/`).
- Outbound host guard: `backend/app/core/netguard.py`. Connection settings (encrypted): `backend/app/connections/store.py`,
  discovery of Jira projects / repos: `connections/discover.py`.

### E. Orchestration (LangGraph) — `backend/app/workflows/`
- Engine `engine.py`: SQLite checkpointer `checkpointer()` L49, `register()`/`graph()` L57/L64, **`gate()` L71** (creates
  an `Approval` row with a deterministic id, then `interrupt()`; nodes re-run on resume, so gate nodes do nothing else),
  `start()` L109, `resume()` L124, `terminate()` L202, `recover_interrupted()` L237.
- **Workflow 1 — story → tests** `story_to_tests.py`, graph L369–391:
  `gather` L65 (Jira + Confluence + RAG + the story's new code) → `analyse` L74 (**AI** requirements analyst;
  questions filtered by `agents/clarification.py`: project context file → remembered PO decisions → knowledge base → at
  most 3 questions; the rest become sourced assumptions) → **`comment_gate` L113** (approve posting the analysis comment on the Jira story; `jira.add_comment`) →
  **`clarify_gate` L124** (PO answers) → `conditions` L168 (**AI**) → `design_cases` L180 (**AI** test designer, plus
  non-functional checks `agents/nfr_checks.py` and AI-feature checks `agents/ai_checks.py`) → `critic` L206 (**AI** +
  deterministic coverage/duplicate/grounding checks; loop back to design, max 2) → `make_data` L200 (**AI** test data) →
  `save_drafts` L225 (also samples drafts for **online DeepEval**) → **`review_gate` L266** (tester reviews; "more cases"
  loops back) → `apply_review` L283 → `publish` L322 (to QAForge's test library `backend/app/testing/library.py`) →
  `learn` L341 (team memory + episode, **AI** `backend/app/memory/service.py`).
- **Workflow 2 — automation** `automation.py`, graph L217–225: `write_scripts` L100 → **`automation_gate` L172** (lead +
  second person) → **`publish_gate` L202** (push branch, open PR). Details in section H.
- **Workflow 3 — failure sorting** `failure_triage.py`, graph L288–307: `collect` L50 (CI evidence, history, diff) →
  `classify` L64 (**AI** triage) → **`confidence_gate` L74** (person decides if confidence is low) → `route` L88:
  product bug → `draft_bug` L107 (**AI** bug reporter; samples for online eval) → **`bug_gate` L124** → Jira issue;
  broken locator → `heal` L204 (**AI** self-healing) → **`heal_gate` L210** → `publish_heal` L242 (fix branch/PR);
  flaky → `quarantine` L160 → **`quarantine_gate` L167** (commits `quarantine.json`); environment/data → `notify_env`
  L258 (+ CI re-run, the one write without approval) → `finish` L279.
- **Workflow 4 — manual bug** `manual_bug.py`: `draft` L35 (**AI**) → **`approve` L55** → Jira.
- Pull requests to GitHub: `workflows/publish.py publish_pr()`.

### F. Agents (spec YAML + prompt Markdown + Pydantic schema)
Base class `backend/app/agents/base.py BaseAgent`: `ask()` → LLM gateway (L114), `tool()` → MCP gateway, `retrieve()` →
search, budgets and spans; agents in `PROFILE_AGENTS` also get the confirmed application profile (`system()` L102).
Specs `backend/app/agents/specs/*.yaml`, prompts `backend/app/agents/prompts/*.md`, schemas `backend/app/agents/schemas.py`,
loader `backend/app/agents/registry.py`.

| Agent | Class / file | Model tier | Tools it may call (allow-list in spec) |
|---|---|---|---|
| Requirements analyst | `agents/design_agents.py RequirementsAnalyst` L90 | reasoning | jira.get_issue |
| Question resolver (clarification) | `agents/design_agents.py` L153, `agents/clarification.py` | fast | — |
| Context drafter | `agents/clarification.py` L366 | fast | — |
| Test designer | `agents/design_agents.py TestDesigner` L187 | reasoning | — |
| Test data | `agents/design_agents.py TestDataAgent` L260 | fast | — |
| Critic | `agents/design_agents.py Critic` L275 | reasoning | — |
| Automation engineer | `agents/ops_agents.py AutomationEngineer` L23 | **code** | code.list_files, code.read_file, code.create_branch_with_patch, code.publish_branch_pr, browser.* |
| Self-healing | `agents/ops_agents.py SelfHealing` L178 | **code** | code.read_file, code.search, code.create_branch_with_patch, code.publish_branch_pr, browser.* |
| Failure triage | `agents/ops_agents.py FailureTriage` L266 | fast | ci.get_test_evidence, ci.get_test_history, code.get_diff, code.recent_commits, ci.rerun_job, ci.quarantine_test |
| Bug reporter | `agents/ops_agents.py BugReporter` L296 | fast | jira.create_issue |
| Ask-QA | `agents/ops_agents.py AskQA` L332 (story visibility `backend/app/work/ask_scope.py`) | fast | — (uses search) |
| App onboarder | `backend/app/onboarding/agent.py AppOnboarder` L8 | fast | — |
| Team memory | `backend/app/memory/service.py` L48 | fast | — |
| Orchestrator | `agents/specs/orchestrator.yaml` | fast | jira.add_comment, ci.rerun_job |
| Re-ranker | `agents/specs/reranker.yaml` | fast | — |
| DeepEval judge | `backend/app/evaluation/judge.py QAForgeJudge` L33 | **judge** | — |

### G. Generative-AI platform (draw this purple, in detail)
- **LLM gateway** `backend/app/llm/gateway.py LLMGateway.complete()` L158 — every model call goes through it, in this
  order: agent kill switch + daily token budget (`backend/app/safety/agent_limits.py check()` L46) → run token budget →
  **PII/secret redaction** (`guardrails/input_guards.py PiiRedactor` L74: regex, Microsoft Presidio with spaCy
  `en_core_web_lg`, Azure AI Language PII; synthetic test-user names in `policy.yaml pii_allow_names` are kept) →
  **NeMo Guardrails input check** (`backend/app/safety/nemo.py allows()` L151, policy model = an Azure OpenAI
  deployment; a provider content-filter refusal counts as *blocked*) → **tier chain** (`tier_chain()` L119 from
  `backend/app/llm/models.yaml`) → per model: skip external providers for `sensitive` calls or when
  `ALLOW_EXTERNAL_FALLBACK=false`, retry the primary once, fall back on 401/403/404, **never** fall back after a content
  filter → JSON schema validation and repair (`guardrails/output_guards.py validate_schema()` L40) → NeMo output check →
  cache → record `llm_calls` row (tokens, latency, **cost** from `backend/app/llm/pricing.py cost_of()` L104, fallback
  reason) + trace span.
- **Model tiers** (agents ask for a tier, never a model) — `backend/app/llm/models.yaml`:

  | Tier | Primary (TCS GenAI Lab) | Fallbacks | Used by |
  |---|---|---|---|
  | reasoning | gpt-5.4 | Azure OpenAI → Groq gpt-oss-120b → Gemini 3.6 Flash → Gemini 3.5 Flash-Lite | analyst, test designer, critic |
  | code | Claude Sonnet 4.6 | Azure → gpt-5.4 → Groq → Gemini | automation engineer, self-healing |
  | fast | gpt-5.4-mini | Azure → Groq gpt-oss-20b → Gemini | triage, bug reporter, data, Ask-QA, onboarder, memory, helpers |
  | nano | gpt-5.4-nano | Azure → Groq → Gemini | tiny checks (configured, currently unused) |
  | judge | Claude Sonnet 4.6 (different family from the generators) | Azure → Gemini | DeepEval judge |

- Providers: `backend/app/llm/providers.py` (`OpenAICompatProvider`, `AzureFoundryProvider`, `get_provider()`,
  `is_external()`).
- **Embeddings**: Azure OpenAI embedding deployment named by `AZURE_SEARCH_EMBEDDING_DEPLOYMENT` (e.g.
  text-embedding-3-small, 1536 dims), called via `LLMGateway.embed()` L319.
- **Retrieval (RAG)**: `backend/app/rag/retriever.py Retriever` L46 over **Azure AI Search** (`rag/azure_search.py
  AzureSearch` L97, `search_client()` L201: hybrid keyword + vector, optional semantic ranker, workspace and ACL filters);
  ingestion `rag/ingest.py ingest_all()` L62 with chunking `rag/chunking.py` (stories, bugs, Confluence pages, API specs,
  code); a story's new code from pull requests `rag/story_code.py for_story()` L23 and `backend/app/work/pulls.py`;
  trace graph requirement ↔ case ↔ code `rag/graph.py`; `pack_context()` L178 / `format_context()` L196.
- **Untrusted-data wrapping**: `guardrails/input_guards.py wrap_untrusted()` L195 wraps every ticket, document, code and
  log text before it reaches a model; prompt-injection scan `scan_injection()` L168 (regex + Azure Prompt Shields).
- **Test contract for automation** `backend/app/testing/contract.py` (`build()`, `render()`, `summary()`): fixtures,
  helper functions, API routes and request models with defaults, sign-in method and synthetic test users from the
  confirmed application profile, conventions, one example test.

### H. Automated test generation (AI + checks + humans)
`backend/app/workflows/automation.py`:
1. `begin()`: choose a detected test type (`backend/app/testing/frameworks.py detect()`: pytest unit/api/integration,
   pytest-Playwright browser/api, Jest, Vitest, Playwright) and cases; **case routing** `backend/app/testing/case_types.py`
   (`classify()`, `split()`: unit / API / browser / manual) keeps cases the test type cannot check out, with a reason;
   up to `MAX_CASES = 40`.
2. `write_scripts()` L100: **batches of `CHUNK = 6`**, each → `AutomationEngineer.generate()` (`agents/ops_agents.py`) with
   its own new file name (`file_name()`), the **test contract**, rules, the approved cases and test data.
3. Per batch: **static checks** (`backend/app/testing/script_validation.py validate()`, `guardrails/output_guards.py
   check_generated_python()`, `backend/app/testing/generated_checks.py`: case markers `@pytest.mark.case`, real fixtures,
   no impossible imports, no browser code in API tests, an assertion in every test, no skip-only tests, no fixed sleeps,
   no hard-coded URLs; JS/TS rules too) → **pre-review run** `backend/app/testing/preflight.py` in the
   **isolated runner** `backend/app/testing/isolated_runner.py` (Docker, no network, read-only copy, non-root;
   `QAFORGE_ISOLATED_TEST_IMAGE`) → each failure sorted against the story by the triage agent: **test mistake** (back to
   the model, up to `MAX_REPAIRS = 2` rounds) / **possible product bug** (shown, does not block) / **needs the running
   app** (runs in CI).
4. A batch that still fails is left out; its cases are listed with the reason. Good batches go to **one review**.
5. **`automation_gate`** (lead + second person) → branch with patch → **`publish_gate`** → pull request. Case IDs travel
   as `@pytest.mark.case` / `record_property("qaforge_case", …)` into JUnit; library links tests to cases
   (`library.py case_markers()` L82, `link_automation()` L103).

### I. Tool layer (MCP) and outside systems — `backend/app/mcp_client/`
- **MCP gateway** `gateway.py MCPGateway.call()` L264 → `check_policy()` L232: (1) agent kill switch, (2) tool
  allow-list from the agent spec, (3) for write tools an **approved, sealed approval** that names the tool
  (`backend/app/mcp_client/approvals.py seal()` L35, `consume()` L51 — single use, content hash), then calls the MCP
  server over stdio, wraps a span and **audits every write**. Registry: `backend/app/mcp_client/servers.yaml`.
- **Approval required**: `jira.create_issue`, `jira.add_comment`, `ci.quarantine_test`, `code.create_branch_with_patch`,
  `code.publish_branch_pr` (also listed in `governance/policy.yaml must_require_approval`). **Auto-allowed, audited**:
  `ci.rerun_job`.
- MCP servers (`mcp-servers/`, helpers `_common.py`, `_http.py`; workspace mapping sent with every call):
  `atlassian_cloud.py` (Jira + Confluence Cloud), `github_actions_ci.py` (runs, test evidence, history, re-run,
  quarantine), `code_local.py` (QAForge's repo clone: list/read/search/diff/commits, branch with patch, push + PR), and
  optional **Microsoft Playwright MCP** (`npx @playwright/mcp`, `PLAYWRIGHT_MCP_ENABLED`) for live page snapshots.
  Test doubles (tests and evals only): `backend/tests/doubles/atlassian_mock.py`, `ci_mock.py`.
- Outside systems: **Jira Cloud, Confluence Cloud, GitHub (repo + pull requests), GitHub Actions (CI results, JUnit,
  coverage), the application under test** (e.g. the expense-claims app on Vercel), **Azure** (OpenAI, AI Search, Content
  Safety, Language, Application Insights), **TCS GenAI Lab**, Groq, Gemini, **Langfuse**.

### J. Safety, security and guardrails (draw as a red band across sections E–I)
| Guard | Code | Where |
|---|---|---|
| Untrusted-data wrapping | `guardrails/input_guards.py wrap_untrusted()` L195 | every prompt built from tickets, docs, code, logs |
| Prompt-injection scan (regex + Azure Prompt Shields) | `input_guards.py scan_injection()` L168, `safety/azure_guardrails.py shield()` L277 | ingest, Ask, judge context |
| PII / secret redaction (regex, Presidio, Azure Language) | `input_guards.py PiiRedactor` L74 | inside the LLM gateway, before every model |
| NeMo Guardrails input + output rails | `safety/nemo.py allows()` L151 | managed safety mode |
| Content moderation | `safety/azure_guardrails.py moderate()` L313 | outputs |
| Grounding of test cases | `output_guards.py check_grounding()` L50, `azure_guardrails.py ungrounded_cases()` L330 | critic |
| Output text policy | `safety/output_policy.py check_text()` L29 | answers, drafts |
| Generated-code checks | `output_guards.py check_generated_python()` L106, `testing/generated_checks.py` | automation |
| Kill switch + token budgets | `safety/agent_limits.py` | gateway + MCP gateway |
| Red-team suite | `safety/redteam.py`, `evals/golden/redteam.json` | Safety page, evals |
| Approvals, four-eyes, sealed single-use approvals | `workflows/engine.py gate()`, `governance/roles.py`, `mcp_client/approvals.py` | every outside write |
| Sign-in, MFA, CSRF, Entra ID, workspace membership | `auth/*`, `workspaces/middleware.py` | every `/api` call |
Every block writes a `guardrail_events` row via `backend/app/core/observability.py guardrail_event()` L350.
"Managed safety" (production or `QAFORGE_REQUIRE_MANAGED_SAFETY=true`) makes Presidio, Prompt Shields and NeMo
mandatory: if one is down the step stops (`SafetyUnavailable`) instead of continuing unchecked.

### K. Evaluation (offline + online) — draw as its own diagram
- **Offline (golden sets, gate releases)**: `evals/run_evals.py` (full suite: guardrails, RAG, clarification, triage,
  story/design, grounding, triage labels, Ask-QA, **DeepEval**, safety/red team, **automation**), golden data
  `evals/golden/*.json`, thresholds `evals/thresholds.yaml`, contracts `evals/score_contracts.py`, synthetic fixture
  `evals/demo_data.py`. DeepEval metrics `backend/app/evaluation/metrics.py` (faithfulness, answer relevancy,
  hallucination against **cited** sources, toxicity, bias, G-Eval test-case and bug-report quality) judged by
  `evaluation/judge.py` through the LLM gateway (judge tier, DeepEval telemetry off). **Automation eval**
  (`eval_automation`, golden `automation_pay412.json`): generated unit tests must pass on the corrected sample app and
  fail on each planted bug (refund limit, rounding); runs only in CI or with `EVAL_RUN_GENERATED=1`.
- **On-demand diagnostic runs** from the Evals page: `backend/app/evaluation/offline.py` (`start()`, `history()`,
  `get()`) runs `run_evals.py --suite deepeval` in a separate process with a throw-away data folder; never gates releases.
- **Online (live work, sampled)**: `backend/app/evaluation/online.py` (`sampling()`, `judge_ask()`, `sample_cases()`,
  `sample_bug()`, `deepeval_summary()`): sampled Ask answers, test-case drafts and bug drafts scored in the background,
  redacted, judge calls marked sensitive; drift vs. the latest offline value. Sample rate per workspace (Setup).
- CI: `.github/workflows/evals.yml` (real models, keys from Azure Key Vault via OIDC, scorecard comment on PRs),
  `foundry-safety.yml` (scheduled Azure AI Foundry safety eval `evals/azure_safety.py`).

### L. Governance, test evidence, reporting, observability
- Policy as code `backend/app/governance/policy.yaml` (+ `policy.py`); **change registry** `governance/registry.py`
  (prompts, specs, models, policy, thresholds and golden sets are hashed; every change needs a lead's approval after a
  passing eval); tamper-evident **audit seal** `governance/audit_seal.py`; readiness `governance/readiness.py`;
  release sign-off `governance/release.py`; retention `governance/retention.py`; dashboard `governance/dashboard.py`.
- **Test evidence** for a change (warns, never blocks): `backend/app/gate/service.py evaluate()` L95, `gate/analyzer.py`;
  CI coverage `backend/app/coverage/service.py`, `coverage/parse.py`.
- Work management: my work and notices `backend/app/work/service.py`, `notices.py`; test cycles `work/cycles.py`;
  pull-request watching `work/pulls.py`; workspace settings `work/settings.py` (incl. online-eval sample rate).
- Reporting `backend/app/reporting/`: metrics (cost, guardrails, evaluation, Azure services) `metrics.py`, evidence pack
  `evidence_pack.py`, PDFs `pdf.py`, `report_pdfs.py`, coverage `coverage_report.py`, Langfuse traces `langfuse.py`.
- **Observability** `backend/app/core/observability.py`: JSON logs, `RunContext` L70, `span()` L270 → `spans` table,
  **Azure Application Insights** (`appinsights_connection()` L131) and **Langfuse** (`langfuse_connection()` L165) —
  metadata only (agent, tier, model, tokens, cost, status), never prompts or answers; `audit()` L338 → `audit_events`.

### M. Data — SQLite (`backend/app/db/models.py`, `db/session.py`, upgrades `db/migrations.py`) + files
Group tables (draw as clusters):
- **Domain**: requirements, assumptions, test_conditions, test_cases, test_datasets, scripts, test_runs, test_results,
  failures, defects, quarantined_tests, trace_links, case code refs, app_profiles, test cycles
- **Workflow**: workflow_runs, agent_runs, approvals (+ approval seals/uses), jobs, agent_settings, LangGraph checkpoints
  (`data/checkpoints.db`)
- **AI**: llm_calls, llm_cache, team_memory, episodes, feedback, eval_results, deepeval_runs, online_eval_scores,
  ask_evaluations
- **Trust**: audit_events, guardrail_events, spans, gov_registry, gov_changes, gov_change_evidence, release_signoffs,
  gov_audit_seals, gate_runs, gate_overrides
- **Identity & workspaces**: users, auth_sessions, workspaces, workspace_members, workspace_settings, sync runs
- **Outside SQLite**: Azure AI Search index (knowledge chunks + vectors), `data/repos/<KEY>/` repository clones,
  `data/connections.json` (encrypted), `data/secret.key`.
Rule: tables are only added, never altered.

### N. Deployment and CI/CD
- `deploy/docker-compose.yml`: **proxy** (Caddy 2, ports 80/443, HTTPS, security headers; `deploy/Caddyfile`:
  `/api/*` → api:8000, everything else → web:3000), **api** (`backend/Dockerfile`: Python 3.12, Presidio + spaCy model,
  DeepEval, NeMo, git, Node for TypeScript checks; volumes for data and repos; `QAFORGE_AUTH=on`), **web**
  (`frontend/Dockerfile`); internal network, only Caddy published. `docker-compose.acr.yml` pulls images from Azure
  Container Registry. One Azure VM; secrets from Key Vault (`scripts/ci/kv_env.sh`).
- GitHub Actions `.github/workflows/`: `ci.yml` (static checks, backend tests with a **test-only fake model**
  `backend/tests/support/fake_llm.py`, frontend build) → `evals.yml` (real models) → `release.yml` (checks → changes →
  evals → build images → **staging** → **production** via `deploy.yml`, `scripts/ci/remote_deploy.sh`, `smoke_test.py`)
  and `foundry-safety.yml`.
- Local dev: `scripts/dev.py` (API :8000, sample app :8100, web :3000; test, evals, check, models, reset).
- **Applications under test**: `sample-app/` (FastAPI refunds app with planted bugs, used by evals) and an external
  expense-claims app on Vercel with its own GitHub Actions (unit + API in-process; browser + generated tests against the
  deployed URL).

## DIAGRAMS TO DRAW

1. **One-page overview** (`flowchart TB`): people on top; web app; API + middleware; workflows; agents; the purple
   GenAI platform; the red safety band; MCP gateway and outside systems on the right; data at the bottom; observability
   and evaluation as side columns. One code reference per box.
2. **GenAI usage map** (`flowchart LR`): every agent → tier → model chain → provider, with the inputs each agent gets
   (story, RAG context, contract, cases, CI evidence) and its output schema; show embeddings → Azure AI Search, the
   judge, and which calls are `sensitive` (never sent to external providers).
3. **One model call, step by step** (`sequenceDiagram`): agent `ask()` → kill switch/budget → redaction (regex, Presidio,
   Azure) → NeMo input → tier chain (primary, retry, fallback, content-filter stop) → schema repair → NeMo output →
   cache → `llm_calls` + span → agent. Include `retrieve()` + `wrap_untrusted()` before it.
4. **Story → tests workflow** (`flowchart LR`): every node with line numbers, the critic loop (max 2), the review loop,
   the 3 gates (`comment_gate`, `clarify_gate`, `review_gate`), the clarification filter, publish to the library, learn,
   online-eval sampling.
5. **Automation pipeline** (`flowchart TB`): picker → case routing → batches of 6 → per batch: contract → generate → static
   checks → pre-review run in the isolated runner → failure sorting → repair (max 2) → keep or leave out → one review →
   `automation_gate` (lead + second person) → `publish_gate` → GitHub PR → CI → results back into the library.
6. **Failure sorting workflow** (`flowchart LR`): every node with line numbers, the confidence gate, the four routes and
   their gates, the CI re-run (the one write without approval).
7. **Gated write, end to end** (`sequenceDiagram`): browser → Caddy → Auth + Workspace middleware → `POST
   /api/approvals/{id}/decide` → `roles.can_decide()` (four-eyes) → `engine.resume()` → node → `BaseAgent.tool()` →
   `MCPGateway.check_policy()` (kill switch, allow-list, sealed single-use approval) → MCP server → Jira/GitHub →
   audit + span. Include the blocked path (`ApprovalRequired`, guardrail event).
8. **Evaluation** (`flowchart TB`): offline suite (golden sets → agents → metrics → thresholds → `eval_results` → release
   gate), DeepEval judge path, automation eval (fixed app vs. each planted bug), on-demand runs in a separate process,
   online sampling (Ask, drafts, bug reports → `online_eval_scores` → drift vs. offline) → Evals page.
9. **Data model** (`erDiagram` or clustered flowchart): the table clusters in section M with the main relations
   (requirement → conditions → test cases → scripts/automation; workflow_run → approvals/agent_runs/spans/llm_calls;
   failure → defect; test_run → test_results; workspace → members/settings).
10. **Deployment & CI/CD** (`flowchart LR`): developer push → GitHub Actions (ci → evals → build → ACR → staging →
    production) → Azure VM (Caddy → web / api → volumes); Azure services and model providers the API calls; the
    application under test and its own CI feeding results back through the GitHub Actions connector.

## ACCURACY RULES (must hold in every diagram)
- Agents never pick a model; they ask for a **tier**. Models live only in `backend/app/llm/models.yaml`.
- Every outside write goes through `MCPGateway.call(..., approval_id=...)` with a sealed, single-use approval; the only
  write without one is re-running a CI job.
- PII redaction and NeMo checks happen **inside the LLM gateway**, before every model call; `sensitive` calls never go to
  external providers; a content-filter refusal is never retried on another provider.
- There is **no mock model mode** in the app; a fake model exists only in `backend/tests/`. The Jira/CI doubles are test
  and eval fixtures only.
- Generated code never runs on the QAForge host: only in the isolated runner (no network) or in CI.
- Four-eyes: for automation, healing, quarantine and pull requests the decider must not be the person who started the
  run.
- Test evidence warns and never blocks.
- Use exactly the names, paths and line numbers given here.
