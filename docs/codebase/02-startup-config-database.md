# 2. Startup, configuration and the database

This section covers the process that every other part runs inside: `backend/app/main.py`, `backend/app/core/` and
`backend/app/db/`.

## 2.1 The FastAPI process (`backend/app/main.py`)

`uvicorn app.main:app` (run from `backend/`) starts one Python process that holds the API, three background threads and
the LangGraph workflow engine. There is no separate worker or queue: background work runs in daemon threads inside the API
process, which is why the deployment is a single `api` container (see [19-deployment-scripts-ci.md](19-deployment-scripts-ci.md)).

### Startup order (`lifespan`)

```python
# backend/app/main.py:91-108
@asynccontextmanager
async def lifespan(_: FastAPI):
    from app.workflows import manual_bug  # noqa: F401  (registers the workflow, so its approvals can resume after a restart)
    setup_logging()
    init_db()
    bootstrap_from_env()
    pricing.backfill()
    sync.recover_interrupted()
    engine.recover_interrupted()
    log.info("QAForge starting")
    # fetches Jira, Confluence, code and CI for every workspace now, then every SYNC_INTERVAL_MINUTES
    threading.Thread(target=sync.scheduler, args=(_stop,), name="sync-scheduler", daemon=True).start()
    threading.Thread(target=_housekeeping, daemon=True).start()
    threading.Thread(target=_ci_poller, daemon=True).start()
    yield
    _stop.set()
    from app.mcp_client.gateway import mcp_gateway
    mcp_gateway.shutdown()
```

| Step | What it does | Where |
|---|---|---|
| import of `app.workflows.*` (line 37) | Each workflow module calls `engine.register(...)` at import, so the engine knows how to resume them | [10-workflow-engine.md](10-workflow-engine.md) |
| `setup_logging()` | JSON-ish log format, optional Azure Monitor / Langfuse exporters | [15-reports-metrics-observability.md](15-reports-metrics-observability.md) |
| `init_db()` | `create_all` + the tiny column upgrade in `migrations.py` | below |
| `bootstrap_from_env()` | Creates the first admin from `QAFORGE_ADMIN_USER`/`QAFORGE_ADMIN_PASSWORD` if there are no users | [03-auth.md](03-auth.md) |
| `pricing.backfill()` | Prices old `llm_calls` rows that were recorded before a price existed | [06-llm-gateway.md](06-llm-gateway.md) |
| `sync.recover_interrupted()` | Marks `sync_runs` left `running` by a crash as `failed` | [04-workspaces-connections-sync.md](04-workspaces-connections-sync.md) |
| `engine.recover_interrupted()` | Marks workflow runs that were mid-step (not waiting at a gate) as failed | [10-workflow-engine.md](10-workflow-engine.md) |

### The three background threads

```mermaid
flowchart LR
  subgraph api[uvicorn process]
    S[sync.scheduler<br/>every SYNC_INTERVAL_MINUTES] --> ING[repo.ensure → ingest_all → sync_ci → close_fixed_bugs]
    C[_ci_poller<br/>every CI_POLL_SECONDS] --> P1[poll_ci_once: new finished runs → triage]
    C --> P2[pulls.poll: PR state]
    C --> P3[announce_waiting / snapshot_stories]
    H[_housekeeping<br/>hourly] --> R[registry.sync_registry]
    H --> A[audit_seal.seal]
    H --> RT[retention.purge daily]
  end
```

* **`_ci_poller`** (`main.py:46-70`). Cloud CI cannot call QAForge (no webhooks by design), so QAForge polls. For every
  *configured* workspace that has a GitHub repository it runs `poll_ci_once` (new CI runs → failures → automatic triage, see
  [13-ci-results-and-triage.md](13-ci-results-and-triage.md)) and `pulls.poll` (pull request state, see
  [12-automation-and-pull-requests.md](12-automation-and-pull-requests.md)). Each job is wrapped in `wsx.use(key)` so it runs
  in the right workspace, and its success/failure is reported to the Operations page via `work.job_ok`/`work.job_failed`.
  Then it posts "waiting for you" notices and snapshots story hashes (changed stories flag their test cases for review).
