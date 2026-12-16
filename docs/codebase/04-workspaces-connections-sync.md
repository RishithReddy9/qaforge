# 4. Workspaces, connections and sync

Packages: `backend/app/workspaces/` (`context.py`, `middleware.py`, `service.py`, `repo.py`), `backend/app/connections/`
(`store.py`, `persistence.py`, `discover.py`), `backend/app/sync/service.py`, `backend/app/work/settings.py`.
Routes: `backend/app/api/workspace_routes.py`, `backend/app/api/connections_routes.py`. Frontend: `frontend/app/connections/*`
(the Setup wizard), `frontend/app/components/WorkspaceSwitcher.tsx`, `frontend/app/components/SyncPanel.tsx`.

## 4.1 What a workspace is

A workspace is one team's slice of QAForge. **Its key is a Jira project key**, and that key is what the `project` column
of every other table holds:

```python
# backend/app/db/models.py:590-604
class Workspace(Base):
    """One team's slice of QAForge: a Jira project and everything that belongs with it, saved together.
    `key` IS the Jira project key, and is what the `project` column of every other table holds."""
    __tablename__ = "workspaces"
    key: Mapped[str] = mapped_column(String(20), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    confluence_space: Mapped[str] = mapped_column(String(60), default="")
    testrail_project: Mapped[str] = mapped_column(String(200), default="")     # unused (TestRail was removed); columns are never dropped
    github_repo: Mapped[str] = mapped_column(String(200), default="")
    github_workflow: Mapped[str] = mapped_column(String(120), default="")
    github_branch: Mapped[str] = mapped_column(String(120), default="")
    source_path: Mapped[str] = mapped_column(String(500), default="")
```

The **mapping** (`MAPPING_FIELDS = confluence_space, github_repo, github_workflow, github_branch, source_path`) tells every
MCP tool call which Confluence space, repository, workflow and branch to use. A workspace is *configured* when the
Confluence space, GitHub repository and branch are set (`REQUIRED_MAPPING`, `service.py:21-22`); only configured workspaces
are synced and polled. The application address under test is stored separately in `data/workspace_app_urls.json`
(`context.app_url`), and per-workspace switches (critical modules, "keep data internal", online-eval sampling percent) in
`WorkspaceSetting` via `work/settings.py`.

## 4.2 How the active workspace is decided — never trusted from the browser

```mermaid
sequenceDiagram
  participant B as Browser (localStorage qaforge.workspace)
  participant M as WorkspaceMiddleware
  participant H as Route handler
  B->>M: X-QAForge-Workspace: PAY
  M->>M: access_for(): admin → everything; else keys_for(user) from workspace_members
  alt not a member
    M-->>B: 403 workspace_forbidden (+ guardrail_event)
    B->>B: forget remembered workspace, reload
  else member
    M->>H: contextvar Access(active=PAY)
    H->>H: key = context.current()
    H->>H: obj = load by id; context.check(obj.project) → 404 if not allowed
  end
```

```python
# backend/app/workspaces/middleware.py:20-47
def access_for(request: Request, requested: str) -> context.Access:
    from app.governance.roles import resolve_user, role_of

    user = resolve_user(request)
    if not settings.auth_enabled:
        everything, keys = True, set()
    elif role_of(user) == "admin":
        everything, keys = True, set()
    else:
        everything, keys = False, service.keys_for(user)

    active = requested if requested and (everything or requested in keys) and service.is_configured(requested) else None
    return context.Access(user=user, keys=frozenset(keys), everything=everything, active=active)


class WorkspaceMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        ...
        requested = request.headers.get(HEADER, "").strip().upper()[:20]
        exempt = path.startswith(EXEMPT)
        acc = access_for(request, requested if not exempt or path == "/api/workspaces" else "")
        if requested and not exempt and not acc.allows(requested):
            guardrail_event("action", "workspace_membership", "blocked", {"user": acc.user, "workspace": requested, "path": path})
            return JSONResponse({"detail": "You are not a member of that workspace.", "code": "workspace_forbidden"}, status_code=403)
        with context.request_access(acc):
            return await call_next(request)
```

The rules handlers follow (CLAUDE.md rule 14):

* **Read the workspace with `context.current()`**, never from a request body or query string. It raises 409 when nothing is
  selected (`context.py:65-71`).
* **Check every object found by id with `context.check(obj.project)`**. It raises **404, not 403**, so ids from other
  workspaces cannot be probed (`context.py:74-80`).
* The active key lives in a `contextvars.ContextVar`, so it follows the request through async code and threads started with
  copied contexts. Background jobs set it with `context.use(key)`; inside a workflow the running `RunContext.project` wins
  (`active_key`, `context.py:54-58`).
