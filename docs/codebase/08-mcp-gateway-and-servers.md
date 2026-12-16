# 8. The MCP gateway, approvals and the MCP servers

Gateway: `backend/app/mcp_client/` — `gateway.py`, `approvals.py`, `servers.yaml`. Servers: `mcp-servers/` —
`atlassian_cloud.py`, `github_actions_ci.py`, `code_local.py`, shared `_common.py` and `_http.py`, `README.md`.

QAForge talks to Jira, Confluence, GitHub, GitHub Actions and (optionally) a browser **only through MCP**. The gateway is an
*internal* MCP client: QAForge has no MCP server of its own for IDEs (removed on purpose). The repo-root `.mcp.json` only
configures the shadcn MCP server for developers editing the frontend with Claude Code; it is not part of the product.

## 8.1 Registry (`servers.yaml`)

```yaml
# backend/app/mcp_client/servers.yaml:8-47
servers:
  atlassian_cloud:
    transport: stdio
    command: python
    args: [mcp-servers/atlassian_cloud.py]
    namespaces: [jira, confluence]
  github_actions:
    transport: stdio
    command: python
    args: [mcp-servers/github_actions_ci.py]
    namespaces: [ci]
  code:
    transport: stdio
    command: python
    args: [mcp-servers/code_local.py]
    namespaces: [code]
  playwright:
    enabled_if: "PLAYWRIGHT_MCP_ENABLED==true"
    transport: stdio
    command: npx
    args_env: PLAYWRIGHT_MCP_ARGS          # optional override, space separated
    args: ["-y", "@playwright/mcp@latest", "--headless", "--isolated"]
    namespaces: [browser]
    passthrough: true     # browser.browser_navigate -> browser_navigate

approval_required:
  - jira.create_issue
  - jira.add_comment
  - ci.quarantine_test            # commits to the repository
  - code.create_branch_with_patch
  - code.publish_branch_pr        # pushes a qaforge/* branch and opens a PR: its own approval, never auto-allowed

auto_allowed_writes:
  - ci.rerun_job
```

* Callers use **logical names** `<namespace>.<tool>` (`jira.get_issue`); `resolve()` finds the enabled server that owns the
  namespace and maps to the real tool (`jira_get_issue`), or passes the name through (Playwright), or uses a `tool_map`.
* `enabled_if` gates optional servers on env (`VAR==a|b`, `VAR!=a`).
* `approval_required` lists every write that needs a human approval. CLAUDE.md rule 2: a new write tool must be added here
  **and** to `must_require_approval` in `governance/policy.yaml` (`policy.yaml:14-21`); governance readiness checks they agree.
* `ci.rerun_job` is the **only write allowed without approval** (reversible, low risk) — still audited.
* `QAFORGE_SERVERS_FILE` can point at another registry, e.g. one using the simulators in `backend/tests/doubles/`.

## 8.2 The gateway (`gateway.py`)

```mermaid
sequenceDiagram
  participant A as Agent / system actor
  participant G as MCPGateway.call
  participant P as check_policy
  participant W as _ServerWorker (asyncio, one per server)
  participant S as MCP server process (stdio)
  A->>G: call(actor, "jira.add_comment", args, approval_id)
  G->>G: drop any ws_context in args
  G->>P: kill switch? allow-list? approval?
  P-->>G: ok / ToolNotAllowed / ApprovalRequired
  G->>G: approvals.consume(approval_id, tool) — once only
  G->>W: queue (tool, args + ws_context=mapping)
  W->>S: session.call_tool
  S-->>W: result
  W-->>G: parsed JSON
  G->>G: span (tool, agent, server, write, workspace); audit writes and errors (redacted)
  G-->>A: data
```

### Policy, in order