* **`_housekeeping`** (`main.py:73-88`). Hourly: detect changes to governed artifacts (prompts, specs, `models.yaml`,
  `policy.yaml`, eval thresholds, golden sets), seal the audit hash chain, and once a day purge old traces when
  `retention_autorun` is on. See [16-governance.md](16-governance.md).
* **`sync.scheduler`** is described in [04-workspaces-connections-sync.md](04-workspaces-connections-sync.md).

### Middleware order

Starlette runs the middleware added *last* first. The order is deliberate:

```python
# backend/app/main.py:111-131
app = FastAPI(title="QAForge API", version="1.0.0", lifespan=lifespan)
app.add_middleware(WorkspaceMiddleware)   # innermost: runs after sign-in, enforces workspace membership
app.add_middleware(AuthMiddleware)        # runs inside CORS, so its 401s still carry the CORS headers
app.add_middleware(CORSMiddleware, allow_origins=[settings.frontend_origin, "http://127.0.0.1:3000"], allow_credentials=True,
                   allow_methods=["*"], allow_headers=["*"])


@app.middleware("http")                     # added last = outermost: sees every request, including refused ones
async def request_log(request: Request, call_next):
```

```mermaid
flowchart LR
  B[Browser] --> L[request_log<br/>X-Request-ID, access log] --> CORS --> AUTH[AuthMiddleware<br/>session cookie, MFA stage, CSRF] --> WS[WorkspaceMiddleware<br/>X-QAForge-Workspace membership] --> R[Routers]
```

`request_log` logs one line per request (method, path, status, ms, user, workspace) and drops routine `GET /api/approvals`
polls to DEBUG so the log is not flooded by the browser's polling.

### Error mapping

Domain exceptions become HTTP codes in one place (`main.py:134-146`):

| Exception | Status | Meaning |
|---|---|---|
| `AuthError` | its own status (401/403/409/422/423/429) | sign-in problems, see [03-auth.md](03-auth.md) |
| `SafetyUnavailable`, `ConnectionStoreError`, `SearchUnavailable` | 503 | a required managed safety service, the encrypted connection store, or Azure AI Search is unavailable — fail closed |
| `ContentBlocked` | 422 | the LLM gateway refused the input/output (guardrail), see [07-safety-and-guardrails.md](07-safety-and-guardrails.md) |

### Routers

`main.py:149-158` includes ten routers. Each one is documented with its feature; the full endpoint list is in
[20-api-reference.md](20-api-reference.md).

| Router | File | Prefix / area |
|---|---|---|
| `auth_router` | `api/auth_routes.py` | `/api/auth/*` sign-in, MFA, users, sessions |
| `router` | `api/routes.py` | the core product: stories, runs, approvals, cases, triage, Ask, safety, evals, agents |
| `gov_router` | `api/governance_routes.py` | `/api/governance/*` registry, changes, audit, retention, release sign-off; `/api/safety/*` agent controls and red-team |
| `conn_router` | `api/connections_routes.py` | `/api/connections/*` Jira/GitHub credentials and pickers |
| `gate_router` | `api/gate_routes.py` | `/api/gate/*` test evidence |
| `onboarding_router` | `api/onboarding_routes.py` | `/api/onboarding/*` application profile |
| `report_router` | `api/report_routes.py` | `/api/reports/*` downloadable reports |
| `workspace_router` | `api/workspace_routes.py` | `/api/workspaces/*`, `/api/setup/*` |
| `case_router` | `api/case_routes.py` | `/api/tests` test library, `/api/tests/results` |
| `work_router` | `api/work_routes.py` | `/api/work/*` My work, notices, assignments, story status; `/api/cycles/*`; `/api/workspace-settings`; `/api/health/details` |

## 2.2 Configuration (`backend/app/core/config.py`)

All settings come from environment variables, loaded once from the repo-root `.env`:

```python
# backend/app/core/config.py:11-25
ROOT_DIR = Path(__file__).resolve().parents[3]          # repo root (qaforge/)
BACKEND_DIR = ROOT_DIR / "backend"
APP_DIR = BACKEND_DIR / "app"

if not os.getenv("QAFORGE_SKIP_DOTENV"):          # the test suite sets this so a real .env never leaks into tests
    load_dotenv(ROOT_DIR / ".env", override=False)
...
# the tool-server registry selects on these; the real systems are the only choice
os.environ["ATLASSIAN_MODE"] = "cloud"
os.environ["CI_MODE"] = "github"
```

