# 13. CI results and failure triage

Files: `backend/app/services/ops.py` (CI sync, auto-triage, retest on fix, closing fixed bugs),
`backend/app/workflows/failure_triage.py`, `backend/app/workflows/manual_bug.py`, `backend/app/agents/ops_agents.py`
(`FailureTriage`, `BugReporter`, `SelfHealing`), `backend/app/coverage/` (`parse.py`, `service.py`),
`mcp-servers/github_actions_ci.py`. Routes: `api/routes.py` (`/api/ci/*`, `/api/defects*`). Frontend:
`frontend/app/triage/page.tsx` (sidebar label **Triage Board**), `frontend/app/runs/[id]/page.tsx`, `GatePanel.tsx`.

## 13.1 How CI results get in (polling, never webhooks)

"Cloud CI cannot reach us" — QAForge has no inbound endpoints for CI. Two paths bring results in:

* every sync (`sync_ci`, part of [04](04-workspaces-connections-sync.md#46-sync-syncservicepy)), and
* the CI poller thread every `CI_POLL_SECONDS` (default 60): `poll_ci_once` → `sync_and_triage` → `sync_ci` +
  `auto_triage_new_failures` (see [02](02-startup-config-database.md#the-three-background-threads)).

```mermaid
flowchart LR
  GH[GitHub Actions<br/>runs + artifacts junit.xml, dom/*.html, coverage] -->|ci.list_runs, ci.get_run| S[_sync_ci]
  S --> INV[(ci_workflow_inventory)]
  S --> TR[(test_runs)]
  S --> RES[(test_results)]
  S --> DET[(ci_run_details: branch, workflow, evidence state, per-test case_refs)]
  S --> F[(failures status=new)]
  S --> COV[coverage.collect → coverage_reports]
  F --> AT[auto_triage_new_failures<br/>fresh runs only, ≤10 per poll]
  AT --> WF[failure_triage workflow]
```

`_sync_ci` (`ops.py:47-114`):

* lists every workflow and recent runs through MCP as the `api` actor (read-only allow-list) and stores the **workflow
  inventory** (shown in Setup health and Operations);
* skips runs whose evidence is already `reported`/`expired` with the same status, and re-checks a run without a report at most
  every 2 minutes;
* replaces a run's `TestResult` rows with the latest results, stores `CIRunDetail` (workflow id/path, branch, run number,
  attempt, URL, evidence state, and per test: name, class, artifact, file and `case_refs`);
* creates a `Failure(status="new")` for each new failed test;
* collects measured coverage (§13.5).

Run ids are unique across the database; if two workspaces' repositories produce the same id, the second is stored as
`<KEY>/<id>` and the MCP gateway strips the prefix again (`_stored_id`; `gateway.py:273-275`).

`auto_triage_new_failures` only triages failures of **fresh** finished runs (`CI_AUTO_TRIAGE_HOURS`, default 6) that nobody
has started a workflow for, at most 10 per poll — old history never floods the model. `start_failure_triage` uses a
per-project lock so a manual "Sort" and a poll cannot start the same failure twice.

## 13.2 The triage workflow

```mermaid
flowchart TD
  C[collect: evidence via MCP<br/>error, log tail, retries, history,<br/>DOM before/after, diff, commits] --> K[classify: FailureTriage<br/>category + confidence]
  K --> G{confidence ≥ TRIAGE_CONFIDENCE_THRESHOLD 0.7?}
  G -- no --> LC{{low_confidence gate<br/>a person picks the category}}
  G -- yes --> R
  LC --> R{route}
  R -- product_bug --> DB[draft_bug: BugReporter<br/>duplicate check, output policy] --> BG{{bug gate<br/>jira.create_issue}}
  R -- flaky --> Q[quarantine: flakiness score] --> QG{{quarantine gate four-eyes<br/>ci.quarantine_test}}
  R -- script_locator --> H[heal: SelfHealing proposal + patch] --> HG{{heal gate four-eyes<br/>code.create_branch_with_patch}} --> PH{{publish_pr gate four-eyes}}
  R -- environment / test_data --> NE[notify + rerun once<br/>ci.rerun_job, no approval]
  BG --> FIN[finish: episode, summary, audit]
  QG --> FIN
  PH --> FIN
  NE --> FIN
```

The module docstring states the policy:

```python
# backend/app/workflows/failure_triage.py:1-7
"""Workflow 2 (PDF 8.2): CI failure → evidence → classification → action.

product_bug → duplicate check + bug draft → human gate → filed in Jira
flaky       → human gate → quarantine (commits to the repository) + notice in the web app
script_locator → Self-Healing proposal → human gate → branch + patch
environment / test_data → notice in the web app + re-run (automatic)
Low confidence (< TRIAGE_CONFIDENCE_THRESHOLD) → human chooses the category first."""
```

Details per branch:

* **Product bug → `bug` gate.** `draft_bug` finds the most likely related story, drafts the report (see
  [09](09-agents.md#bug-reporter)), stores a `Defect(status="draft", source="ai")` and samples it for online evals. The gate
  shows the draft and the triage; the reviewer may edit fields. On approval the bug reporter calls `jira.create_issue` with the
  approval id (labels `qaforge`, `ci-failure`, module from `qaforge_map.yaml`), the defect becomes `filed` with its Jira key, and
  trace links `failure --reported_as--> defect`, `defect --affects--> requirement`, `defect --regression_of--> defect` are added.
* **Flaky → `quarantine` gate** (lead/admin, four-eyes). A flakiness score = pass/fail flips in history ÷ transitions. The gate
  says plainly what will change ("Adds <test> to quarantine.json on branch <b>. Tests are only skipped if the repository's test
  setup reads that file" — the Setup health checklist checks exactly that). On approval `ci.quarantine_test` commits the entry;
  failures are recorded as `needs_human` with an in-app notice.
* **Script/locator → `heal` gate** (lead/admin, four-eyes), then **`publish_pr`** (four-eyes) to push the fix branch
  `qaforge/heal-<test>` and open a PR. If no safe patch could be produced the run says so and routes to a human. An approved
  fix is remembered as a team-memory `fix_pattern` ("prefer data-testid locators").
* **Environment / test data** → notice and **one automatic rerun** of the failed jobs at the same revision (`ci.rerun_job`, the
  only write without approval). If the run was already a retry, it is marked `needs_human` instead of rerunning again.

The `Failure` row tracks status (`new` → `collecting` → `triaged`/`needs_human` → `actioned`), category, confidence,
explanation and the action taken; the Triage Board (`/triage`) lists them per workspace.

## 13.3 Bugs from manual testing (`manual_bug.py`)

A failed manual result (e.g. in a test cycle, `POST /api/cycles/{id}/bug-draft`) starts `manual_bug`: draft a bug from the case
and the tester's note → the same **`bug` approval** → `jira.create_issue`. It is imported in `lifespan` so its pending approvals
can resume after a restart.

## 13.4 Closing the loop: fixed bugs are retested

* **`close_fixed_bugs`** (every sync): for filed bugs, reads the Jira issue; when it is in the Done status category the defect
  becomes `closed`, and **each bug that moves to Done has its linked tests rerun once** (`retest_on_fix`; repeated syncs do not
  rerun again — checked against the audit log).
* **`POST /api/defects/{key}/fixed`** (leads/admins, `release_approvers`) triggers the same retest by hand.
* `retest_on_fix` finds the failures reported as that defect (trace links), groups their tests by workflow, and calls
  `ci.rerun_job` as the `orchestrator` with `latest_revision=True` for GitHub runs (dispatch on the branch, so the fix is
  tested). The result is audited and announced as an in-app notice.

## 13.5 Measured coverage (`coverage/`)

CLAUDE.md rule 18: **coverage is measured by CI, never computed here. Label anything estimated.**

* `coverage.service.collect(project, runs)` (called by CI sync) downloads each new run's `coverage.xml` (Cobertura) or
  `lcov.info` through `ci.get_coverage`.
* `coverage.parse` parses both into `{file: {line: hit}}`, treating the file as untrusted: size limits (8 MB, 20 000 files)
  and **no XML entities**.
* `store` writes `CoverageReport` rows per run, per module (via `qaforge_map.yaml`) and per file, matched to repository paths.
* `for_commit(project, sha)` returns coverage **for exactly that commit or nothing** — "the release gate never borrows another
  commit's numbers".

## 13.6 Endpoints

| Endpoint | Purpose |
|---|---|
| `POST /api/ci/sync` | sync CI now for the current workspace |
| `GET /api/ci/runs` | runs with results and failures |
| `GET /api/ci/workflows` | workflow inventory |
| `POST /api/ci/triage` | start triage for chosen failures |
| `GET /api/defects` | defects of the workspace |
| `POST /api/defects/{key}/fixed` | retest a fixed bug (leads/admins) |