```python
# backend/app/mcp_client/gateway.py:232-261
    def check_policy(self, actor: str, logical: str, approval_id: Optional[str]) -> None:
        ...
        with session_scope() as s:
            st = s.get(AgentSetting, actor)
            if st is not None and not st.enabled:
                guardrail_event("action", "kill_switch", "blocked", {"agent": actor, "tool": logical})
                raise ToolNotAllowed(f"Agent '{actor}' is disabled (kill switch)")
        if not any(fnmatch.fnmatch(logical, pat) for pat in self.allowed_tools(actor)):
            guardrail_event("action", "tool_allowlist", "blocked", {"agent": actor, "tool": logical})
            audit(actor, "tool_blocked", logical, {"reason": "not in allowlist"})
            raise ToolNotAllowed(f"Agent '{actor}' is not allowed to call '{logical}'")
        if needs_approval(logical):
            if not approval_id:
                guardrail_event("action", "write_approval", "blocked", {"agent": actor, "tool": logical})
                raise ApprovalRequired(f"'{logical}' is a write action and needs a human approval")
            with session_scope() as s:
                a = s.get(Approval, approval_id)
                ok = a is not None and a.status == "approved" and (
                    logical in (a.payload or {}).get("tools", []))
                run = s.get(WorkflowRun, a.run_id) if a is not None else None
                if run is not None and run.project != active_key():
                    ok = False          # an approval given in one workspace authorises nothing in another
                payload, decision = (a.payload, a.decision) if a is not None else ({}, {})
            why = approvals.problem(approval_id, logical, payload, decision) if ok else "it does not name this action"
```

1. **Kill switch** for the actor (`AgentSetting.enabled`).
2. **Allow-list**. LLM agents get theirs from their spec's `mcp_tools` (glob patterns allowed); system actors from
   `SYSTEM_ALLOWLISTS` (`ingestion`, `api`, `connect_check`, `evals` — all read-only, lines 49-59).
3. **Approval for writes**: the `Approval` row must exist, be `approved`, **name this tool** in `payload.tools`, belong to a
   run of **the current workspace**, and match its **sealed content hash**; then it is **consumed** — usable once per tool.

This is why approvals live in the gateway, not in agent code: "an agent cannot write without an approval that names the
tool; an approval is tied to the exact content and used once" (`docs/ARCHITECTURE.md`).

### Approval sealing (`approvals.py`)

```python
# backend/app/mcp_client/approvals.py:30-57
def content_hash(payload: dict, decision: dict) -> str:
    body = json.dumps({"payload": payload or {}, "decision": decision or {}}, sort_keys=True, default=str, ensure_ascii=False)
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def seal(approval_id: str, payload: dict, decision: dict) -> None:
    with session_scope() as s:
        s.merge(ApprovalSeal(approval_id=approval_id, content_hash=content_hash(payload, decision)))


def problem(approval_id: str, tool: str, payload: dict, decision: dict) -> str:
    """Why this approval may not be used for this tool now ('' = it may)."""
    with session_scope() as s:
        sealed = s.get(ApprovalSeal, approval_id)
        if sealed is None or sealed.content_hash != content_hash(payload, decision):
            return "the approved content has changed since it was decided"
        if s.get(ApprovalUse, (approval_id, tool)) is not None:
            return "it has already been used"
    return ""


def consume(approval_id: str, tool: str) -> bool:
    try:
        with session_scope() as s:
            s.add(ApprovalUse(approval_id=approval_id, tool=tool))
        return True
    except IntegrityError:
        return False
```

When a person decides a gate, the workflow engine seals `sha256(payload + decision)` (see
[10-workflow-engine.md](10-workflow-engine.md)). If anything in the approved payload or the decision changes afterwards
(e.g. a bug draft edited after approval), the hash no longer matches and the write is refused. `ApprovalUse` has a composite
primary key `(approval_id, tool)`, so "use once" is enforced by the database's uniqueness, safe under concurrency. These two
tables are defined in this module (they register on the shared `Base`), not in `db/models.py`.

### Workspace mapping on every call

