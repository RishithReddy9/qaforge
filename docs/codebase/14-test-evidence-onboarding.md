# 14. Test evidence and application onboarding

Files: `backend/app/gate/analyzer.py`, `backend/app/gate/service.py`, `scripts/qaforge_gate.py` (git fact collector),
`backend/app/work/pulls.py` (PR polling), `backend/app/api/gate_routes.py`; onboarding in `backend/app/onboarding/`
(`scanner.py`, `service.py`, `agent.py`), `backend/app/api/onboarding_routes.py`. Frontend: `frontend/app/release-gate/page.tsx`
(Test evidence), `frontend/app/components/ImpactCard.tsx`, `frontend/app/connections/DescribeStep.tsx`,
`frontend/app/onboarding/page.tsx`.

## 14.1 Test evidence — it warns, it never blocks

CLAUDE.md: "Test evidence warns and never blocks. Do not call anything else 'release readiness'." The package is still named
`gate/` and the page route `/release-gate` for historical reasons; the sidebar labels the page **Impact Analyzer** (CLAUDE.md calls it Test evidence).

```python
# backend/app/gate/analyzer.py:1-18
"""Deterministic test-evidence check for one change. No model is involved. It reports two things separately: the TEST
EVIDENCE (what is proven to pass, and what is missing) and CODE-RISK ADVICE (what to look at). There is no combined score,
and it only warns: it never blocks anything."""
...
DEFAULTS: dict[str, Any] = {
    "max_impact_penalty": 12,            # impact (size + blast radius + critical + risky + coupling + hotspots) must stay under this
    "require_ci_evidence": True,         # a finished CI run for this exact commit is mandatory
    "max_open_p1": 0,
    "critical_modules": [],              # module names or globs, for example "payments.*"
    "critical_paths": [],                # file globs, for example "app/refunds.py"
    "min_source_lines_for_tests": 30,    # a source change this big must come with a test change
    "min_changed_coverage": 80,          # target line coverage (%) of changed files, when CI measured it
    "require_p1_tests_passed": True,     # every P1 test case in the library must have a recent pass (manual or CI)
}
```

```mermaid
flowchart LR
  subgraph facts[Facts: scripts/qaforge_gate.py collect — git only, nothing executed]
    F1[changed files + kind<br/>source/test/deps/ci/config/migration/docs]
    F2[reverse import graph: dependents]
    F3[co-change history: files that usually change together]
    F4[hotspots: churn + bug-fix commits, 90 days]
  end
  subgraph ctx[Context QAForge knows]
    C1[CI results for exactly this commit]
    C2[quarantined tests]
    C3[open P1 defects, bug modules]
    C4[measured coverage for this commit]
    C5[library summary: P1 passed / failed / not run]
    C6[module map, critical modules per workspace]
  end
  facts --> A[analyzer.assess]
  ctx --> A
  A --> E[TEST EVIDENCE: proven / missing]
  A --> R[CODE-RISK ADVICE: impact level, reasons]
  A --> V[verdict OK / WARN + next steps + markdown]
  V --> G[(gate_runs)]
```

* **Facts** (`scripts/qaforge_gate.py`, standard library only, "reads ONLY git data and source files … nothing is executed"):
  changed files with line counts and kind, a reverse import graph of the committed code (Python via `ast`, JS/TS via regex),
  files that historically change together but are missing from this change, and hotspots (churn and bug-fix commits in the last
  90 days).
* **Context** (`service._context`): CI results for **this exact commit** (`_commit_runs`, `ci_revision`), quarantined tests,
  open P1 defects (a P1 whose key appears in the PR/branch title does not count against the change that fixes it), measured
  coverage for this commit only, the library summary, the module map and the workspace's critical modules.
