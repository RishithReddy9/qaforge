# 1. Overview and architecture

## 1.1 What QAForge is

QAForge is an **agentic QA platform** for testers and leads. It takes a Jira story all the way to tested, with a person in
control of every step that changes another system:

```mermaid
flowchart LR
  J[Jira story] --> Q[clarifying questions<br/>context-first, ≤3 to the PO]
  Q --> C[test conditions → test cases<br/>critic loop ≤2]
  C --> R{{human review}}
  R --> L[QAForge test library<br/>system of record]
  L -- a person starts it --> A[automation scripts<br/>validated, pre-run in a sandbox]
  A --> G{{lead, second person}}
  G --> PR[branch → pull request]
  PR --> CI[GitHub Actions results<br/>polled]
  CI --> T[failure triage<br/>bug / flaky / locator / environment]
  T --> H{{bug, quarantine, heal approvals}}
  CI --> E[test evidence / impact<br/>warns, never blocks]
```

It is web-only, works against real Jira/Confluence Cloud, GitHub and GitHub Actions, and nothing in the product is specific to
the demo application. It is a personal hackathon project with sample data only, deployed on one Azure VM.

**Priorities** (CLAUDE.md, in order): **Safety · Security · Evals · Governance · Reporting.** Features that do not serve these
or the core flow are not wanted.

## 1.2 Architecture at a glance

```mermaid
flowchart TB
  subgraph Browser
    WEB[Next.js 16 web app<br/>React 19, Tailwind 4, shadcn/ui]
  end
  subgraph VM[Azure VM - Docker Compose]
    CADDY[Caddy: HTTPS, /api → api, rest → web]
    subgraph API[FastAPI process, 1 worker]
      MW[request log → CORS → AuthMiddleware → WorkspaceMiddleware]
      ROUTES[10 routers]
      WF[LangGraph workflows<br/>story_to_tests, automate_story,<br/>failure_triage, manual_bug]
      AG[16 agents<br/>spec YAML + prompt + schema]
      LLMGW[LLM gateway<br/>tiers, fallback, redaction, budgets,<br/>cache, cost, managed safety]
      MCPGW[MCP gateway<br/>allow-lists, sealed one-time approvals, audit]
      RAG[retriever<br/>Azure AI Search hybrid]
      GOV[governance: policy, registry,<br/>hash-chained audit, sign-off]
      BG[background threads:<br/>sync, CI poller, housekeeping]
      DB[(SQLite WAL<br/>qaforge.db + checkpoints.db)]
    end
    MCP1[mcp-servers/atlassian_cloud.py]
    MCP2[mcp-servers/github_actions_ci.py]
    MCP3[mcp-servers/code_local.py]
  end
  WEB --> CADDY --> MW --> ROUTES --> WF --> AG
  AG --> LLMGW --> PROV[GenAI Lab / Azure AI Foundry<br/>Groq, Gemini opt-in]
  AG --> RAG --> SEARCH[Azure AI Search]
  AG --> MCPGW --> MCP1 & MCP2 & MCP3
  MCP1 --> JIRA[Jira + Confluence Cloud]
  MCP2 --> GHA[GitHub Actions API]
  MCP3 --> REPO[(managed clone data/repos) → GitHub]
  LLMGW -.metadata only.-> OBS[App Insights / Langfuse]
  BG --> MCPGW
```

Key architectural decisions and where they live:

| Decision | Why | Where |
|---|---|---|
| **Nothing calls into QAForge** (no webhooks, no machine tokens, no own MCP server) | smallest attack surface; CI and Jira are polled | `main.py` pollers, `sync/service.py` |
| **Approvals live in the MCP gateway**, bound to a hash of the exact content, single use | an agent (or an injected instruction) cannot write without a person; editing approved content invalidates it | `mcp_client/gateway.py`, `approvals.py` |
| **Agents ask for a tier, never a model** | models change in one governed file | `llm/models.yaml`, `llm/gateway.py` |
| **One gateway for every model call** | redaction, budgets, kill switch, data boundary, cost and tracing apply uniformly | `llm/gateway.py` |
| **Untrusted text is fenced** | prompt-injection defence in depth | `guardrails/input_guards.wrap_untrusted` |
| **Workspace = Jira project key**, decided by the server | team isolation; ids from other workspaces return 404 | `workspaces/` |
| **LangGraph + SQLite checkpoints** | runs wait at human gates for days and survive restarts | `workflows/engine.py` |
| **No mock mode** in the app; fakes only in `tests/` | the product never returns canned AI output | `backend/tests/support/fake_llm.py` |
| **Evals on real models gate releases**; governed artifacts need eval evidence | AI quality is measured, not assumed | `evals/`, `governance/registry.py` |
| **Only add tables** | `create_all` cannot alter; existing data keeps working | `db/models.py`, `db/migrations.py` |
| **One process, one worker** | SQLite and the in-process workflow runner | `backend/Dockerfile` |

