# QAForge architecture (as built)

## Layers (PDF figure 2)

```mermaid
flowchart TB
  subgraph L1[1 Experience]
    WEB[Next.js web app]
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
    JIRA[Jira + Confluence Cloud] & CIM[GitHub Actions] & CODE[Local git code host] & PW[Playwright MCP]
  end
  subgraph L6[6 Data]
    SQL[(SQLite: domain, runs, spans, audit)] & VEC[(Vectors in SQLite + FTS5)] & CK[(LangGraph checkpoints)] & FS[(repository clones, patches, evidence)]
  end
  OBS[[Observability & audit: spans, LLM calls, guardrail events, cost, Application Insights export]]
  L1 --> L2 --> L3 --> L4 --> L5 --> L6
  L3 -.-> OBS
```

## Story → tests workflow (PDF figure 4)

```mermaid
flowchart LR
  P[plan] --> G[gather context: MCP + RAG + code] --> AN[analyse] --> C1{{clarify gate}}
  C1 --> CO[conditions]
  CO --> DC[design cases] --> CR[critic]
  CR -- revise, max 2 --> DC
  CR -- pass --> TD[test data for these cases] --> SD[save drafts] --> R{{review gate}}
  R -- more cases --> DC
  R -- decisions --> AR[apply review] --> PUB[add to test library + Jira comment if ticked] --> L[learn: team memory + episode]
  L -- tester picks cases --> AU[automation: generate + static checks] --> RUN[run in isolated container, if set up] --> AG{{automation gate}} --> BR[branch + patch] --> PR{{pull request gate}}
```

The `analyse` step is context-first: the analyst's raw questions go through `agents/clarification.py` (project context
file → remembered PO decisions → knowledge base → cap of 3), so the clarify gate only shows what the project cannot
answer. Everything else becomes a sourced assumption that the designer tags on the cases that depend on it. See
[PROJECT_CONTEXT.md](PROJECT_CONTEXT.md).

**The story's code.** The tester picks the pull request or branch that implements a story (`services/story_code.py`).
Its changed files are read on top of the main branch for that story's analysis only; the shared checkout is never switched
and nothing from it is run. Without a pick, no story/code mismatch is reported.

**Automated means proven.** A case counts as automated once its test is in the repository's branch and has passed in CI.

## Failure triage workflow (PDF figure 5)

```mermaid
flowchart LR
  E[collect evidence: logs, history, DOM, diff] --> C[classify + confidence]
  C --> Q{{low-confidence gate if < 0.7}}
  Q -->|product_bug| B[bug draft + duplicate/regression check] --> BG{{bug gate}} --> J[Jira issue]
  Q -->|script_locator| H[self-heal proposal + diff] --> HG{{heal gate}} --> FB[fix branch]
  Q -->|flaky| QG{{quarantine gate}} --> QU[commit to quarantine.json + notice]
  Q -->|environment / data| N[notice + rerun]
```

## Key design decisions

- **Workspaces isolate teams.** One set of tool-server processes serves all of them: the MCP gateway sends the active
  workspace's mapping with every call. `WorkspaceMiddleware` enforces membership. See [WORKSPACES.md](WORKSPACES.md).
- **Coverage comes from CI.** QAForge does not compute it.

- **Agents request tiers, not models.** Models live only in `backend/app/llm/models.yaml`.
- **Writes are approval-gated in the MCP gateway**, not in agent code: an agent can't write without an
  `Approval` that names the tool, and the approval is bound to a hash of the exact content and can be used once.
  This covers Jira comments and quarantine too. Re-running a CI job is the only write without one; it is audited.
- **Nothing is approved by default.** An empty decision is refused, and a test case nobody decided on stays a draft.
- **Gates are idempotent**: approval ids derive from the node's input state, so LangGraph re-execution on
  resume never creates duplicates.
- **Critic = deterministic checks + LLM review.** Coverage gaps, duplicates against the existing suite and
  grounding are computed in code and merged into the model's critique so they can't be dropped.
- **Ticket, document, code and log text is always wrapped as `<untrusted_data>`**, and every system prompt
  tells the model never to follow instructions inside it.
- **No mock model mode.** The application always calls real models. The test suite swaps the providers for a test-only fake (`backend/tests/support/fake_llm.py`), so tests run offline while production code has no test branches.
