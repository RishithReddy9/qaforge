# QAForge architecture

A web app for testers and leads, working against Jira/Confluence Cloud, GitHub and GitHub Actions.

```mermaid
flowchart TB
  WEB[Next.js web app] --> API[FastAPI /api/*]
  API --> WF[LangGraph workflows: story to tests, automation, failure sorting]
  WF --> AG[Agents: specs + prompts]
  AG --> GW[LLM gateway: tiers, fallback, redaction, budgets, cost]
  AG --> RAG[Retrieval: vectors + keyword search, citations]
  AG --> MCP[Internal MCP client: allowlists, approvals, audit]
  MCP --> JIRA[Jira and Confluence Cloud]
  MCP --> GH[GitHub code and GitHub Actions]
  MCP --> BR[Playwright browser, optional]
  API --> DB[(SQLite: domain, runs, audit, vectors, checkpoints)]
  GW -.-> OBS[Traces: database, optionally Azure Application Insights]
```

Nothing calls into QAForge from outside: there are no webhooks, no machine tokens and no MCP server of its own. CI results,
Jira changes and bug status arrive by polling and sync.

## Workflows
```mermaid
flowchart LR
  A[analyse story] --> Q{{questions}} --> C[cases] --> D[test data] --> CR[critic] --> R{{review}} --> L[test library]
  L -- a person starts it --> AU[automation] --> G{{lead, second person}} --> PR[pull request]
  CI[CI results] --> S[sort failure] --> B{{bug / fix / quarantine approval}}
```

## Controls
- **Approvals live in the MCP gateway**, not in agent code. An agent cannot write without an approval that names the tool; an
  approval is tied to the exact content and used once. Rerunning a CI job is the only write without one.
- **Roles:** tester, lead, admin. Code approvals need a lead or admin who did not start the work.
- **Workspaces** isolate teams: the server decides the workspace, checks membership, and sends its mapping with each tool call.
- **Models are chosen by tier** (`backend/app/llm/models.yaml`). No mock model mode; tests use a fake in `backend/tests/`, and
  the Jira/CI simulators are test doubles under `backend/tests/doubles/`.
- **Untrusted text** (tickets, documents, code, logs) is wrapped before a model sees it. Secrets are redacted; names and
  addresses only when Azure PII detection is configured. Injection detection reduces risk but is not complete.
- **Kill switch and budgets** per agent. **Audit log** is hash-chained and never purged; old traces and model records are.
- **Evals** run on real models; thresholds are provisional.
- **Test evidence** is advice. It warns and never blocks.

## Layout
```
backend/app/    agents, workflows, llm, mcp_client, rag, guardrails, safety, governance, reporting, testing, workspaces, api
mcp-servers/    atlassian_cloud, github_actions_ci, code_local
frontend/       Next.js
evals/          golden sets, thresholds, run_evals.py
scripts/        task runner and helpers
sample-app/     optional demo material
```