## 1.3 Request lifecycle (example: approving test cases)

```mermaid
sequenceDiagram
  participant B as Browser
  participant A as AuthMiddleware
  participant W as WorkspaceMiddleware
  participant R as /api/approvals/{id}/decide
  participant E as engine.resume
  participant G as LangGraph (checkpoint)
  participant L as library.publish
  participant M as MCP gateway
  B->>A: POST + cookie + X-QAForge-CSRF + X-QAForge-Workspace
  A->>A: session valid, MFA done, CSRF header
  A->>W: auth_user
  W->>W: member of workspace?
  W->>R: Access(active=PAY)
  R->>R: approval in this workspace? role + four-eyes?
  R->>E: decision
  E->>E: mark decided, seal sha256(payload+decision), audit
  E->>G: Command(resume=decision) in a worker thread
  G->>L: apply_review → publish (needs approved review)
  G->>M: jira.add_comment (approval names it, consumed once)
  M-->>G: ok (audited)
```

## 1.4 Code layout

```
backend/app/
  main.py            FastAPI app, middleware, background threads
  core/              config (env + saved connections), observability (logs, spans, audit), netguard
  db/                SQLAlchemy models (≈60 tables), session, additive migrations
  auth/              local accounts, scrypt, TOTP MFA, sessions, CSRF middleware, Entra ID OIDC, CLI
  workspaces/        context (active workspace), membership middleware, service, managed git clone
  connections/       Jira/GitHub credentials (encrypted), discovery
  sync/              scheduled incremental sync
  rag/               ingestion, chunking, Azure AI Search retriever, trace graph, story PR code
  llm/               gateway, providers, models.yaml, pricing
  guardrails/        input guards (redaction, injection, fencing, scope), output guards, TS validator
  safety/            NeMo, Azure guardrails, output policy, agent limits, red-team
  mcp_client/        MCP gateway, servers.yaml, approval sealing
  agents/            base, registry, schemas, design + ops agents, clarification, AI/NFR checks, specs/, prompts/
  memory/            team memory, episodes, learning from edits
  workflows/         engine + story_to_tests, automation, publish, failure_triage, manual_bug
  testing/           library, case types, frameworks, contract, generated checks, validation, preflight, isolated runner
  services/ops.py    CI sync, auto-triage, retest on fix, closing fixed bugs
  coverage/          measured coverage (Cobertura, lcov)
  gate/              test evidence (impact analyzer)
  onboarding/        application profile: scan, draft, confirm, drift
  work/              My work, notices, assignments, cycles, PR polling, story code, settings
  governance/        policy.yaml, roles, registry, audit seal, retention, readiness, release, dashboard
  evaluation/        DeepEval judge and metrics, offline and online evals
  reporting/         metrics, detailed reports, PDFs, evidence pack, Langfuse read model
  api/               10 routers
mcp-servers/         atlassian_cloud, github_actions_ci, code_local (+ _common, _http)
frontend/            Next.js app (app/, components/ui/, lib/)
evals/               run_evals.py, thresholds.yaml, golden/, azure_safety.py, score_contracts.py, demo_data.py
deploy/              docker-compose, Caddyfile
scripts/             dev.py task runner, qaforge_gate.py, seeding, smoke tests, CI helpers
seed/, sample-app/   synthetic demo data and a small FastAPI app under test
.github/workflows/   ci, evals, release, deploy, foundry-safety
```

## 1.5 Existing design documents

`docs/QAForge_Solution_Design.pdf` (design; agent code cites its sections as "PDF 7.1", "PDF 8.2"), `docs/ARCHITECTURE.md`
(short architecture), `docs/TESTER_GUIDE.md`, `docs/ADMIN_SETUP.md` (sign-in, MFA, roles, Entra ID set-up),
`docs/AZURE_DEPLOYMENT.md`, `docs/PIPELINE_SETUP.md`, `docs/AZURE_GUARDRAILS.md`, `docs/AZURE_AND_DEEPEVAL.md`,
`docs/PRODUCTION_READINESS.md`, `docs/PROJECT_CONTEXT.md`, `docs/ROADMAP.md` (historical), `docs/IMPLEMENTATION_PLAN.md`,
and presentation material (`QAForge_GenAI_Presentation.pptx`, `PRESENTATION_PROMPT.md`, `ARCHITECTURE_DIAGRAM_PROMPT.md`).
This guide explains the code itself and links to those where they go deeper.
