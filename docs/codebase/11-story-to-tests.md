# 11. From story to reviewed test cases, the test library and tester work

Files: `backend/app/workflows/story_to_tests.py` (the workflow), `backend/app/agents/design_agents.py` and
`clarification.py` (the agents), `backend/app/testing/library.py` (the library), `backend/app/work/*` (My work, notices,
assignments, cycles, PO replies, story code), routes in `api/routes.py`, `api/case_routes.py`, `api/work_routes.py`.
Frontend: `frontend/app/stories/*`, `frontend/app/review/page.tsx`, `frontend/app/components/GatePanel.tsx`,
`frontend/app/tests/page.tsx`, `frontend/app/cycles/page.tsx`, `frontend/app/page.tsx` (My work).

## 11.1 The workflow graph

```mermaid
flowchart TD
  S([Generate tests]) --> G[gather<br/>Jira issue, RAG, code, new PR code,<br/>existing library cases in module]
  G --> A[analyse<br/>analyst report + context-first clarification<br/>save assumptions, ambiguity, draft Jira comment]
  A --> CG{{comment_gate<br/>analysis_comment: post this exact text?}}
  CG --> QG{{clarify_gate<br/>clarify: answer ≤3 questions / proceed with assumptions}}
  QG --> C[conditions<br/>Test Designer step A]
  C --> D[design_cases<br/>Test Designer step B]
  D --> CR[critic<br/>deterministic checks + model review]
  CR -- revise, loop < 2 --> D
  CR -- pass --> M[make_data<br/>Test Data agent]
  M --> SD[save_drafts<br/>TestCase drafts, CaseCodeRef, datasets,<br/>online-eval sample]
  SD --> RG{{review_gate<br/>review: approve / edit / reject per case, or ask for more}}
  RG -- more cases --> D
  RG --> AR[apply_review<br/>statuses + Feedback rows]
  AR --> P[publish<br/>library.publish → C9001… ; trace links; Jira comment]
  P --> L[learn<br/>team memory from edits, episode, summary]
  L --> E([done])
```

Registered with `@register("story_to_tests")` (`story_to_tests.py:369-392`). `MAX_CRITIC_LOOPS = 2`. The state is a
`TypedDict` (`StoryState`); old keys are kept "so runs saved before the plan step was removed still load" — checkpoint
compatibility matters because runs can wait at a gate across deployments.

### Node by node