```python
# backend/app/mcp_client/gateway.py:264-277
    def call(self, actor: str, logical: str, args: Optional[dict] = None, approval_id: Optional[str] = None,
             timeout: float = 60) -> Any:
        from app.workspaces.context import mapping as workspace_mapping

        args = dict(args or {})
        args.pop("ws_context", None)                      # only the gateway decides which workspace a call is for
        self.check_policy(actor, logical, approval_id)
        server, real = resolve(logical)
        ws_map = workspace_mapping()
        run_id = args.get("run_id")
        if logical.startswith("ci.") and isinstance(run_id, str) and run_id.startswith(f"{ws_map['key']}/"):
            args["run_id"] = run_id.split("/", 1)[1]      # stored with a workspace prefix when two repos share a run id
        if needs_approval(logical) and not approvals.consume(approval_id, logical):
            raise ApprovalRequired(f"Approval {approval_id} has already been used for '{logical}'")
```

A caller (or a model steering an agent) can never choose the workspace: any `ws_context` argument is dropped and replaced by
the gateway's own mapping. One server process therefore serves all workspaces.

### Concurrency model

The gateway runs **one asyncio event loop on a daemon thread** (`mcp-gateway`). Each server has a `_ServerWorker` task that
owns its `ClientSession` and processes a queue, because anyio requires a session's async context to be entered and exited in
the same task. Sync callers submit with `run_coroutine_threadsafe` and wait with a timeout. Workers restart lazily when they
error; `reset()` (after Connections change) stops them so the next call starts processes with the new environment;
`shutdown()` stops everything at app exit. Workers detect which tools accept `ws_context` from their input schemas.

### Audit and tracing

Every call is a `tool` span (agent, server, write flag, workspace). **Writes and errors** are audited as `tool_call` with
arguments and result truncated to 600 chars and **redacted** (`_clean`), plus the approval id and workspace. Tool results that
contain `{"error": …}` mark the span failed so traces show it.

## 8.3 The servers (`mcp-servers/`)

Each is a standalone stdio MCP server built with the MCP Python SDK v2 (`from mcp.server.mcpserver import MCPServer`),
started on demand by the gateway with the API's environment and `cwd` = repo root.

### Shared helpers

* `_common.workspace_tools(app)` (`_common.py:50-76`) wraps every `@app.tool()` so it accepts an extra keyword-only
  `ws_context` argument and stores it in a contextvar for the call. Tools read the mapping with `ws_value(field, env)`;
  **only standalone scripts/tests fall back to env** (CLAUDE.md rule 15: servers must not read project/repo settings from
  env at import).
* `_http.safe_tools(app)` converts exceptions into `{"error": <real reason>}` because the MCP layer would otherwise reduce
  them to "Error executing tool x".
* `_http.Api` is a small httpx client with plain-language HTTP hints and TLS via `REAL_TOOLS_CA_BUNDLE` or the OS store.
  Also: `html_to_text`/`text_to_storage` for Confluence, `parse_acceptance_criteria` (finds `AC-1:` lines or bullets under an
  "Acceptance criteria" heading) and `strip_ac_block`.

### `atlassian_cloud.py` — Jira and Confluence Cloud

| Tool | Kind | Notes |
|---|---|---|
| `jira_get_issue(key)` | read | normalized issue with description, ACs, module (components/labels), comments |
| `jira_search(query, type, module, status, limit)` | read | enhanced JQL `/search/jql` |
| `jira_list_all(project, updated_since_minutes)` | read | sync; relative JQL (`updated >= -Nm`) avoids time-zone traps; capped at 1000 |
| `jira_add_comment(key, body, author)` | **write, approval** | the analysis comment on a story |
| `jira_create_issue(summary, description, type, priority, module, labels)` | **write, approval** | bug filing; retries without priority or as Task+`bug` label when the project lacks them |
| `confluence_search(query, updated_since_minutes)` | read | Confluence v2 pages in the workspace's space |
| `confluence_get_page(page_id)` | read | |

Cross-workspace protection at the server too:

```python
# mcp-servers/atlassian_cloud.py:51-55
def _own(key: str) -> str:
    """An issue key from another project is refused, so one workspace cannot read or change another's tickets."""
    if ws() is not None and key.split("-")[0].upper() != jira_project().upper():
        raise ApiError(f"{key} does not belong to Jira project {jira_project()}")
    return key
```

