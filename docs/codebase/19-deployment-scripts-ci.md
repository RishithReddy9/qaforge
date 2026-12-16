# 19. Deployment, dev scripts and the CI/CD pipeline

Files: `deploy/` (`docker-compose.yml`, `docker-compose.acr.yml`, `Caddyfile`, `.env.example`), `backend/Dockerfile`,
`frontend/Dockerfile`, `backend/requirements*.txt`, `scripts/` (`dev.py`, `qaforge_gate.py`, `seed_real.py`,
`model_smoke.py`, `connect_check.py`, `ci/*`), `seed/`, `.github/workflows/*`, `.github/dependabot.yml`, `ruff.toml`,
`.gitleaksignore`, `.env.example`. Guides: `docs/AZURE_DEPLOYMENT.md`, `docs/PIPELINE_SETUP.md`, `docs/ADMIN_SETUP.md`.

## 19.1 Runtime topology

```mermaid
flowchart LR
  U[Browser] -->|HTTPS 443| C[Caddy proxy<br/>auto TLS, HSTS, nosniff, DENY frames]
  C -->|/api/*| A[api: uvicorn app.main:app<br/>1 worker, port 8000 not published]
  C -->|everything else| W[web: next start :3000]
  A --> V1[(volume qaforge-data → /data<br/>qaforge.db, checkpoints.db, repos/, secret.key,<br/>connections.json, logs/, audit_anchor.log)]
  A --> V2[(volume qaforge-repo → /repo, optional)]
  A -->|stdio| M[MCP servers: python subprocesses]
  M --> EXT[Jira/Confluence Cloud, GitHub API]
  A --> AZ[Azure OpenAI / GenAI Lab, AI Search,<br/>Content Safety, Language, App Insights]
```

One Azure VM runs Docker Compose (`deploy/docker-compose.yml`):

* **`api`** — built from `backend/Dockerfile`; `FRONTEND_ORIGIN=https://${DOMAIN}`, `QAFORGE_COOKIE_SECURE=true`,
  `QAFORGE_AUTH=on` forced; `expose: 8000` only ("not published: only the proxy can reach it").
* **`web`** — built from `frontend/` with `NEXT_PUBLIC_API_URL=""` (same origin).
* **`proxy`** — `caddy:2`, ports 80/443, obtains and renews the certificate for `{$DOMAIN}`; routes `/api/*` to the API and the
  rest to the web app, adds security headers and removes `Server`.

```
# deploy/Caddyfile
{$DOMAIN} {
	encode gzip
	header {
		Strict-Transport-Security "max-age=31536000"
		X-Content-Type-Options nosniff
		X-Frame-Options DENY
		Referrer-Policy strict-origin-when-cross-origin
		-Server
	}
	handle /api/* {
		reverse_proxy api:8000
	}
	handle {
		reverse_proxy web:3000
	}
}
```

Same origin is a security choice: cookies can stay `SameSite=Lax`, CORS is irrelevant for the browser, and the CSRF header check
plus `SameSite` cover cross-site requests.

### The API image (`backend/Dockerfile`)

* `python:3.12-slim`, `apt-get upgrade` (the release scan fails on fixable HIGH/CRITICAL), `git` (the code tool creates and pushes
  branches), Node + a pinned **TypeScript 5.9.3** in `/opt/qaforge-validator` for the generated-JS/TS validator
  (`QAFORGE_TYPESCRIPT_COMPILER`).
* Installs `requirements.txt`, `requirements-safety.txt` (Presidio, NeMo) and `requirements-eval.txt` (DeepEval), plus spaCy
  `en_core_web_lg`. (`requirements-foundry.txt` is only for the nightly Foundry job.)
* Copies `backend`, `mcp-servers`, `seed`, `scripts`, `evals`, `sample-app`, `project_context.yaml` (evals and the sample app
  are needed for on-demand DeepEval runs and online-eval thresholds).
* Runs as non-root user `qaforge`, `QAFORGE_DATA_DIR=/data`, health check on `/api/auth/status`.
* **`--workers 1`**: "SQLite and the workflow runner are per-process." `--proxy-headers --forwarded-allow-ips *` is safe only
  because the port is reachable from the proxy alone (so client IPs for throttling and audit are the real ones).

### `deploy/.env.example`

