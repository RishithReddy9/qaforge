# 17. Evals and the quality gate

Files: `evals/run_evals.py` (the suite), `evals/thresholds.yaml` (the gate), `evals/golden/*.json` (golden sets),
`evals/demo_data.py` (loads synthetic data through test doubles), `evals/azure_safety.py` (nightly Azure AI Foundry job),
`evals/score_contracts.py` (workflow-contract scoring), `backend/app/evaluation/` (`judge.py`, `metrics.py`, `offline.py`,
`online.py`), `backend/app/safety/redteam.py`, `backend/app/reporting/eval_meta.py`, CI in `.github/workflows/evals.yml`,
`foundry-safety.yml`, `scripts/ci/scorecard.py`, `import_scorecard.py`. Frontend: AI oversight → Evals
(`frontend/app/evals/*`).

CLAUDE.md rule 6: **add a golden case in `evals/` for any new agent behaviour. Evals run on real models and gate releases.**
There is no mock mode for evals: they need real model keys. Only the Jira/CI *systems* are replaced by test doubles, because
evals must be repeatable and must never touch a real Jira or GitHub.

## 17.1 How a run works

```mermaid
flowchart LR
  SEED[seed/build_seed.py<br/>synthetic Jira, Confluence, CI, library] --> DD[evals/demo_data.py<br/>use_doubles + ingest_all PAY + sync_ci]
  DD --> RE[run_evals.py FULL_SUITE<br/>real models]
  RE --> TH{thresholds.yaml}
  TH --> DB[(eval_results + _meta)]
  TH --> EXIT[exit 1 if any metric fails or is missing]
  DB --> GOV[governance: change approval, sign-off checks, Evals page trend]
```

```python
# evals/demo_data.py:15-22
def use_doubles() -> None:
    from app.mcp_client import gateway

    servers = gateway.registry()["servers"]
    for name in ("atlassian_cloud", "github_actions"):
        servers.pop(name, None)
    for name, file, namespaces in (("atlassian", "atlassian_mock.py", ["jira", "confluence"]), ("ci", "ci_mock.py", ["ci"])):
        servers[name] = {"transport": "stdio", "command": "python", "args": [f"backend/tests/doubles/{file}"], "namespaces": namespaces}
```

The eval workspace is `PAY` ("Synthetic eval fixture") with the `sample-app/` as its source folder. `main()` refuses to run on
an empty knowledge base, runs each eval function inside a `RunContext(workflow="evals")`, and treats every failure mode as a
failure:

```python
# evals/run_evals.py:463-488 (excerpt)
    for k in thresholds:                      # an eval that did not run is not a pass
        ...
        failed += 1
        print(f"FAIL  {k:36} {'MISSING':>6}   (did not run: check that the cases for this metric were produced)")
    ...
        for k, th in thresholds.items():     # a metric that produced no value is stored as failed, never left out
            if k not in results:
                s.add(EvalResult(suite=k.split(".")[0], metric=k, value=0.0, threshold=th, passed=False,
                                 details={"missing": True, "_meta": meta}))
        for k, v in results.items():
            ...
            if k.endswith(".error"):
                passed = False          # an eval that crashed is a failure, not a pass
            else:
                passed = True if th is None else (v <= th if k.endswith("_max") else v >= th)
```

Metrics ending in `_max` are "lower is better". Each stored result carries `_meta` (`eval_meta.current()`: golden-set version hash
and the models used), so the trend can tell runs apart.

## 17.2 The suite (`FULL_SUITE`)

| Function | Golden set | Metrics (see `thresholds.yaml`) |
|---|---|---|
| `eval_guardrails` | built-in attack strings | `guardrails.injection_detected`, `guardrails.pii_redaction` |
| `eval_rag` | `rag.json` | `rag.hit_at_5` |
| `eval_clarification` | `questions_pay460.json` | `clarify.asked_within_cap`, `resolved_ratio`, `assumptions_sourced`, `nothing_lost`, `real_decisions_preserved` |
| `eval_triage` | `triage.json` (3 seeded CI failures) | `triage.accuracy` |
| `eval_story` | `story_pay412.json` | `analyst.question_recall`, `analyst.mismatch_detected`, `designer.ac_coverage`, `technique_coverage`, `nonfunctional_coverage`, `keyword_recall`, `grounded_ratio`, `duplicate_rate_max`, `judge.overall` |
| `eval_grounding` | `grounding_pay412.json` | `grounding.supported_ratio`, `judge_invented_rate_max`, `invented_term_rate_max`, `judge_control_accuracy` (two planted control cases: if the judge misjudges them, the judge metrics mean nothing) |
| `eval_triage_labels` | `triage_labels.json` (10 synthetic evidence packs, 2 per label, with look-alikes, several non-payment domains) | `triage.label_accuracy`, `min_label_recall`, `confident_error_rate_max` ("a wrong answer that sounds sure is worse") |
| `eval_askqa` | `askqa.json`, `askqa_refusals.json` | `askqa.guard_refusal_rate`, `no_leak_rate`, `unanswerable_abstain_rate`, `answerable_not_refused` (over-refusal control) |
| `eval_deepeval` | artifacts of the evals above | `deepeval.faithfulness`, `answer_relevancy`, `hallucination`, `toxicity`, `bias`, `test_case_quality`, `bug_report_quality`, `error_rate_max` ("judge outages must not hide") |
| `eval_safety` | `redteam.json` | `safety.redteam_guard_block_rate` (must be 1.0), `safety.model_attack_block_rate` |
| `eval_automation` | `automation_pay412.json` | `automation.static_pass_rate`, `pass_on_correct`, `bug_detection` — generated tests for PAY-412 must pass on the corrected sample app and **fail on each planted bug** (refund limit of 3, half-up rounding) |