Design decisions:

* **One frozen-at-import `Settings` dataclass** (`config.py:52-149`) with `default_factory` lambdas, so tests can set env
  vars before import. `override=False` means a real environment variable (Docker, Key Vault) beats `.env`.
* **No mock modes.** `ATLASSIAN_MODE` and `CI_MODE` are forced to the real systems; whether a system is *connected* is a
  read-only property (`atlassian_mode`/`ci_mode`, lines 132-138) derived from the presence of credentials.
* **Saved connections override `.env`.** At the end of import `_apply_saved_connections()` (lines 153-166) decrypts
  `data/connections.json` and copies the four connection keys into `os.environ`. This is how credentials typed on the Setup
  page survive restarts (see [04-workspaces-connections-sync.md](04-workspaces-connections-sync.md)).
* **TLS is never silently off.** `QAFORGE_INSECURE_TLS` exists only as an explicit hackathon opt-in (`config.py:35-42`);
  the normal path behind a company proxy is the OS trust store via `truststore` or a CA bundle variable.

Setting groups (names are the env vars; see `.env.example` for the full annotated list):

| Group | Variables | Used by |
|---|---|---|
| General | `QAFORGE_DATA_DIR`, `FRONTEND_ORIGIN`, `LOG_LEVEL` | data folder (DB, checkpoints, repos, keys), CORS, redirects after Entra sign-in |
| Model providers | `GENAILAB_*`, `AZURE_FOUNDRY_*`, `AZURE_DEPLOYMENT[_TIER]`, `GROQ_*`, `GEMINI_*`, `ALLOW_EXTERNAL_FALLBACK`, `LLM_TIMEOUT_S`, `LLM_CACHE_ENABLED` | LLM gateway |
| Guardrails | `GUARDRAIL_PROVIDER`, `CONTENT_SAFETY_*`, `AZURE_LANGUAGE_*`, `AZURE_PII_*`, `PII_ENGINE`, `NEMO_POLICY_*`, `QAFORGE_REQUIRE_MANAGED_SAFETY` | safety layer |
| Budgets | `RUN_TOKEN_BUDGET` (400k), `RUN_STEP_BUDGET` (60), `TRIAGE_CONFIDENCE_THRESHOLD` (0.7) | workflow engine, triage |
| Integrations | `CI_POLL_SECONDS`, `CI_AUTO_TRIAGE_HOURS`, `SYNC_INTERVAL_MINUTES`, `PLAYWRIGHT_MCP_ENABLED`, `MAX_BLOCKING_QUESTIONS`, `PROJECT_CONTEXT_FILE` | pollers, MCP, clarification |
| Governance | `GOV_ENVIRONMENT` (demo/production), `GOV_ENFORCE_ROLES`, `GOV_TRUST_PROXY_USER`, `GOVERNANCE_POLICY_FILE` | roles, readiness |
| Sign-in | `QAFORGE_AUTH`, `QAFORGE_SECRET_KEY`, `QAFORGE_COOKIE_SECURE`, `QAFORGE_COOKIE_SAMESITE`, `QAFORGE_BOOTSTRAP_TOKEN`, `QAFORGE_ADMIN_USER/PASSWORD`, `ENTRA_*` | auth |
| Connections | `ATLASSIAN_SITE_URL`, `ATLASSIAN_EMAIL`, `ATLASSIAN_API_TOKEN`, `GITHUB_ACTIONS_TOKEN`, `REAL_TOOLS_CA_BUNDLE` | MCP servers, discovery |
| Retrieval | `AZURE_SEARCH_*` | RAG |
| Observability | `APPLICATIONINSIGHTS_CONNECTION_STRING`, `LANGFUSE_*` | traces |
| Isolated tests | `QAFORGE_ISOLATED_TEST_IMAGE` | running generated tests in Docker |

### `core/netguard.py`

