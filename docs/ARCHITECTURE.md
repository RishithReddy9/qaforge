# QAForge architecture

For engineers. What it does for people is in the [tester guide](TESTER_GUIDE.md); running it is in
[admin setup](ADMIN_SETUP.md).

## Parts

```mermaid
flowchart TB
  WEB[Next.js web app] --> API[FastAPI /api]
  API --> WF[LangGraph workflows with human gates]
  API --> BG[Background: sync, CI and pull request poller, housekeeping]
  WF --> LLM[LLM gateway: tiers, fallbacks, redaction, budgets, cost]
  WF --> RAG[Search: vectors + FTS5, per workspace]
  WF --> MCP[MCP gateway: allowlist, approvals, audit]
  BG --> MCP
  MCP --> JIRA[Jira + Confluence] & GH[GitHub Actions] & CODE[Git clone of the repository] & PW[Playwright, optional]
  API --> DB[(SQLite: domain, runs, audit, checkpoints)]
```

| Folder | What is in it |
|---|---|
| `backend/app/agents` | One spec (YAML), prompt (Markdown) and output schema per agent |
| `backend/app/workflows` | `story_to_tests`, `automation`, `failure_triage`, `manual_bug`, and the engine |
| `backend/app/mcp_client`, `mcp-servers` | The only way to reach an outside system |
| `backend/app/llm` | Tiers and models (`models.yaml`), providers, pricing |
| `backend/app/guardrails`, `safety` | Redaction, injection patterns, output and code checks, red team |
| `backend/app/testing` | Test library, cycles, what to automate, the isolated script runner |
| `backend/app/gate` | Test evidence for a change, and the release view |
| `backend/app/services` | My work, assignments, story code, pull request checks, health, settings |
| `backend/app/governance` | Policy, roles, change control, audit seal, retention |
| `evals` | Golden sets and pass marks; they run on real models |

## Story to tests

```mermaid
flowchart LR
  G[gather: Jira + search + the story's code] --> AN[analyse] --> C1{{questions}}
  C1 --> CO[conditions] --> DC[design cases] --> CR[critic]
  CR -- revise, max 2 --> DC
  CR -- pass --> TD[test data] --> R{{review}}
  R -- more cases --> DC
  R -- decisions --> PUB[test library]
```

The analyst's raw questions never go straight to the product owner: `agents/clarification.py` first looks for the answer
in `project_context.yaml`, earlier decisions and the knowledge base, asks at most a few, and records the rest as labelled
assumptions. The critic's deterministic checks (coverage against the criterion text, duplicates by title and by steps,
cited sources) are merged into the model's critique, so the model cannot drop them.

Automation is a separate workflow a person starts: pick cases → write code → static checks → isolated run (if set up) →
**approve code** → local branch → **approve pull request** → push.

## A failed test

```mermaid
flowchart LR
  E[evidence] --> C[classify]
  C --> Q{{ask a person if unsure}}
  Q -->|product bug| BG{{approve bug}} --> J[Jira]
  Q -->|broken locator| HG{{approve fix}} --> FB[branch, then pull request gate]
  Q -->|flaky| QG{{approve quarantine}} --> QU[commit quarantine.json]
  Q -->|environment or data| N[notice + re-run]
```

## Rules the code enforces

- **Writes need a person.** The MCP gateway refuses a write without an approval that names the tool, is bound to a hash of
  the exact content, and has not been used. Tools that need it are listed in `mcp_client/servers.yaml` and
  `governance/policy.yaml`. Re-running a CI job is the one write without it.
- **Code approvals** need a lead or admin who did not start the run.
- **Nothing is approved by default.**
- **Workspace isolation.** `WorkspaceMiddleware` checks membership; every object read by id is checked against the
  workspace; the gateway sends the workspace mapping with each tool call.
- **Untrusted text** (tickets, documents, code, logs, answers) is wrapped with `wrap_untrusted()`.
- **Models are chosen by tier.** No mock mode in the application; tests install a fake provider from `tests/support`.
- **Generated code is never run on the server.** Only in the isolated runner (`testing/script_runner.py`), and in CI after
  approval.
- **A story's code is read, never checked out or run** (`services/story_code.py`).
- **Automated** means the test is in the repository's branch and has passed in CI.
- **Coverage comes from CI.** QAForge does not compute it.
- **Test evidence never blocks**, and has no score.

## Background jobs

| Job | What it does |
|---|---|
| Sync | Jira, Confluence, code, API files and CI for each workspace; flags cases when a story or its code changed |
| Poller | New CI results (starts triage), and new or changed pull requests (runs the evidence check; posts nothing) |
| Housekeeping | Registers changed prompts and policy, seals the audit log, purges old records |

At start-up, work that was running when the server stopped is marked failed. Work waiting for approval carries on.

## Data

SQLite, one process. Tables are only ever added (`create_all` does not alter), so unused columns stay.
LangGraph checkpoints are in a second SQLite file. Gate approval ids derive from the node's input state, so a node that
runs again on resume does not create a second approval.

## Known limits

- Injection detection is pattern matching and misses new wordings.
- The audit anchor cannot protect against someone who can rewrite both the database and the anchor file.
- One server process; background job status is kept in memory.
- Pull requests from forks are not checked automatically.
- The isolated runner needs Docker.