* Every new endpoint that touches project data needs a membership test in `backend/tests/test_workspaces.py`.

`EXEMPT` paths (`/api/auth/`, `/api/workspaces`, `/api/connections`, `/api/setup/`) work without a workspace, so a browser
that still remembers a workspace the person lost can recover. The frontend reacts to `workspace_forbidden` by clearing the
remembered key and reloading (`frontend/app/lib/api.ts:48-51`).

### The mapping is sent with every tool call

MCP servers must not read project or repository settings from env at import (rule 15). The gateway sends the active
workspace's mapping with each call; the server reads it with `ws_value()` (see
[08-mcp-gateway-and-servers.md](08-mcp-gateway-and-servers.md)). `context.mapping()` builds that dict and, when a workspace
has a GitHub repository but no source folder, points `source_path` at QAForge's own clone:

```python
# backend/app/workspaces/context.py:83-102
def mapping(key: Optional[str] = None) -> dict:
    ...
    key = key or active_key()
    out = {"key": key, "jira_project": key, **{f: "" for f in MAPPING_FIELDS},
           "managed_source": False}
    ...
    if out["github_repo"] and not out["source_path"]:
        from app.workspaces.repo import managed_dir
        out["source_path"], out["managed_source"] = str(managed_dir(key, out["github_repo"])), True
    return out
```

## 4.3 Creating and editing workspaces (`workspaces/service.py`)

Admin only (`require_role(request, "admin_actions")`). `create()` (`service.py:132-150`):

1. Key must match `^[A-Z][A-Z0-9_]{1,19}$`.
2. `_validate` checks formats (`owner/name` repo, branch ref without `..`, workflow file name, Confluence space key) and, for a
   chosen `source_path`, that it is inside an allowed folder (`onboarding.service.check_path`).
3. `_require_mapping` — Confluence space, repo and branch are mandatory.
4. `_check_exists` — with real systems connected, **every picked value must exist there** (Jira project, Confluence space,
   GitHub repo via `connections.discover`), so a typo cannot silently point a workspace at nothing or at someone else's project.
5. Insert, store the app URL, audit `workspace_created`.

The route then immediately starts a full sync (`workspace_routes.py:75-81`). `update()` keeps unspecified fields, requires a
new branch when the repository changes, re-validates and re-syncs. `set_members()` replaces the member list (refusing unknown
users unless a trusted SSO proxy supplies identities) and audits who was added/removed.

`choices()` feeds the Setup wizard dropdowns from live Jira/Confluence/GitHub lists; a system that cannot be reached reports
why instead of failing the page.

### Set-up health checklist

`health()` (`service.py:236-289`, `GET /api/setup/health`) returns an ordered checklist the Setup page shows: model provider
configured, Jira and GitHub connected, at least one configured workspace, and per workspace: mapping complete, CI workflows
detected (optional), whether the repository's tests read `quarantine.json` (optional; otherwise quarantining has no effect),
code downloaded, application described (optional), members, and last sync status. `ready` is true when every *required* item
is ok.

## 4.4 QAForge's own clone of the repository (`workspaces/repo.py`)

When a workspace has a GitHub repository and no folder of its own, QAForge clones it under `data/repos/<KEY>/<owner>__<repo>`
and updates it on every sync. Security choices, all in this file:

* **The token never appears on a command line or in `.git/config`.** It is passed through `GIT_CONFIG_COUNT`/`GIT_CONFIG_KEY_n`
  environment entries as an `http.<host>.extraHeader` Basic auth header:

```python
# backend/app/workspaces/repo.py:46-56
def _env(url: str) -> dict:
    entries = [("credential.helper", ""), ("core.symlinks", "false")]
    token = os.getenv("GITHUB_ACTIONS_TOKEN", "")
    parts = urlparse(url)
    if token and parts.scheme in ("http", "https"):
        basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
        entries.append((f"http.{parts.scheme}://{parts.netloc}/.extraHeader", f"Authorization: Basic {basic}"))
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never", "GIT_CONFIG_COUNT": str(len(entries))}
```

* **Repository content is untrusted**: `core.symlinks=false` checks symlinks out as plain files, so a repo cannot point at
  files on the server.
* Error text is scrubbed of the token and of `user@` URL credentials (`_scrub`).
* `_remove` refuses to delete anything outside `data/repos` (rule 19: never write to or reset a folder a person chose).
* `ensure()` fetches, then `checkout --force -B <branch> origin/<branch>`, so the copy always equals GitHub; local
  `qaforge/*` branches waiting to be pushed survive. Old clones of a repository the workspace no longer uses are removed.
* The folder name includes the repository, so switching repository can never show the old one's code.

## 4.5 Connections (`connections/`)