Only what the server needs that is not in Key Vault-free config: `DOMAIN`, `QAFORGE_SECRET_KEY`, `QAFORGE_BOOTSTRAP_TOKEN`,
Azure price overrides, `APPLICATIONINSIGHTS_CONNECTION_STRING`, `LANGFUSE_*`, `AZURE_SEARCH_*`. The full annotated list of
variables is the repo-root `.env.example` (see [02](02-startup-config-database.md#22-configuration-backendappcoreconfigpy)).
Jira/GitHub credentials and workspaces are set on the web.

## 19.2 The pipeline (`.github/workflows/`)

```mermaid
flowchart LR
  PR[pull request] --> CI[ci.yml: ruff, pip-audit, tsc, npm audit, gitleaks,<br/>pytest offline, next build]
  PR -->|AI paths changed| EV[evals.yml: real models via OIDC + Key Vault,<br/>scorecard comment vs main baseline]
  MAIN[push to main] --> REL[release.yml]
  REL --> CHK[checks = ci.yml]
  REL --> CHG{AI behaviour changed?}
  CHG -- yes --> EV2[evals.yml]
  CHK --> B[build both images → Trivy fixable HIGH/CRITICAL → push to ACR]
  EV2 --> B
  B --> ST[deploy.yml staging + smoke test]
  ST --> APPR{{GitHub Environment 'production'<br/>required reviewers}}
  APPR --> PROD[deploy.yml production + smoke test]
  NIGHT[nightly] --> EV3[evals.yml on main = baseline]
  NIGHT --> FS[foundry-safety.yml]
```

* **`ci.yml`** (every PR, and reused by release): ruff (`ruff.toml`), `pip-audit` on `backend/requirements.txt`, `tsc --noEmit`,
  `npm audit --audit-level=high`, gitleaks over the full history (`.gitleaksignore`), backend pytest (offline, test-only fake model,
  no keys), and the frontend build (which downloads the Google fonts).
* **`evals.yml`**: see [17-evals.md](17-evals.md#175-the-gate-in-ci-githubworkflowsevalsyml).
* **`release.yml`** (push to main): checks → detect whether AI behaviour changed (the path list is kept identical to `evals.yml`;
  if the previous commit cannot be determined, evals run) → evals if needed → build, **Trivy scan before push**, push to Azure
  Container Registry with OIDC → staging → production behind the `production` environment's required reviewers. Concurrency
  never cancels a release half way.
* **`deploy.yml`** (called, or run by hand to **roll back** to an older commit tag): validates the tag is a 40-char SHA, checks
  both images exist, then deploys through **`az vm run-command`** — "no SSH, no keys" — shipping the compose files and
  `scripts/ci/remote_deploy.sh` as a self-contained payload, and checks the verdict in the output (run-command reports success
  even when the script failed). Then `scripts/ci/smoke_test.py`.
* **`scripts/ci/remote_deploy.sh`** (runs on the VM): logs in with the **VM's managed identity** (AcrPull), records the previous
  tag, sets `QAFORGE_REGISTRY`/`QAFORGE_TAG` in `.env` (the only lines it touches), pulls, starts with
  `docker-compose.acr.yml`, waits up to 3 minutes for the API health check and **rolls back to the previous tag** if it never
  becomes healthy.
* **`scripts/ci/smoke_test.py`**: with normal TLS verification, checks the API answers, the web app answers, `/api/stories`
  returns **401 without a session** ("a deployment that is open to anyone fails"), and port 8000 is **not** reachable from
  outside.
* **`foundry-safety.yml`**: the nightly Azure AI Foundry safety and red-teaming job (`evals/azure_safety.py`).
* **`dependabot.yml`**: weekly updates for Actions, pip, npm and both Docker base images.

Secrets policy throughout: Azure login by OIDC federated credentials, model keys from Key Vault (`kv_env.sh` maps
`eval-<name>` secrets to env vars and masks them), never stored GitHub secrets for keys (CLAUDE.md rule 10: never commit `.env`,
never print keys).

## 19.3 Developer scripts (`scripts/`)

`python scripts/dev.py <command>` — a cross-platform task runner (no Makefile, no Docker). CLAUDE.md rule 13: the office laptop
uses an older `dev.py`, so **the app must never depend on changes to it**.

| Command | What it does |
|---|---|
| `setup` | venv + Python and Node dependencies (incl. spaCy model), init the database |
| `dev` / `api` / `demo` | start API :8000 and web :3000 (`demo` also the sample app :8100); Ctrl+C stops all |
| `reset` | wipe `data/` and re-seed |
| `ingest` | developer shortcut for `ingest_all` (the app syncs by itself) |
| `models` | `model_smoke.py`: tiny chat, JSON and tool-calling checks per model, one embedding, and live model lists to flag retired ids |
| `mcp-tools` | list every enabled MCP server's tools |
| `connect-check` | `connect_check.py`: test each real system through the same MCP servers, with hints |
| `seed-real` | `seed_real.py`: load the demo scenario (story "Partial refunds", 15 bugs, docs, 40 test cases, a CI job) into your *own* trial Jira/Confluence/GitHub; idempotent, labelled |
| `push-sample` | upload changed sample-app files to your GitHub repo (triggers CI) |
| `browsers` | install Playwright + Chromium for the sample app's UI tests |
| `context-draft` | draft `project_context.yaml` facts from ingested docs into `project_context.draft.yaml` |
| `evals` / `check` | run the eval suite / compile + tests + evals (needs real model keys) |
| `test` | backend tests (offline, fake model) |

Other scripts:

* **`qaforge_gate.py`** — the git fact collector for test evidence (see [14](14-test-evidence-onboarding.md)); standard library
  only, nothing executed.
* **`ci/scorecard.py`**, **`ci/import_scorecard.py`** — eval scorecard to JSON/Markdown with baseline deltas; import a CI
  scorecard into a local database for the Evals page trend.

## 19.4 Seed data and the sample app

* **`seed/`** — `build_seed.py` writes the synthetic demo scenario (story PAY-412 "Partial refunds") as JSON:
  `atlassian.json` (Jira issues and Confluence pages), `ci.json` (CI runs), `test_library.json`, `design.json`, `testdb.json`,
  `coverage_demo.xml`. The **test doubles** load these as their initial state (copied into `data/mock_state/` by
  `mcp-servers/_common.load_state`), and `seed_real.py` uploads them to real trial accounts.
* **`sample-app/`** — a small FastAPI refunds app (`app/main.py`, `refunds.py`, `templates.py`) with pytest + Playwright tests
  and page objects (`tests/pages/refund_page.py`), a `conftest.py` that skips tests listed in `quarantine.json`, a
  `qaforge_map.yaml` (module → code paths → tests), `.coveragerc`, and its own GitHub workflow
  (`.github/workflows/ui-tests.yml`) that uploads `junit.xml`, DOM snapshots and coverage as the `reports` artifact QAForge reads.
  `_history/v1/` keeps the earlier version so a demo can show a code change. It is the eval fixture's source folder and the
  automation eval's target (with planted bugs).
