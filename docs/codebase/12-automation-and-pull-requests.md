# 12. Automation and publishing a pull request

Files: `backend/app/workflows/automation.py` (workflow `automate_story`), `backend/app/workflows/publish.py` (the `publish_pr`
gate), `backend/app/agents/ops_agents.py` (`AutomationEngineer`), `backend/app/testing/` (`frameworks.py`, `case_types.py`,
`contract.py`, `generated_checks.py`, `script_validation.py`, `preflight.py`, `isolated_runner.py`),
`backend/app/guardrails/check-test-script.cjs`, `mcp-servers/code_local.py`. Frontend: `frontend/app/components/Automation.tsx`,
`GatePanel.tsx`, `DiffView.tsx`.

**Automation is never part of test generation** (CLAUDE.md). A person starts it for a story after its cases are reviewed and
published.

## 12.1 Flow

```mermaid
sequenceDiagram
  participant T as Tester
  participant API as /api/stories/{key}/automate
  participant WF as automate_story workflow
  participant AE as AutomationEngineer
  participant RN as Isolated runner (Docker, no network)
  participant L as Lead (not the starter)
  participant MCP as MCP gateway / code_local
  T->>API: GET automation-suggestion, automation-targets
  T->>API: POST automate {case_ids, target_id}
  API->>WF: begin(): one open run per story, split cases by test kind, batch of 8
  WF->>AE: write_scripts → generate()
  AE->>AE: contract + support code → ScriptBundle
  loop up to 2 repairs
    AE->>AE: static validation (Python AST / TS compiler, policy, markers)
    AE->>RN: pre-review run (if configured)
    RN-->>AE: failures sorted: test_mistake / possible_bug / needs_app
  end
  WF->>L: automation gate (four-eyes) — files, validations, run, not-automated reasons
  L->>WF: approve
  WF->>MCP: code.create_branch_with_patch (approval names it)
  WF->>L: publish_pr gate (four-eyes) — branch, files, editable title/body
  L->>WF: approve
  WF->>MCP: code.publish_branch_pr → push qaforge/* + open PR
  Note over MCP: CI runs on GitHub; merged + passed → case "automated"
```

## 12.2 Choosing what and how to automate

* **Suggestions** (`automation.suggest`, `GET /api/work/stories/{key}/automation-suggestion`): the story's published cases that
  are still manual, each with a recommendation (P1/P2 worth automating; visual/usability/OTP/email-inbox cases need a person;
  P3 stays manual unless run often) and its test kind from `case_types.classify`. "The tester decides."
* **Targets** (`frameworks.detect`, `GET …/automation-targets`): from the repository's manifests and existing tests —
  `pytest` (unit, api, integration), `pytest-playwright` (browser, api), `jest`/`vitest` (unit, integration), `playwright`
  (browser, api) — each with the language (Python/TypeScript/JavaScript), root (monorepo `package.json` folders supported) and
  the `generated/` directory next to the shallowest existing test.
* `begin()` (`automation.py:72-95`) refuses a second open run for the same story, refuses without a chosen target, filters the
  chosen cases with `case_types.split(todo, target["kind"])` ("never send a browser-only or manual case to API generation") and
  takes at most `BATCH = 8` cases ("more than this and the model's answer gets cut short"). The cases left out are carried in
  the state as `not_automated` with reasons, and shown at the gate.

## 12.3 Generating and checking the scripts

