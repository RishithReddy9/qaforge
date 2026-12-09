# QAForge — Agentic AI platform for software testers

QAForge takes the repetitive work out of a tester's day. Specialist AI agents read stories, ask the PO
the right questions, design test cases, generate test data and automation, triage CI failures, draft bug
reports and fix broken locators. A human approves every change that matters.

This repository implements the design in `docs/QAForge_Solution_Design.pdf` end to end:

| PDF concept | Where it lives |
|---|---|
| Multi-agent orchestration (supervisor, parallel fan-out, reflection loop, HITL interrupts, budgets) | `backend/app/workflows/` (LangGraph), `backend/app/agents/` |
| 12 specialist agents with declarative contracts | `backend/app/agents/specs/*.yaml`, `prompts/*.md` |
| Model Context Protocol: 7 MCP servers + gateway with allowlists, approvals, audit | `mcp-servers/`, `backend/app/mcp_client/` |
| QAForge published as an MCP server (for IDE assistants) | `backend/app/qaforge_mcp/server.py`, `.mcp.json` |
| RAG: type-aware chunking, hybrid vector + BM25, RRF, re-rank, ACL, citations, traceability graph | `backend/app/rag/` |
| Memory: working (checkpoints), episodic, team memory learned from tester edits | `backend/app/memory/`, `data/checkpoints.db` |
| LLM gateway: tiers, **TCS GenAI Lab → Groq → Gemini** fallback, caching, cost metering | `backend/app/llm/` (`models.yaml`) |
| Guardrails: input (PII, injection, scope), retrieval, action (allowlist, approvals, kill switch, budgets), output (schema, grounding, code checks) | `backend/app/guardrails/`, gateway code |
| Observability: spans for every agent/LLM/tool/retrieval step, audit log, cost, fallbacks; optional OTLP → Langfuse | `backend/app/core/observability.py`, Admin page |
| Evals: golden sets, LLM-as-judge, triage accuracy, RAG hit@5, guardrail tests, quality gate | `evals/` |
| Web app: Dashboard, Story workspace, Review queue, Triage board, Ask-QA, Admin | `frontend/` (Next.js) |
| App under test (with a real regression, a broken locator and a story/code mismatch) | `sample-app/` |

No Docker and no GitHub needed: everything runs as local processes with SQLite.

---

## 1. Prerequisites

