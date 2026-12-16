# 21. Tests and test doubles

Folder: `backend/tests/` — `conftest.py`, `support/` (`fake_llm.py`, `fake_azure.py`, `fake_search.py`, `workspaces.py`),
`doubles/` (`atlassian_mock.py`, `ci_mock.py`), `fake_real_tools.py`, and the `test_*.py` files. Run with
`python scripts/dev.py test` or `cd backend && python -m pytest -q tests` (CI does the latter).

## 21.1 Principle: no mock mode in the app, fakes only in `tests/`

CLAUDE.md: "There is NO mock LLM mode — do not add one." The application always calls real models and real systems. The test
suite gets offline, deterministic behaviour by **replacing providers and servers from the outside**, never by a switch inside
`app/`:

| Real thing | Test replacement | How it is swapped |
|---|---|---|
| LLM providers | `support/fake_llm.FakeProvider` | `fake_llm.install()` rebinds `app.llm.gateway.get_provider` |
| Azure AI Search | `support/fake_search` (offline transport) | `fake_search.install()` |
| Azure Content Safety / Language | `support/fake_azure` | `azure_guardrails.set_client(fake)` in the tests that need it |
| Jira + Confluence MCP server | `doubles/atlassian_mock.py` (stdio MCP server) | registry entry replaced in `conftest.py` |
| GitHub Actions MCP server | `doubles/ci_mock.py` (stdio MCP server) | registry entry replaced in `conftest.py` |
| Jira Cloud / Confluence v2 / GitHub REST APIs | `fake_real_tools.py` (in-memory HTTP fakes) | used by `test_real_connectors.py` to run the *real* MCP servers end to end |

The same doubles are used by the evals (`evals/demo_data.py`) so eval runs never touch a real Jira or GitHub — but evals use
**real models**.

## 21.2 `conftest.py`

```python
# backend/tests/conftest.py:7-26 and 31-32 (excerpt)
_tmp = tempfile.mkdtemp(prefix="qaforge-test-")
os.environ["QAFORGE_DATA_DIR"] = _tmp
os.environ["LLM_CACHE_ENABLED"] = "false"
os.environ["SECURITY_SCAN_ON_SYNC"] = "false"     # tests that want a scan start one themselves
os.environ["SYNC_RETRY_BASE_S"] = "0"
os.environ["QAFORGE_SKIP_DOTENV"] = "1"          # never read the developer's real .env in tests
os.environ["QAFORGE_AUTH"] = "off"                # most tests use the self-asserted name; test_auth.py switches sign-in on for itself
os.environ["PYTHONUTF8"] = "1"                   # child processes print arrows/ticks: keep Windows consoles from breaking them
# Variables that point at real systems must not leak in from the shell either.
for _k in list(os.environ):
    if _k.startswith(("ATLASSIAN_", "JENKINS_", "GITHUB_", "AZURE_", "APPLICATIONINSIGHTS_", "CONTENT_SAFETY_",
                      "GUARDRAIL_", "GENAILAB_", "GROQ_", "GEMINI_", "CI_", "JIRA_", "CONFLUENCE_")):
        del os.environ[_k]
...
fake_search.install()
fake_llm.install()                                # the application itself has no mock mode; tests swap the provider
```

* A throw-away data folder, no `.env`, and every real-system variable removed from the environment before `app` is imported.
* `TestClient` is patched to send `X-QAForge-Workspace: PAY` by default (a test that wants another workspace passes its own).
* A session fixture creates the `PAY` workspace ("there is no default workspace"), ingests it and syncs CI through the doubles.
* `CODE_REPO_PATH` points at `sample-app/` for direct MCP calls.

## 21.3 The fake model (`support/fake_llm.py`)