* **Assessment** (`analyzer.assess`): impact = size + blast radius (direct and indirect modules) + critical modules/paths +
  risky files (deps, CI, migrations) + coupling + hotspots + unmapped files, compared to `max_impact_penalty`; evidence checks
  (finished CI run for the commit, failing/quarantined tests, open P1, source change without test change, changed-file coverage
  below target, P1 cases without a recent pass). Output: `verdict` (OK/WARN), separate `evidence` and `risk` sections, reasons,
  "blockers" (things that would have blocked — reported, not enforced), next steps and a Markdown summary.
* **Policy** comes from `policy.yaml: release_gate` (governed; editing it needs approval) merged with the defaults;
  `critical_modules` are set per workspace on the web (`work/settings.py`).

Where it runs:

* **Automatically for pull requests**: the CI poller's `pulls.poll` (`work/pulls.py:76-107`) checks up to three open PR commits
  per poll that were not checked at their current CI revision — fetches base and PR head into QAForge's clone *without
  switching the checkout*, collects facts between base SHA and head SHA, evaluates, and posts an in-app notice for new WARN
  results. "Reads only. Nothing is posted to GitHub … and pull request code is never run."
* **On demand**: `POST /api/gate/evaluate-local {base, head}` (leads/admins, `release_approvers`) evaluates the workspace's
  folder; only an admin may name another folder, which must be inside the allowed roots.
* Results: `GET /api/gate/runs`, `GET /api/gate/runs/{id}` (workspace-checked), `GET /api/gate/policy`.

A lead's **release sign-off** with a frozen copy of the evidence is a governance feature (see [16-governance.md](16-governance.md)).

## 14.2 Application onboarding

A one-time description of the application under test, so agents that write tests or code know how it is built and run
(`frontend/app/connections/DescribeStep.tsx`, step 4 of Setup).

```mermaid
flowchart LR
  P[folder or managed clone<br/>check_path: inside allowed roots] --> SC[scanner.scan<br/>file names, manifests, routes only]
  SC --> D[deterministic_profile<br/>commands, paths, URLs from scan/human]
  D --> AI[AppOnboarder refines DESCRIPTIVE fields only]
  AI --> DR[(app_profiles draft)]
  DR --> E[person edits]
  E --> CF{{confirm — lead/admin, no gaps}}
  CF --> AC[(confirmed; previous → superseded)]
  AC --> PB[profile_block → prompts of 5 agents<br/>contract.py → automation]
  AC --> DF[drift: rescan and compare]
```

* **Scanner** (`scanner.py`): "Looks at file NAMES, manifests and route declarations only. It never reads .env files, keys or
  certificates, never executes anything, and strips credentials from the git remote."
* **Allowed roots** (`check_path`): `ONBOARDING_ROOTS` (path-separated) or by default the repo, its parent and the home folder,
  plus QAForge's managed clones. The same check guards workspace `source_path` and local evidence runs.
* **The AI may only improve descriptive fields** (`_refine`, `service.py:85-104`): description, module descriptions and risk,
  conventions, risks, open questions. "Commands, paths and URLs always come from the scan or the human." If the model step
  fails, the draft says so and the person fills it in.
* **Confirm once** (`confirm`, lines 161-176): only a draft with no gaps (name, code, test command, base URL, at least one
  module) can be confirmed, by `onboarding_approvers`; the previous confirmed version becomes `superseded`; audited.
* **Drift** (`drift`, lines 223-248): rescans and lists new/removed languages, frameworks, modules, routes, pages, CI files and
  changed commands; audited when drift is found. `verify` checks paths and optionally that the base URL answers (with SSRF
  guards on the URL).
* **Use**: `profile_block(project)` appends a compact summary to the system prompts of the requirements analyst, test
  designer, automation engineer, self-healing and failure triage agents (`BaseAgent.PROFILE_AGENTS`); the automation contract
  reads `auth`, `test_users` and `rules` from it.

Endpoints (`/api/onboarding`): `GET /apps`, `POST /apps/draft`, `GET/PUT /profiles/{id}`, `POST /profiles/{id}/confirm`,
`POST /profiles/{id}/verify`, `POST /apps/{key}/revise`, `GET /apps/{key}/drift`.