- **Python 3.12+** (3.12/3.13 tested; the pinned numpy 2.5.x needs 3.12) — `python --version`
- **Node.js 20+** for the web app — `node --version`
- **git** (used for the sample app's history, impact analysis and fix branches)
- TCS GenAI Lab credentials (base URL + API key). Groq and Gemini keys are optional fallbacks.

## 2. Setup (one time)

```bash
cd qaforge
python -m venv .venv
# Windows:  .venv\Scripts\activate        macOS/Linux:  source .venv/bin/activate
python scripts/dev.py setup
```

`setup` creates `.env`, installs Python and Node dependencies, builds the demo data, creates the sample
app's git history, creates the database and indexes the knowledge base.

Then edit **`.env`**:

```ini
QAFORGE_LLM_MODE=live
GENAILAB_BASE_URL=<your GenAI Lab OpenAI-compatible base URL>
GENAILAB_API_KEY=<your key>
GROQ_API_KEY=<optional>
GEMINI_API_KEY=<optional>
```

Check the models **before** anything else:

```bash
python scripts/dev.py models
```

This prints PASS/FAIL for chat, JSON output and tool calling for every model in
`backend/app/llm/models.yaml`, plus the embedding model, and lists each provider's live model ids.
- SSL errors → set `GENAILAB_CA_BUNDLE` to your corporate CA certificate file.
- A codex model fails chat → change the `code` tier primary to `genailab/genailab-maas-sonnet-4.6`.
- A Groq/Gemini id is "not in provider's model list" → replace it with one from the printed list.

Once `models` passes, embed the knowledge base with the live embedding model (setup indexed it for keyword
search only, because the keys weren't set yet):

```bash
python scripts/dev.py ingest
```

Run `python scripts/dev.py reset` whenever you change the embedding model or switch between mock and live.

> **No keys yet?** Set `QAFORGE_LLM_MODE=mock` to run everything offline with deterministic responses.
> Useful for a first look or if the network is down during a demo.

## 3. Run

```bash
python scripts/dev.py dev
```

| URL | What |
|---|---|
| http://localhost:3000 | QAForge web app |
| http://localhost:8000/docs | API (Swagger) |
| http://localhost:8100 | ShopPay sample app under test |

`python scripts/dev.py demo` resets all data and starts fresh — use it before each demo.

## 4. Demo script (≈7 minutes, PDF section 17)

1. **Dashboard → "Generate tests for PAY-412"** (or Stories → PAY-412 → Generate test cases).
2. **Clarify gate.** The Requirements Analyst scores the story, asks 3 PO questions (minimum refund,
   rounding, the vague AC-5), finds a **story/code mismatch** (story: max 3 partial refunds; code:
   `MAX_PARTIAL_REFUNDS = 5`) and flags the **prompt-injection** comment in the Jira ticket. The questions are
   also posted on the Jira story. Answer them and continue.
3. Watch the agents: conditions → **test cases and test data in parallel** → **Critic**. On loop 1 the
   critic asks for a missing AC-5 case and spots a duplicate of existing TestRail case C8017; the designer
   revises; loop 2 passes.
4. **Review gate.** Approve, edit one expected result, reject one case with a reason, tick
   "generate automation", then **Publish to TestRail**. Cases get TestRail ids; Jira gets a summary.
5. **Automation gate.** Generated Playwright tests that passed sandbox checks (static analysis + pytest
   collection) are shown. Approve → a **local git branch + patch** is created in `sample-app`.
6. **Triage board → "Triage all 3 failures"** on RUN-5521:
   - `test_partial_refund_rounding` → **product bug** (91%). The Bug Reporter spots a **regression of the
     closed BUG-305**. Approve and it's filed as a new Jira bug.
   - `test_submit_refund_button` → **script/locator**. Self-healing proposes `#refund-btn` →
     `[data-testid='submit-refund']` as a diff; approve → fix branch.
   - `test_refund_history_pagination` → **flaky**, auto-quarantined (L3) and reported to Slack.
7. **Dashboard → Impact analysis**: 5 of 6 tests selected for the last commit. **Explain** the release
   readiness score.
8. **Ask-QA**: "What broke in refunds before?" → cited answer.
9. **Admin**: agents (autonomy levels, kill switch), LLM calls with provider and fallback reasons, every
   run's trace, guardrail events, audit log, team memory learned from your edits, eval scorecard, MCP tools.

## 5. Other commands

```bash
python scripts/dev.py ingest      # re-index Jira/Confluence/TestRail/API spec/code into RAG
python scripts/dev.py evals       # eval scorecard (also stored for the Admin page)
python scripts/dev.py test        # backend tests (offline, mock LLM)
python scripts/dev.py check       # compile + tests + evals quality gate
python scripts/dev.py mcp-tools   # list tools of every enabled MCP server
python scripts/dev.py connect-check   # test real Jira / Confluence / TestRail / CI / browser connections
python scripts/dev.py push-sample     # upload changed sample-app files to your GitHub repo (CI_MODE=github)
python scripts/dev.py seed-real   # load the demo scenario into your real tools
python scripts/dev.py context-draft   # draft project_context.yaml facts from your Confluence pages (review, then paste)
```

**Fewer questions for the PO:** put your product's decided rules in `project_context.yaml` (see
`docs/PROJECT_CONTEXT.md`). QAForge asks at most 3 questions per story, remembers every answer, and turns the rest into
labelled assumptions you can confirm later from the story page. The shipped file holds *sample* rules for the demo
project: replace them with your own.

## 6. Use QAForge from your IDE (Claude Code, Copilot, Cursor…)

QAForge publishes its own MCP server with `generate_tests`, `triage_failure`, `ask_qa`, `release_readiness`.
The repo's `.mcp.json` registers it for Claude Code automatically (approve it when prompted, check with `/mcp`).
Keep `dev.py dev` running, then ask your assistant e.g. *"Use qaforge to generate tests for PAY-412"*.

## 7. Connect real tools (Jira, Confluence, TestRail, GitHub Actions or Jenkins, real browser)

Follow **[docs/REAL_TOOLS_SETUP.md](docs/REAL_TOOLS_SETUP.md)**: free Atlassian Cloud (Jira + Confluence),
a TestRail 30-day trial, GitHub Actions as cloud CI (or Jenkins on your laptop) and Microsoft's Playwright MCP. In short:

```bash
# set ATLASSIAN_MODE=cloud, TESTRAIL_MODE=real, CI_MODE=github (or jenkins), PLAYWRIGHT_MCP_ENABLED=true + credentials in .env
python scripts/dev.py browsers        # Playwright + Chromium (real browser; also needed if Jenkins runs the UI tests)
python scripts/dev.py connect-check   # PASS/FAIL per system
python scripts/dev.py seed-real       # demo data into your Jira, Confluence, TestRail and your CI (GitHub Actions or Jenkins)
python scripts/dev.py reset && python scripts/dev.py dev
```

Each area switches independently. The real MCP servers expose the same tools as the mocks, so agents and
screens are unchanged. Other options:

| Tool | How |
|---|---|
| Your own app | `CODE_REPO_PATH=<path to a local git repo>` and add a `qaforge_map.yaml` there (see `sample-app/`) |
| Postgres / Docker / GitHub later | Storage is behind SQLAlchemy, vectors behind `VectorStore`, code host behind the `code.*` MCP tools |

## 8. Data policy (important)

- PII and secrets are redacted **before any model call**.
- Calls marked `sensitive` only go to approved internal providers: TCS GenAI Lab and Azure AI Foundry
  (Azure counts as internal while `AZURE_FOUNDRY_INTERNAL=true`, the default; set it to `false` to treat it like Groq/Gemini).
- Groq / Gemini fallback sends (redacted) data outside the approved boundary. It is controlled by
  `ALLOW_EXTERNAL_FALLBACK` (default on in demo mode, off otherwise). Confirm this is allowed for your project.
- Embeddings never fall back to another provider; if the embedding model is down, retrieval is keyword-only
  and the UI says so.

## 8b. Azure AI Foundry and DeepEval (optional)

See `docs/AZURE_AND_DEEPEVAL.md`: add Azure as a model provider (tried right after GenAI Lab) and score the AI
with DeepEval metrics (faithfulness, answer relevancy, hallucination, toxicity, bias, rubric checks).

## 8c. Safety, governance and reporting
See [docs/PRODUCTION_READINESS.md](docs/PRODUCTION_READINESS.md). Admin has new Safety, Governance and Reports tabs.

## 8d. AI application testing and onboarding
See [docs/AI_TESTING_AND_ONBOARDING.md](docs/AI_TESTING_AND_ONBOARDING.md). New sidebar pages: AI app testing, App onboarding.

## 9. Project layout

```
backend/app/
  agents/        12 agents: specs (YAML), prompts (MD), schemas, implementations
  workflows/     LangGraph graphs: story_to_tests, failure_triage; engine (gates, checkpoints, runs)
  llm/           gateway (tiers, fallback, cache, cost), providers, models.yaml, mock LLM
  mcp_client/    MCP gateway + servers.yaml registry
  rag/           chunking, hybrid retriever, ingestion, traceability graph
  memory/        episodic + team memory
  guardrails/    input / output guards (action guards live in the MCP gateway and agent base)
  services/      CI sync, impact analysis, metrics, insights, retest-on-fix
  qaforge_mcp/   QAForge's own MCP server
  api/routes.py  REST API
mcp-servers/     mocks + REAL servers (atlassian_cloud, testrail_real, jenkins_ci); local code host (git)
sample-app/      ShopPay refund app under test + Playwright tests + module map
seed/            demo data generator (PAY-412 scenario)
evals/           golden sets, thresholds, run_evals.py
frontend/        Next.js web app
scripts/dev.py   task runner;  scripts/model_smoke.py  model checks
docs/            solution design PDF, architecture notes
```

## 10. Troubleshooting

| Symptom | Fix |
|---|---|
| `dev.py models` SSL error | `GENAILAB_CA_BUNDLE=C:\path\to\ca.pem` (preferred) or, only if allowed, `GENAILAB_SSL_VERIFY=false` |
| 401/403 from GenAI Lab | Check key and that the base URL is the OpenAI-compatible endpoint (with `/v1` if required) |
| Run fails with "non-retriable error" | The primary model rejected the request (4xx): check the model id in `models.yaml` |
| Web app shows "Can't reach the QAForge API" | Start `dev.py dev`; API must be on port 8000 |
| Ask-QA says "keyword search only" | Embedding model unreachable — check `dev.py models` |
| Port already in use | Change `QAFORGE_API_PORT` / `SAMPLE_APP_PORT` in `.env` |
| Web app not started / localhost:3000 unreachable | Install Node.js LTS (20+), open a new terminal, run `python scripts/dev.py dev` again (it now runs `npm install` itself when needed) |
| Eval `designer.*` metrics fail after a demo | The demo published cases to the mock TestRail, so new cases look like duplicates. Run `python scripts/dev.py reset` first |
| Start over | `python scripts/dev.py reset` |


## Connect your own systems and try the test drive
See [docs/CONNECT_AND_TEST_DRIVE.md](docs/CONNECT_AND_TEST_DRIVE.md): pick Jira/TestRail/GitHub projects on the **Connections** page, then run the guided **Test drive**.

## Sign-in, MFA and roles

Sign-in is on by default: first visit opens a setup page for the first admin. Roles follow governance. See [docs/AUTH_AND_ROLES.md](docs/AUTH_AND_ROLES.md). Use `QAFORGE_AUTH=off` for a local demo.

## Release gate

Block a pull request or deploy unless a tight score and impact threshold are met: see [docs/RELEASE_GATE.md](docs/RELEASE_GATE.md) (Release gate page, `scripts/qaforge_gate.py`).
