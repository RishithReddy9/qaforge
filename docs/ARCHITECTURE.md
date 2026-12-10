# QAForge architecture (as built)

## Layers (PDF figure 2)

```mermaid
flowchart TB
  subgraph L1[1 Experience]
    WEB[Next.js web app] --- IDE[IDE assistants via QAForge MCP server] --- CI[CI / Jira webhooks]
  end
  subgraph L2[2 API]
    API[FastAPI /api/*]
  end
  subgraph L3[3 Orchestration - LangGraph]
    ORCH[Orchestrator: plan, route, budgets, HITL gates]
    A1[Requirements Analyst] & A2[Test Designer] & A3[Test Data] & A4[Critic]
    A5[Automation Engineer] & A6[Self-Healing] & A7[Failure Triage] & A8[Bug Reporter]
    A9[Impact Analyzer] & A10[Insights] & A11[Ask-QA]
  end
  subgraph L4[4 AI platform]
    GW[LLM gateway: tiers, GenAI Lab -> Azure -> Groq -> Gemini, cache, cost]
    RAG[RAG: hybrid vector+BM25, RRF, re-rank, ACL, citations]
    MEM[Memory: checkpoints, episodes, team memory]
    GR[Guardrails: input / action / output]
    EV[Evals]
  end
  subgraph L5[5 MCP tool layer - MCP gateway: allowlist, approvals, audit]
    JIRA[Jira+Confluence: mock or Atlassian Cloud] & CIM[CI: mock or Jenkins] & DB[Test DB] & CODE[Local git code host] & DES[Figma+OpenAPI] & SL[Slack mock] & PW[Playwright MCP]
  end
  subgraph L6[6 Data]
    SQL[(SQLite: domain, runs, spans, audit)] & VEC[(Vectors in SQLite + FTS5)] & CK[(LangGraph checkpoints)] & FS[(mock_state, patches, evidence)]
  end
  OBS[[Observability & audit: spans, LLM calls, guardrail events, cost, OTLP export]]
  L1 --> L2 --> L3 --> L4 --> L5 --> L6
  L3 -.-> OBS
```

## Story → tests workflow (PDF figure 4)

```mermaid
flowchart LR
  P[plan] --> G[gather context: MCP + RAG + code] --> AN[analyse] --> C1{{clarify gate}}
  C1 --> CO[conditions]
  CO --> DC[design cases]
  CO --> TD[test data]
  DC --> CR[critic]
  TD --> CR
  CR -- revise, max 2 --> DC
  CR -- pass --> SD[save drafts] --> R{{review gate}}
  R -- more cases --> DC
  R -- decisions --> AR[apply review] --> PUB[add to test library + Jira comment] --> L[learn: team memory + episode]
  L -- automate --> AU[automation: generate + sandbox] --> AG{{automation gate}} --> BR[branch + patch]
```

The `analyse` step is context-first: the analyst's raw questions go through `agents/clarification.py` (project context
file → remembered PO decisions → knowledge base → cap of 3), so the clarify gate only shows what the project cannot
answer. Everything else becomes a sourced assumption that the designer tags on the cases that depend on it. See
[PROJECT_CONTEXT.md](PROJECT_CONTEXT.md).

## Failure triage workflow (PDF figure 5)

```mermaid
flowchart LR
  E[collect evidence: logs, history, DOM, diff] --> C[classify + confidence]
  C --> Q{{low-confidence gate if < 0.7}}
  Q -->|product_bug| B[bug draft + duplicate/regression check] --> BG{{bug gate}} --> J[Jira issue]
  Q -->|script_locator| H[self-heal proposal + diff] --> HG{{heal gate}} --> FB[fix branch]
  Q -->|flaky| QU[quarantine L3 + Slack]
  Q -->|environment / data| N[notify DevOps + rerun L3]
```

## Key design decisions

- **Workspaces isolate teams.** One set of tool-server processes serves all of them: the MCP gateway sends the active
  workspace's mapping with every call. `WorkspaceMiddleware` enforces membership. See [WORKSPACES.md](WORKSPACES.md).
- **Coverage comes from CI.** QAForge does not compute it.

- **Agents request tiers, not models.** Models live only in `backend/app/llm/models.yaml`.
- **Writes are approval-gated in the MCP gateway**, not in agent code: an agent can't write without an
  `Approval` that names the tool. L3 tools (comments, quarantine, rerun, Slack) are allowed but audited.
- **Gates are idempotent**: approval ids derive from the node's input state, so LangGraph re-execution on
  resume never creates duplicates.
- **Critic = deterministic checks + LLM review.** Coverage gaps, duplicates against the existing suite and
  grounding are computed in code and merged into the model's critique so they can't be dropped.
- **Ticket, document, code and log text is always wrapped as `<untrusted_data>`**, and every system prompt
  tells the model never to follow instructions inside it.
- **No mock model mode.** The application always calls real models. The test suite swaps the providers for a test-only fake (`backend/tests/support/fake_llm.py`), so tests run offline while production code has no test branches.