`write_scripts` gathers the chosen cases and their datasets (from the story's `story_to_tests` runs), calls
`AutomationEngineer.generate` (see [09-agents.md](09-agents.md#automation-engineer)), and stores each file as a `Script` row
(`validated` or `draft`). It also checks that **the case markers in the files equal the chosen cases exactly**.

### The test contract (`testing/contract.py`)

"What generated tests may use and must respect, so the model does not guess." Built deterministically — Python parsed with
`ast`, JavaScript with regexes; nothing from the project is executed:

* `fixtures` from `conftest.py` (with first docstring line), `helpers` from support modules,
* `api`: routes and request models (FastAPI / Flask / Express) with field defaults,
* `auth`, `users`, `rules` from the **confirmed application profile** (onboarding),
* one existing test of the chosen kind as a style `example`.

### Static checks

| Check | Where | Catches |
|---|---|---|
| Python safety policy | `output_guards.check_generated_python` | syntax, secrets, subprocess/eval/open, imports outside the allow-list (+ the repo's own modules), `os` beyond `environ/getenv`, UI tests without assertions, protected material |
| JS/TS safety policy | `script_validation._javascript` → `check-test-script.cjs` (Node, QAForge's own TypeScript compiler) | parse errors, imports not allowed or outside the repo, `process`/`eval`/`fetch`/`Function`…, absolute URLs |
| pytest usage | `generated_checks.python_problems` | test arguments that are neither a fixture nor parametrized, `from pytest import record_property`, browser fixtures in an API test, missing assertions |
| JS usage | `generated_checks.js_problems` | browser APIs in API tests, missing `expect` |
| markers | `generated_checks.marker_problems` | a chosen case without a test marker |

`script_validation.validate` also enforces that the file path is inside the target's `generated` directory and uses the right
extension, and runs the secret scan.

### Pre-review run and failure sorting (`preflight.py`, `isolated_runner.py`)

If static checks pass, the tests run **before a person reviews them** — but only in the isolated runner:

```python
# backend/app/testing/isolated_runner.py:79-84
        command = [docker, "run", "--rm", "--name", name, "--pull", "never", "--network", "none", "--read-only",
                   "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--pids-limit", "128", "--memory", "768m",
                   "--cpus", "1", "--user", "65532:65532", "--tmpfs", "/tmp:rw,nosuid,nodev,size=128m",
                   "--env", "HOME=/tmp", "--env", "PYTHONDONTWRITEBYTECODE=1", "--env", "NODE_PATH=/opt/qaforge/node_modules",
                   "--mount", f"type=bind,source={staged},target=/workspace,readonly", "--workdir", f"/workspace/{package}",
                   "--entrypoint", executable, image, *args]
```

* Only when `QAFORGE_ISOLATED_TEST_IMAGE` names a **prebuilt, trusted local image** (`--pull never`) and Docker exists;
  otherwise "not run". Nothing generated ever runs on the QAForge host.
* No network, read-only root and mount, all capabilities dropped, non-root user, 128 pids, 768 MB, 1 CPU, 90 s timeout.
* The repository is copied to a temp folder first, **skipping files whose names look sensitive** (`.env`, `secrets`, `keys`,
  `tokens`…) and files containing credentials (private keys, GitHub tokens, bearer tokens).
* Browser tests are not run here ("they run in CI after approval"); API tests pass only where the project serves its API
  in-process (e.g. FastAPI `TestClient`).

`preflight.sort_failures` classifies each failure against the **story text**:

| Sort | Meaning | Effect |
|---|---|---|
| `test_mistake` | the app behaves as the story says; the test is wrong | sent back to the model for repair; **blocks approval** if it remains |
| `possible_bug` | the app contradicts the story's acceptance criteria | shown to the reviewer, never "repaired" away |
| `needs_app` | the test needs the network/deployed app | runs in CI after approval |

"Only test mistakes block the approval: a test that correctly catches a product bug must be allowed through"
(`automation.blocking`, lines 129-134).

## 12.4 The two gates

**`automation` gate** (four-eyes, lead/admin; `automation.py:137-164`). Payload: files, validations (static issues, pre-review
run, repairs, contract summary), covered cases, cases not automated with reasons; the approval names
`code.create_branch_with_patch`. On approval, any remaining validation failure or blocking run raises ("Resolve … before opening
a pull request"). Otherwise the agent calls `code.create_branch_with_patch` with the approval id: branch
`qaforge/<story>-tests-<run suffix>`, committed **without touching the working tree**, plus a `.patch` file. Scripts move to
`proposed`. Rejection marks them `rejected`.

**`publish_pr` gate** (four-eyes, lead/admin; `publish.py:31-64`), shared with self-healing:

```python
# backend/app/workflows/publish.py:49-53
    # the human may have edited the title/body in the panel: the decision wins, but the branch and base never change
    t = (decision.get("title") or title).strip() or title
    b = (decision.get("body") or body)
    b += f"\n\n---\nOpened by QAForge after approval by {decision.get('decided_by', 'a reviewer')}. Review the change; the release gate still applies before production."
    res = mcp_gateway.call(actor, TOOL, {"branch": branch, "title": t, "body": b, "base": base}, approval_id=apr_id, timeout=150)
```

* Not offered when GitHub is not configured for the workspace (repo, branch, token): the branch stays local and the run
  result says why (`configured()`).
* The reviewer may edit the PR title and body; **the branch and base never change**.
* `code_publish_branch_pr` enforces its own rules at the server (only `qaforge/*`, origin must equal the workspace repo, no
  `.github/workflows` changes, no force, token only via env config) — see
  [08](08-mcp-gateway-and-servers.md#code_localpy--the-workspaces-repository).
* Outcomes (`opened`, `existing`, `failed`, `rejected`, `not_configured`, `skipped`) are saved on the run and audited
  (`pr_opened`, `pr_found`, `pr_failed`, `pr_rejected`).

After the PR is merged and CI passes, the next sync links the markers to the cases and the library shows them as
**automated** (see [11](11-story-to-tests.md#112-the-test-library-testinglibrarypy)).