* **gather** — `RequirementsAnalyst.gather_context` (see [09-agents.md](09-agents.md#94-design-side-agents-design_agentspy)) and
  `library.search(project, module)`: the published cases of that module, so the designer and critic avoid duplicates.
* **analyse** — runs the analyst and `clarify()`; stores `raw_questions` (everything the analyst wanted) next to `questions`
  (what will be asked), `assumptions`, `question_stats`; saves the assumptions; writes ambiguity and per-AC testability onto the
  `Requirement`. If there are questions, mismatches or open assumptions it drafts a **Jira comment** summarising them — passed
  through the output policy (`check_text`) — because posting it is a write that needs an approval:

```python
# backend/app/workflows/story_to_tests.py:95-109
    if plan["questions"] or report.mismatches or open_assumptions:
        st = plan["stats"]
        lines = [f"QAForge analysis of {state['story_key']} (ambiguity {report.ambiguity_score:.2f}). "
                 f"{st['raised']} questions considered, {st['asked']} need the PO; "
                 f"{st['from_context'] + st['from_decisions'] + st['from_knowledge_base']} answered from project context, "
                 f"earlier decisions or documents; {st['demoted']} assumed."]
        ...
        # posting it is a write to Jira: the next step asks a person to approve this exact text
        analysis["jira_comment"] = check_text("\n".join(lines), "jira_comment").text
```

* **comment_gate** (`analysis_comment`) — the approval names `jira.add_comment`; if approved, the orchestrator posts the
  exact approved text. A failed post is audited and "never loses the work already approved" (`_comment`, lines 53-61).
* **clarify_gate** (`clarify`) — skipped when there is nothing to ask. The person can answer questions, **correct an
  assumption by answering with its id** (`A-3`), or "proceed with assumptions" (every unanswered question becomes a labelled
  `A-n` assumption, "never a silent guess"). Every answer is remembered as a decision. **PO replies read from Jira** that a
  tester confirmed while the gate waited (`POST /api/work/stories/{key}/po-replies/{id}/confirm`) are added — wrapped as
  untrusted `po_reply` data because they are Jira text.
* **conditions** — Test Designer step A; rows in `test_conditions`.
* **design_cases** — Test Designer step B; on revision, new cases that duplicate a case named by the critic are dropped
  ("link, don't duplicate").
* **critic** — builds the set of *known sources* (story key, AC ids, related hits, code files, answers, assumption ids and
  sources, "project_context" (built-in standard checks), …) for grounding and runs `Critic.review`. `after_critic` loops back on `revise`.
* **make_data** — test data for the final case list.
* **save_drafts** — replaces this run's draft cases, flags cases the critic named as duplicates/ungrounded
  (`review_note="Flagged by critic"`), stores `CaseCodeRef` rows (the code each case was designed against — already checked
  against what the designer was shown) and datasets, and **samples drafts for online DeepEval scoring** in the background.
* **review_gate** (`review`) — payload: case keys, critique, conditions, and a note that publishing also comments on the
  Jira story (so the approval names `jira.add_comment`). The reviewer decides per case: approve, edit (with field edits), reject
  (with a reason), or asks for more cases on named topics (`more` → back to `design_cases`).
* **apply_review** — "nothing is approved by default": unlisted cases stay pending unless a `default` is given; a rejected
  review publishes nothing. Edits record a before/after `edit_diff` in `Feedback`.
* **publish** — `library.publish(...)` with the review approval id, trace links `requirement --tested_by--> test_case`, and
  a Jira comment listing the new library ids and ACs covered.
* **learn** — `learn_from_feedback` (errors only audited: "learning is optional"), an `Episode`, and the run summary
  (generated, status counts, acceptance rate, conditions, critic loops and score, lessons, question stats, assumptions,
  mismatches) shown on the run page and in metrics.

## 11.2 The test library (`testing/library.py`)

CLAUDE.md rule 20: **QAForge is the system of record for test cases and results.** TestRail was removed on purpose. **A case
enters the library only through an approved review gate:**

```python
# backend/app/testing/library.py:56-72
def publish(project: str, run_id: str, case_keys: list[str], approval_id: str) -> list[dict]:
    """Put approved cases of a run into the library. Refused without that run's approved review."""
    with session_scope() as s:
        a = s.get(Approval, approval_id)
        if a is None or a.run_id != run_id or a.gate != "review" or a.status != "approved":
            raise LibraryError("these cases have not been approved by a person", 403)
        numbers = [int(m.group(1)) for x in s.scalars(select(TestCase.external_id)) if x and (m := re.fullmatch(r"C(\d+)", x))]
        n = max(numbers, default=9000)
        ...
            if c.case_key in case_keys and c.status in ("approved", "edited"):
                n += 1
                c.external_id, c.status = f"C{n}", "published"
```

Published cases get library ids `C9001`, `C9002`, … (`external_id`).

**Current result of a case** (`cases()`, lines 160-199) is the newest of:

* a person's recorded result (`TestExecution`, append-only: pass / fail / blocked; failed or blocked needs a note of ≥5
  characters, `record()` lines 211-227), and
* the CI result of an automated test linked to the case, matched by `[case:<id>]`/`qaforge_case` evidence from JUnit, or by
  test name + file. CI results from another branch than the workspace's are ignored; **one failing linked test fails the
  case**; on a timestamp tie the person's result wins.

A result older than `RESULT_MAX_AGE_DAYS` (default 30) counts as **not run** — "last quarter's pass says nothing about this
release". Automation status per case: `automated` only when a linked test is **merged** in the repository *and* has passed in CI
at least once; `awaiting_approval` while a generated script waits for review; otherwise `manual`. Links are rebuilt on every
sync from `@pytest.mark.case("<id>")` / `[case:<id>]` markers in the repository's test files (`link_automation`).

`summary()` feeds the Test cases page and evidence: totals by result, automated count, P1 total, **P1 failed** and **P1 not
run** lists.

Endpoints: `GET /api/tests` (cases + summary for the current workspace), `POST /api/tests/results` (any member; name from the
session; audited).

### Which kind of test can check a case (`testing/case_types.py`)

Deterministic, no model call: `classify(case)` → `manual` (visual, usability, OTP, email inbox, "user-friendly"…), `browser`
(refresh, back button, keyboard, focus, layout…), `api` (status code, endpoint, JSON…), `unit` (rounding, limits, validation
rules…), with a plain reason. `split(cases, kind)` keeps the cases a chosen test kind can check and explains the rest — "a case
that can only be checked in a browser is never sent to API generation, where it used to come back as a skipped test that proves
nothing". Used by automation (see [12](12-automation-and-pull-requests.md)).

## 11.3 Tester work (`backend/app/work/`)

| Module | What it does |
|---|---|
| `service.py` | **My work** (`mine`): approvals the person may decide (filtered by `can_decide`; a lead also sees others' assigned items), cycle cases to run, test-evidence warnings for leads, and next steps for assigned stories. **Story status** (`story_status`): `questions` → `cases` → `review` → `automate` → `results`, plus `changed` when the story text's hash differs from what its newest cases were designed from (`StorySnapshot`). **Problems** for the home page (failed runs in 24 h, failed sync, model not answering, failing background jobs, agent budgets used up). Background `snapshot_stories` (flags changed stories, assigns unassigned stories to their Jira assignee matched by email) and `announce_waiting`. `job_ok`/`job_failed` track background jobs for Operations. |
| `notices.py` | In-app notices only (no email or chat, by design). `notify()` never raises and does not repeat the same text to the same person within a day. |
| `cycles.py` | A minimal test cycle: name, release, cases with assignees, results (recorded through `library.record`, so history is kept), a bug-draft offer for failed results (`manual_bug` workflow), and a lead's sign-off after which results cannot change. |
| `pulls.py` | Read-only GitHub PR access: find a story's PR/branch by its key, fetch its commits into QAForge's clone without switching the checkout, and **poll open PRs** to run the test-evidence check on new PR commits (see [14](14-test-evidence-and-coverage.md)) and notify when a story's PR moved. |
| `story_code.py` | The PR/branch a tester confirmed as a story's new code (`StoryCode`), read by `rag/story_code.py`. |
| `settings.py` | Per-workspace settings: `keep_data_internal` (forces internal model providers), `critical_modules` (test evidence), `online_eval_percent` (sampling). |
| `ask_scope.py` | `story_sources(project, viewer)` — Ask-QA story visibility by current assignment (leads/admins see everything). **Not referenced by any caller in the current code**; Ask-QA searches the whole workspace. |

Work endpoints (`api/work_routes.py`): `GET /api/work/mine`, `POST /api/work/notices/{id}/read`, `GET/PUT /api/work/assignments[/{story}]`,
`GET /api/work/stories/{key}/status`, `GET /api/work/stories/{key}/po-replies`, `POST …/po-replies/{id}/confirm`,
`GET …/automation-suggestion`, `GET …/automation-targets`, `GET/POST …/code`, `GET/PUT /api/workspace-settings`,
`GET /api/health/details`, `GET/POST /api/cycles`, `GET /api/cycles/{id}`, `POST /api/cycles/{id}/results|bug-draft|signoff`.

Story endpoints (`api/routes.py`): `GET /api/stories`, `GET /api/stories/{key}`, `POST /api/stories/{key}/generate`,
`POST /api/stories/{key}/automate`, `POST /api/assumptions/{id}/review`, `POST /api/stories/{key}/assumptions/confirm-all`,
`GET /api/coverage/{key}` (trace graph), `GET /api/admin/project-context`.