"TEST-ONLY fake language model. It is NOT part of the application and cannot be switched on in a running QAForge." It answers
by **output schema name** with a rule-based generator that builds a schema-valid result from the structured `inputs` each agent
passes to `gateway.complete()` (see [09](09-agents.md#92-baseagent-basepy)):

| Schema | Generator |
|---|---|
| `AnalysisReport` | `_analysis` |
| `ConditionSet` | `_conditions` |
| `TestCaseSet` | `_cases` |
| `TestDataBundle` | `_data` |
| `CritiqueReport` | `_critique` |
| `ScriptBundle` | `_scripts` |
| `TriageResult` | `_triage` |
| `BugReport` | `_bug` |
| `HealProposal` | `_heal` |
| `QAAnswer` | `_qa` |
| `ResolutionBatch` | `_resolution` |
| `ContextDraft` | `_context_draft` |
| `JudgeScore` | `_judge` |
| `GroundingVerdicts` | `_grounding` |
| `MemoryLessons` | `_lessons` |
| `AppProfileDraft` | `_onboard` |

`hash_embed` gives deterministic bag-of-n-gram embeddings. "It proves plumbing, not model quality: quality is measured by
`evals/run_evals.py` on real models." A new agent needs a generator here (CLAUDE.md rule 4).

## 21.4 What the tests cover

| File | Covers |
|---|---|
| `test_auth.py` | setup, login, lockout, MFA (TOTP + recovery codes), sessions, CSRF, roles from governance, user administration |
| `test_entra.py` *(uncommitted)* | Entra ID sign-in offline with a local RSA key: flow cookie, state/nonce/tenant checks, role mapping, linking, refusals |
| `test_workspaces.py` | roles, membership on every request, per-call tool mapping, set-up health, automatic sync (rule 14: every new endpoint touching project data needs a membership test here) |
| `test_connections.py` | Setup connections against fake Jira/Confluence/GitHub on localhost |
| `test_repo_clone.py` | QAForge's managed clone and onboarding on it |
| `test_real_connectors.py` | the real MCP servers end to end against `fake_real_tools.py` |
| `test_rule_gaps.py` | rule 3 (document text reaches a model only inside `<untrusted_data>`) and rule 15 (MCP servers read the mapping per call) |
| `test_safety.py`, `test_redteam.py`, `test_azure_guardrails.py`, `test_nemo_threads.py`, `test_agent_controls.py`, `test_security_review.py` | the safety rules, red-team guard suite, output policy, content safety, provider content filters, local/azure/both modes, NeMo threading, kill switch and budgets, and regression tests for holes found in a security review |
| `test_llm_fallback.py`, `test_metrics.py` | 401/403/404 fall through, 400 stops; cost from real prices and the Metrics page |
| `test_workflows.py`, `test_clarification.py` | story → tests end to end with the fake model; context-first clarification |
| `test_library.py` | publishing only after approval, recording results, CI results, readiness, evidence |
| `test_automation_quality.py`, `test_generated_checks.py`, `test_publish_pr.py` | test contract, case routing, static checks, run-before-review; pytest checks; `code.publish_branch_pr` with a real temporary git repo, a bare remote, a fake GitHub API and the real approval gates |
| `test_release_gate.py`, `test_findings_coverage.py`, `test_ci_report_expiry.py` | the git fact collector on a real temporary repo and its warnings; code context, non-functional cases and CI coverage; expired CI reports |
| `test_onboarding.py` | scan, draft, confirm, version, drift, agent context |
| `test_governance.py`, `test_governance_page.py`, `test_release_evidence.py` | registry/change control, audit seal, retention, readiness; the page; eval evidence on change approvals, sign-off records, evidence pack |
| `test_reports.py`, `test_detail_reports.py`, `test_report_exports.py`, `test_langfuse_traces.py` | reports, who may see them, HTML/PDF export, Langfuse workspace isolation |
| `test_deepeval.py`, `test_deepeval_online_offline.py`, `test_evals_trend.py` | DeepEval plumbing with a scripted judge, online sampling rules and storage, eval trends and golden functions |

## 21.5 The test doubles

* `doubles/atlassian_mock.py` — a stdio MCP server mirroring the real `atlassian_cloud.py` tool names, backed by
  `seed/atlassian.json` copied into `data/mock_state/` (`mcp-servers/_common.load_state`), so writes (comments, issues) are
  persisted per test run.
* `doubles/ci_mock.py` — a GitHub Actions stand-in from `seed/ci.json`: runs, logs, evidence (with DOM snapshots), history,
  rerun, quarantine and coverage.

## 21.6 Frontend checks

There are no frontend unit tests; `npm run build` (type-check + build) runs in CI. CLAUDE.md asks for screenshots of every page
at 1360 px and 390 px, light and dark, after UI changes.