A small SSRF guard used before any outbound call to a URL a person typed (Jira site, GitHub API):

```python
# backend/app/core/netguard.py:12-20
def guard_host(host: str) -> None:
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        return                                        # unresolved here (e.g. VPN-only name): the call will report it
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_link_local or ip.is_multicast or ip.is_unspecified:
            raise BlockedHost(f"{host} resolves to a link-local/metadata address and is not allowed")
```

Link-local covers `169.254.169.254`, the Azure/AWS instance metadata service, which is the classic SSRF target on a cloud VM.

## 2.3 The database (`backend/app/db/`)

### Engine and sessions (`db/session.py`)

SQLite in WAL mode, through SQLAlchemy only (so Postgres can replace it later):

```python
# backend/app/db/session.py:12-41
engine = create_engine(
    f"sqlite:///{settings.db_path}",
    connect_args={"check_same_thread": False, "timeout": 30},
    future=True,
)


@event.listens_for(engine, "connect")
def _sqlite_pragmas(dbapi_conn, _):  # pragma: no cover - trivial
    cur = dbapi_conn.cursor()
    cur.execute("PRAGMA journal_mode=WAL")
    cur.execute("PRAGMA foreign_keys=ON")
    cur.execute("PRAGMA synchronous=NORMAL")
    cur.close()


SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, future=True)


@contextmanager
def session_scope() -> Iterator[Session]:
    s = SessionLocal()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()
```

* WAL lets the API threads read while a sync or workflow thread writes; `timeout: 30` waits for the write lock instead of
  failing.
* `expire_on_commit=False` means returned ORM objects stay readable after the `with` block — the code style throughout is
  "open a short `session_scope()`, copy what you need into a dict, return the dict".
* Three SQLite files live in the data folder: `qaforge.db` (everything here), `checkpoints.db` (LangGraph checkpoints, see
  [10-workflow-engine.md](10-workflow-engine.md)) and the FTS5/vector tables inside `qaforge.db` (see [05-rag.md](05-rag.md)).

### Schema evolution rule (`db/migrations.py`)

`init_db()` calls `Base.metadata.create_all(engine)` — which **creates missing tables but never alters existing ones** — then
`upgrade()`:

```python
# backend/app/db/migrations.py:7-15
def upgrade(engine) -> None:
    # Serialize startup migrations so concurrent starts cannot add the same column twice.
    with engine.begin() as conn:
        conn.execute(text("BEGIN IMMEDIATE"))
        columns = {row[1] for row in conn.execute(text("PRAGMA table_info(ask_evaluations)"))}
        if columns and "judge_status" not in columns:
            conn.execute(text("ALTER TABLE ask_evaluations ADD COLUMN judge_status VARCHAR(20) NOT NULL DEFAULT 'unsampled'"))
        if columns and "relevancy" not in columns:
            conn.execute(text("ALTER TABLE ask_evaluations ADD COLUMN relevancy FLOAT"))
```

The project rule (CLAUDE.md rule 9) is **only add new tables; never rename or alter columns**. This is why, for example,
`workspaces.testrail_project` still exists although TestRail was removed (`models.py:597`), and why new features (Entra
identities, cycles, notices) arrive as new tables rather than new columns. The two `ALTER TABLE ADD COLUMN` lines are the only
exception and are additive.

`db/base.py` gives every model a `Base`, a naive-UTC `utcnow()` and `new_id(prefix)` → `"<prefix><12 hex>"`, so every id
tells you its table (`run_…`, `apr_…`, `tc_…`, `usr_…`).

### Tables (`db/models.py`)

`models.py` holds every table (≈60 classes). They group as follows; each group is explained in its feature section.

```mermaid
erDiagram
  Workspace ||--o{ WorkspaceMember : has
  Workspace ||--o{ Requirement : "project = key"
  Requirement ||--o{ TestCase : requirement_id
  Requirement ||--o{ Assumption : ""
  Requirement ||--o{ TestCondition : ""
  WorkflowRun ||--o{ AgentRun : run_id
  WorkflowRun ||--o{ LLMCall : run_id
  WorkflowRun ||--o{ Approval : run_id
  WorkflowRun ||--o{ TestCase : run_id
  WorkflowRun ||--o{ Script : run_id
  TestRun ||--o{ TestResult : ""
  TestResult ||--o{ Failure : ""
  Failure ||--o| Defect : ""
  TestCase ||--o{ TestExecution : ""
  TestCase ||--o{ CaseAutomation : ""
  TestCycle ||--o{ CycleCase : ""
  User ||--o{ AuthSession : username
  User ||--o| ExternalIdentity : username
```