Jira/Confluence and GitHub credentials can be set in `.env` **or** typed on the Setup page. Saved values win and are applied
live.

```python
# backend/app/connections/store.py:15-18
SYSTEMS: dict[str, dict[str, str]] = {
    "jira": {"ATLASSIAN_SITE_URL": "text", "ATLASSIAN_EMAIL": "text", "ATLASSIAN_API_TOKEN": "secret"},
    "github": {"GITHUB_ACTIONS_TOKEN": "secret"},
}
```

* **Secrets are write-only.** `status()` reports `{"set": true, "source": "saved"|"env"|"empty"}` for a secret, never its
  value. A blank secret field keeps what is saved; `__clear__` deletes it (`_clean`, `store.py:54-66`).
* **Encrypted at rest.** `persistence.write` encrypts `ATLASSIAN_API_TOKEN` and `GITHUB_ACTIONS_TOKEN` with the same Fernet key
  as MFA secrets, writes `{"version": 1, "values": …}` to a temp file, `fsync`s and atomically `os.replace`s it
  (`persistence.py:44-60`). An old plaintext file is migrated on first read. If decryption fails (wrong key), a
  `ConnectionStoreError` becomes a 503 rather than silently running unconnected.
* **Applied live.** `apply_live()` updates `os.environ` and calls `mcp_gateway.reset()`, so MCP server processes restart with
  the new credentials on their next use (`store.py:90-94`). Audit records the *names* of changed keys only.
* **Discovery** (`discover.py`) makes read-only calls so people pick from lists: Jira projects (paged), Confluence spaces
  (v2 API, paged), GitHub repos (with `can_push`), workflows, branches. Every URL host goes through `netguard.guard_host`; TLS
  uses `REAL_TOOLS_CA_BUNDLE` or the OS store; HTTP errors are explained in plain language (`_explain`, status hints).
  `test(system, values)` answers "does this work?" without saving — e.g. "token works; 12 repo(s) visible; owner/app is visible
  but the token cannot push (needs Contents: Read and write)".

Endpoints (`connections_routes.py`): `GET /api/connections` (status), `PUT /api/connections` (save, admin),
`POST /api/connections/test/{jira|github}`, `POST /api/connections/discover/{jira_projects|confluence_spaces|github_repos|github_workflows|github_branches}`.

## 4.6 Sync (`sync/service.py`)

Sync brings each workspace's outside world into QAForge: the code, Jira issues, Confluence pages, the test library index,
CI runs and coverage. It runs on start-up, then every `SYNC_INTERVAL_MINUTES` (default 15, `0` = off), and on demand from
Operations → Sync (leads/admins).

```mermaid
flowchart TD
  T[trigger: startup / schedule / manual] --> L{per-workspace lock free?}
  L -- no --> X[already_running]
  L -- yes --> SR[insert sync_runs row]
  SR --> A1[repo.ensure: clone/fetch code]
  A1 --> A2[ingest_all key, since_minutes<br/>Jira, Confluence, library, code → chunks]
  A2 --> A3[sync_ci: CI inventory, runs, results, coverage]
  A3 --> A4[close_fixed_bugs]
  A4 --> E{errors?}
  E -- yes, attempt<3 --> B[sleep 5s·2^n] --> A1
  E -- no --> OK[status ok: cursor moves]
  E -- yes, 3 attempts --> F[status failed: cursor stays]
  OK --> AU[audit workspace_synced]
  F --> AU2[audit workspace_sync_failed]
```

Design points:

* **Incremental with overlap.** The cursor is the `started_at` of the newest *successful* run; the next sync asks for changes
  since then plus `OVERLAP_MINUTES = 3` ("clocks differ, and re-indexing unchanged content costs nothing") (`service.py:92-94`).
  A sync with any error never moves the cursor, so nothing is skipped.
* **One at a time per workspace**: a non-blocking `threading.Lock` per key; a second request returns `already_running`
  rather than queueing (`run_sync`/`start`, lines 63-89).
* **Retries with exponential backoff**: 3 attempts, `SYNC_RETRY_BASE_S * 2^(attempt-1)`.
* **Traced**: each sync runs inside `run_context(RunContext(..., workflow="workspace_sync"))` and a `span`, so its LLM/tool
  activity (e.g. embeddings) is attributed (see [15](15-reports-metrics-observability.md)).
* History is kept for 30 days; `recover_interrupted()` fails runs left `running` by a restart.
* Code is fetched *first*, so the freshly pulled code is what gets indexed.

What `ingest_all` does is in [05-rag.md](05-rag.md); `sync_ci` and `close_fixed_bugs` are in
[13-ci-results-and-triage.md](13-ci-results-and-triage.md).

Endpoints: `GET /api/sync` (status + history for the current workspace), `POST /api/sync {full}`.
