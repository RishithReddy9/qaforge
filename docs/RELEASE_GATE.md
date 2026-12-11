# Release gate

A change reaches production only if QAForge's **confidence score** and **impact level** meet a tight threshold.
QAForge never deploys or merges anything. A lead or admin runs the check on the **Release gate** page against the
workspace's repository and reads the verdict there.

## What it checks (all from committed code and recorded history)

| Evidence | How it is collected |
|---|---|
| What changed | `git diff` between the base branch and the PR head: files, lines, kind (source, test, deps, CI, config, migration) |
| Who depends on it | Import graph of the repository at the PR head (Python and JS/TS). The blast radius is every file that imports the change, directly or indirectly |
| What usually changes together | Last 400 commits. If `a.py` almost always changes with `b.py` and `b.py` is missing from the PR, it is flagged |
| Bug-prone files | Commits and fix commits per changed file in the last 90 days |
| Tests that matter | `qaforge_map.yaml`: tests of the touched modules, of modules that depend on them, and regression tests of past bugs |
| Proof | A finished CI run for **this exact commit**, the status of those tests, quarantined tests, open P1 defects, project readiness |
| Code coverage | Line coverage of the changed files **measured by CI** for this commit (Cobertura or lcov). Without it the factor is estimated from the module map and labelled "estimated" |

## Score and verdict

Score = 100 minus points lost per factor (size, blast radius, critical areas, risky files, test coverage, test discipline, unmapped files,
CI evidence, quarantine, bug history, coupling, hotspots, readiness). Scoring is deterministic: no LLM decides pass or fail.

**PASS** needs all of: score at least `min_score`, impact points at most `max_impact_penalty`, and none of the hard blockers
(no CI run for the commit, a failing selected test, a failing test elsewhere, an untested critical module, open P1 above `max_open_p1`).

Impact level is minimal up to the limit, moderate up to 2.5 times it, high above.

Thresholds live in `backend/app/governance/policy.yaml` under `release_gate`. Editing them is a governed policy change.
Start at 90 and a limit of 12, run it on your last 10 to 20 releases, then tune.

## Run it

Open **Release gate** and evaluate the latest commit. The facts about the change are read from git by
`scripts/qaforge_gate.py` on the QAForge server; nothing is executed.

## Override

A blocked run can be overridden only by a `release_approvers` role (lead, admin) with a written reason of at least 20 characters,
and not by the person who started the run (four-eyes). The override applies to that commit only, is audited, and shows in the summary.
Any new commit is evaluated again from scratch.

## Limits to be honest about

- The score knows only what is recorded. Without CI results for the commit, or without a module map, it blocks or scores low, which is intended.
- The dependency graph covers Python and JS/TS. For other languages the radius is treated as unknown and costs points.
- Dynamic imports, reflection, config-driven wiring and database or API contracts are not seen by the graph.
- A passing gate means low measured risk, not zero risk. Keep required reviewers on the `production` environment.