### `github_actions_ci.py` — GitHub Actions

"Nothing has to be installed or reachable from the internet: the pipeline runs on GitHub's machines and QAForge *polls* this
API." Evidence comes from the artifact each workflow uploads: `junit.xml` plus `reports/dom/<test>.html` DOM snapshots.

| Tool | Kind | Notes |
|---|---|---|
| `ci_list_runs(pipeline)` | read | discovers every workflow (inventory) and the last 8 runs of each, even runs without test results |
| `ci_get_run(run_id)` | read | run + every test result; `evidence` = reported / pending / reason none |
| `ci_get_test_evidence(run_id, test)` | read | error, log tail, history, retries, DOM of this run **and the last passing run**, run URL |
| `ci_get_test_history(test, limit, run_id)` | read | pass/fail history (oldest first) |
| `ci_get_coverage(run_id)` | read | `coverage.xml` (Cobertura) or `lcov.info` from a `coverage*`/`report*` artifact |
| `ci_rerun_job(run_id, reason, tests, latest_revision)` | write, **auto-allowed** | rerun failed jobs at the same revision (once per attempt, receipt file) or dispatch on the branch; refuses runs without a test report |
| `ci_quarantine_test(test, reason)` | **write, approval** | commits the test to `quarantine.json` on the branch; the repo's conftest skips listed tests; reversible |

JUnit parsing (`_parse_junit`, lines 143-169) handles namespaces, failure vs error vs skipped, durations, and links results to
QAForge cases through `[case:<id>]` in the test name or a `qaforge_case` property. Each result gets a stable identity hash
(artifact, report, class, file, name, occurrence), so parametrised duplicates stay distinct. Artifacts are size-capped
(25 MB per report, 100 MB per run, 8 MB per file) and results cached on disk under `data/mock_state/gha_cache`.

### `code_local.py` — the workspace's repository

Works on the workspace's folder (`ws_value("source_path", "CODE_REPO_PATH")`, normally QAForge's managed clone).

| Tool | Kind | Notes |
|---|---|---|
| `code_list_files()` | read | text source files, skipping `.git`, `node_modules`, venvs, build output |
| `code_read_file(path, ref)` | read | working tree (path must stay inside the repo, `_safe`) or `git show <ref>:<path>` |
| `code_search(pattern, limit)` | read | regex across files |
| `code_get_diff(base, head)` | read | refs starting with `-` refused (`_ref`: "--output=<file> writes anywhere") |
| `code_recent_commits(limit)` | read | |
| `code_create_branch_with_patch(branch, files, message)` | **write, approval** | commits files onto a new local branch **without touching the working tree** (temporary `GIT_INDEX_FILE`, `hash-object`, `commit-tree`, `update-ref`) and saves a `.patch` |
| `code_publish_branch_pr(branch, title, body, base)` | **write, separate approval** | pushes the branch and opens a PR |

`code_publish_branch_pr` (lines 190-266) is the most guarded tool in the system:

* only branches starting with `qaforge/`, never the base branch, never `--force`;
* `origin` must be exactly the workspace's `owner/name` (not a look-alike such as `owner/name-copy`);
* the branch must differ from the base; **changes under `.github/workflows/` are refused** ("CI definitions must not be
  changed by QAForge"; the token has no Workflows permission anyway);
* git ≥ 2.31 so the token can be passed through `GIT_CONFIG_*` env entries, never argv, `.git/config` or logs (`_auth_env`);
  credential helpers are switched off;
* an already-open PR for the branch is returned instead of opening another; a 422 race is resolved the same way;
* every message is scrubbed of the token (raw and Base64) and of URL credentials.

### Playwright (optional)

Microsoft's official `@playwright/mcp` via `npx`, headless and isolated, enabled by `PLAYWRIGHT_MCP_ENABLED=true`. Its tools
pass through as `browser.browser_navigate`, `browser.browser_snapshot`, etc.; `connect_check` uses them to verify the browser.
