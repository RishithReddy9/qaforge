# Workspaces, sync, code security and coverage

## Workspaces
A workspace ties together **one Jira project, a Confluence space and a GitHub repository with its workflow
and branch**. Its key is the Jira project key.

- Credentials (Jira and GitHub tokens) are system-level. Only an admin sets them.
- Set-up is on **Operate → Setup**: connect and test each system, create a workspace, assign members (admin), and
  optionally describe the application ([ONBOARDING.md](ONBOARDING.md); admin or lead). The health checklist shows what is missing.
- When you pick a Jira project, QAForge suggests the space and repository whose key or name matches. All
  fields are saved in one step; with a real system connected, each one must exist there.
- Testers and leads see only the workspaces they belong to; admins see all. Pick one with the switcher in the header.

### The code
You pick the repository; **QAForge downloads it itself** into `data/repos/<KEY>/` and brings it up to date on every sync
(with the GitHub token from step 1). That copy is what the test designer reads, the scanners scan and the release gate compares.

- The copy belongs to QAForge: each sync makes it match the branch on GitHub. Local `qaforge/*` branches waiting to be pushed are kept.
- The token is never written into the clone. Symlinks are checked out as plain files, so a repository cannot point at files on the server.
- You can instead name your own folder on the server. QAForge reads it and never updates it.
- If the download fails, the sync says why (Operations → Sync).

**Enforcement.** The browser sends the workspace it wants (`X-QAForge-Workspace`); the server honours it only for members and
answers 403 otherwise. Reading or changing any object by id (story, run, approval, finding, report) from another workspace
answers 404. Every MCP tool call carries the active workspace's mapping, set by the gateway, never by the caller. An
approval given in one workspace authorises nothing in another.

**The default workspace** (`QAFORGE_DEFAULT_PROJECT`) is created on first start, and everyone who already had an account is
added to it. Its blank fields fall back to `.env`; other workspaces never fall back.

**Machine callers.** The release-gate token and CI webhooks may name any workspace. The service (IDE) token sees only the
default workspace.

**Shared by all workspaces:** `project_context.yaml`, the governance policy, agent settings, quarantined test names, and the
evidence pack and release sign-off (those need access to every workspace).

## Automatic sync
Each workspace is synced on start-up and every `SYNC_INTERVAL_MINUTES` (default 15, `0` = off). No script is needed.

- Jira issues and Confluence pages: only what changed since the last successful sync. Code and CI are listed in
  full, and only changed content is re-indexed.
- One sync at a time per workspace. A failing source is retried twice with backoff. A sync with any error does not move the
  "since" cursor forward.
- **Operations → Sync** (leads and admins): last run, counts, errors, history, **Sync now** and **Full re-sync**.
  Every sync is audited.
- Deleted Jira issues or pages are not removed from the index.
- `python scripts/dev.py ingest` still works as a developer shortcut.

## Test cases and results
QAForge is the system of record. A case enters the library only when a person approves it at the review gate.

- **Test cases** page: filter by type, priority and result; open a case to see its steps and record **passed**, **failed** or
  **blocked** (failed and blocked need a note). Several cases can be marked at once. Every result is audited under the
  person's own name; a service token cannot record one.
- **Automated cases:** a test marked `@pytest.mark.case("<id>")` (QAForge's generated tests are) is linked to its case on
  sync, and its CI result becomes the case's result. The newest result, by a person or by CI, wins.
- The **Test cases** page groups cases by story and labels each one **Manual**, **Script in review** or **Automated**.
  After publishing, **Automate** on the story writes scripts for its manual cases (8 per run). Once a lead approves them the
  cases show as automated straight away, and CI results fill in when the tests run.
- A result older than `RESULT_MAX_AGE_DAYS` (default 30) counts as **not run**.
- **Readiness** drops for failed P1 cases and for cases nobody has run. **Release gate:** blocked while any P1 case is failed,
  blocked or not run (`require_p1_tests_passed` under `release_gate` in policy.yaml turns this off).

## Code as context
Code is indexed per function, method, class and route, with line numbers, and tagged `route`, `validation`, `auth`. The test
designer is shown the real snippets; each generated case stores the `file:line` ranges it was designed against. A reference to
code the designer was not shown is dropped.

## Code coverage
QAForge reads coverage from CI; it does not compute it. Publish `coverage.xml` (Cobertura) or `lcov.info` in the `reports` (or
`coverage`) artifact on GitHub Actions, or archive `reports/coverage.xml` / `reports/lcov.info` on Jenkins. The sample
workflow (`sample-app/.github/workflows/ui-tests.yml`) shows how.

The Dashboard shows overall and per-module coverage and the changed files that are not fully covered. The release gate uses
**measured** coverage of the changed files when CI published it for that exact commit (target `min_changed_coverage`, default
80%). Otherwise it falls back to the module map and labels the factor **estimated**.

## API
`GET/POST /api/workspaces`, `GET/PATCH /api/workspaces/{key}`, `PUT /api/workspaces/{key}/members`,
`GET /api/workspaces/suggest|choices`, `GET /api/setup/health`, `GET/POST /api/sync`, `GET /api/code-coverage`,
`GET /api/tests`, `POST /api/tests/results`, `GET /api/tests/{id}/history`,
`POST /api/stories/{key}/automate`.