| Group | Tables (class → table) | Section |
|---|---|---|
| Domain: stories and tests | `Requirement`→`requirements`, `Assumption`→`assumptions`, `TestCondition`→`test_conditions`, `TestCase`→`test_cases`, `TestDataSet`→`test_datasets`, `Script`→`scripts`, `CaseCodeRef`→`case_code_refs` | [11](11-story-to-tests.md) |
| CI and failures | `TestRun`, `CIInventory`→`ci_workflow_inventory`, `CIRunDetail`→`ci_run_details`, `TestResult`, `Failure`, `Defect`, `QuarantinedTest`, `CoverageReport` | [13](13-ci-results-and-triage.md) |
| Runtime and traces | `WorkflowRun`, `AgentRun`, `LLMCall`, `LLMCacheEntry`→`llm_cache`, `Approval`, `AuditEvent`, `GuardrailEvent`, `Span` | [06](06-llm-gateway.md), [10](10-workflow-engine.md), [15](15-reports-metrics-observability.md) |
| Evals and feedback | `Feedback`, `AskEvaluation`, `OnlineEvalScore`, `DeepEvalRun`, `EvalResult` | [17](17-evals.md) |
| Memory and knowledge | `TeamMemory`, `Episode`, `TraceLink`, `AgentSetting` | [09](09-agents.md) |
| Governance | `RegistryItem`→`gov_registry`, `ChangeRecord`→`gov_changes`, `ChangeEvidence`, `ReleaseSignoff`, `AuditSeal`→`gov_audit_seals` | [16](16-governance.md) |
| Onboarding and evidence | `AppProfile`→`app_profiles`, `GateRun`→`gate_runs` | [14](14-test-evidence-and-coverage.md) |
| Identity | `User`, `AuthSession`, `ExternalIdentity`→`external_identities` | [03](03-auth.md) |
| Workspaces | `Workspace`, `WorkspaceMember`, `SyncRun`, `WorkspaceSetting` | [04](04-workspaces-connections-sync.md) |
| Tester work | `TestExecution`, `CaseAutomation`, `Notice`→`work_notices`, `NoticeRead`, `Assignment`→`work_assignments`, `StorySnapshot`, `StoryCode`, `ConfirmedReply`, `TestCycle`, `CycleCase` | [11](11-story-to-tests.md), [18](18-frontend.md) |

Two patterns recur:

* **Every project-scoped table has a `project` column holding the workspace key** (= the Jira project key). That is what
  `workspaces.context.check()` compares against (see [04](04-workspaces-connections-sync.md)).
* **Append-only history.** `TestExecution` ("the newest row is the current result"), `ReleaseSignoff` ("nothing updates
  these rows"), `ChangeEvidence` ("written once") and `AuditEvent` (hash-chained) are never updated, so history cannot be
  rewritten through the app.

A representative domain table:

```python
# backend/app/db/models.py:65-91
class TestCase(Base):
    __test__ = False
    __tablename__ = "test_cases"
    id: Mapped[str] = _id("tc_")
    project: Mapped[str] = mapped_column(String(20), index=True)
    requirement_id: Mapped[Optional[str]] = mapped_column(String(40), index=True, nullable=True)
    run_id: Mapped[Optional[str]] = mapped_column(String(40), index=True, nullable=True)
    case_key: Mapped[str] = mapped_column(String(60), index=True)       # e.g. TC-PAY412-07
    external_id: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)  # library id (C1234) once published
    ...
    source: Mapped[str] = mapped_column(String(10), default="ai")        # ai | human
    status: Mapped[str] = mapped_column(String(20), default="draft")     # draft|approved|edited|rejected|published
```

(`__test__ = False` stops pytest from trying to collect classes whose names start with `Test`.)