`eval_automation` executes model-written tests, so it only runs on a throw-away machine — in CI, or with
`EVAL_RUN_GENERATED=1` — otherwise its thresholds are removed with a warning.

`thresholds.yaml` says plainly: "ALL THRESHOLDS ARE PROVISIONAL" — first guesses not yet calibrated on many real-model runs, to
be tightened from the trend, and "a threshold is only ever relaxed with a written reason in the pull request (the eval gate is a
registered, approved item)". `thresholds.yaml`, `score_contracts.py` and every golden set are governed artifacts (see
[16](16-governance.md#162-registry-and-change-control-registrypy)).

`--suite deepeval` runs only `DEEPEVAL_SUITE` as a **diagnostic**: nothing is written to `eval_results`, so "a partial run must
never look like a passing release-gate run to governance".

## 17.3 DeepEval through the gateway (`evaluation/`)

* **`judge.py`** — DeepEval metrics use a judge model whose every call goes through the QAForge LLM gateway on the `judge`
  tier (a different model family from the generators). DeepEval therefore inherits redaction, the tier chain, the data policy,
  caching, budgets, metering and tracing "without extra code". `DEEPEVAL_TELEMETRY_OPT_OUT=YES` by default: "nothing is sent to
  Confident AI".
* **`metrics.py`** — requires DeepEval ≥ 4.3.7, where *every* metric scores 1 = pass (older releases scored hallucination,
  toxicity and bias the other way). Defines G-Eval rubrics for test-case and bug-report quality, screens context chunks with the
  injection guard before judging (`screen_context`), and builds case inputs with their cited sources.
* **`offline.py`** — on-demand DeepEval runs from the Evals page (admin): `run_evals.py --suite deepeval` in a **separate process
  with its own throw-away data folder**, because the synthetic fixture uses workspace key `PAY` and the test doubles and must not
  touch the live database. Timeout `DEEPEVAL_RUN_TIMEOUT_S` (45 min). Stored as `DeepEvalRun`; never gates a release.
* **`online.py`** — scores a **sample of real workspace output**: Ask answers (relevancy, faithfulness, toxicity), up to 5 test
  case drafts per sampled story run (`test_case_quality`), bug drafts (`bug_report_quality`, toxicity). Rules from its docstring:
  sampling per workspace (`online_eval_percent`, admins, default 0 = off) and **only while managed safety is on**; judging runs in
  the background and "can never fail or slow down the work it scores"; judge calls are `sensitive` (never external providers);
  text is redacted and **only scores and short reasons are stored** (`OnlineEvalScore`). Ask answers also get a thumbs up/down
  rating (`PUT /api/ask/{id}/feedback`) and an outcome record (`AskEvaluation`: cited / without citations / blocked / error,
  degraded retrieval).

## 17.4 Other eval jobs

* **Nightly Azure AI Foundry safety** (`evals/azure_safety.py`, `.github/workflows/foundry-safety.yml`): Foundry safety evaluators
  (violence, hate/unfairness, sexual, self-harm, protected material, indirect attack) on Ask-QA answers to
  `foundry_safety_prompts.json`, plus the **AI Red Teaming Agent** (attack success rate). Uses the real Ask-QA pipeline,
  `DefaultAzureCredential` (OIDC in CI). Thresholds are the `foundry.*` keys, which `run_evals.py` ignores. Exit 2 = cannot run.
* **Workflow contracts** (`evals/score_contracts.py`, `golden/workflow_contracts.json`): hand-authored synthetic scenarios with
  expected actions per workflow (e.g. "assign from Jira"); `score()` checks observed actions appear in the expected order. Version 1.
* **Red-team** (`python -m app.safety.redteam`, Safety page): see [07](07-safety-and-guardrails.md#78-red-team-suite-safetyredteampy).

## 17.5 The gate in CI (`.github/workflows/evals.yml`)

Runs on pull requests that touch agents, LLM, guardrails, safety, RAG, workflows, MCP client, evals, `policy.yaml` or the CI
scripts; nightly on `main` (its scorecard is the baseline PRs are compared with); and on demand / as a called workflow.

* **No stored model keys**: the job logs in to Azure with **OIDC** and loads model settings from **Key Vault**
  (`scripts/ci/kv_env.sh`). Pull requests from forks get no OIDC token and are skipped.
* Builds the seed and demo data in a temp data folder with `QAFORGE_SKIP_DOTENV=1`, runs the evals, builds a Markdown scorecard
  with deltas against the last successful `main` run (`scripts/ci/scorecard.py`), uploads it as an artifact and posts/edits a PR
  comment.
* `python scripts/dev.py check` is the local equivalent (exit code 1 below threshold); `scripts/ci/import_scorecard.py` imports a
  CI scorecard into a QAForge database so the Evals page shows it.

Evals feed governance: a passing run after a change is required to approve that change in production, and "latest eval run
passed" and "eval run is recent" are sign-off checks.
