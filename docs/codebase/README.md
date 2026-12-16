# QAForge codebase guide

A complete technical walk-through of the QAForge code, from the request entering the API to the pull request leaving it,
written for engineers who will change it. Each section explains what a part does, how data flows in and out, and why it is
built that way, with code quoted from the files (path and line numbers as of this writing) and Mermaid diagrams.

Read `CLAUDE.md` (repository root) alongside this guide: it states the rules the code follows, and this guide points to where
each rule is enforced.

> **Working-tree note.** At the time of writing the working tree contained uncommitted changes: Microsoft Entra ID sign-in
> (`backend/app/auth/entra.py`, `entra_sign_in` in `auth/service.py`, the `/api/auth/entra/*` routes, the `ExternalIdentity`
> table, login and account page changes, `backend/tests/test_entra.py`), observability/Langfuse changes, and doc and
> `.env.example` updates. They are documented here as part of the codebase. Line numbers refer to the working tree.

## Sections

**Platform**

1. [Overview and architecture](01-overview-architecture.md) — product flow, components, key decisions, code layout
2. [Startup, configuration and the database](02-startup-config-database.md) — `main.py`, background threads, middleware order, settings, SQLite, the tables
3. [Authentication, sessions, MFA, roles and Entra ID](03-auth.md) — local accounts, scrypt, TOTP, sessions, CSRF, roles from `policy.yaml`, four-eyes, OIDC + PKCE
4. [Workspaces, connections and sync](04-workspaces-connections-sync.md) — workspace isolation, the managed git clone, encrypted credentials, incremental sync
5. [Retrieval (RAG)](05-rag.md) — ingestion, type-aware chunking, Azure AI Search hybrid search, the trace graph, PR code
6. [The LLM gateway](06-llm-gateway.md) — tiers, `models.yaml`, providers, fallback, data boundary, caching, budgets, cost
7. [Safety and guardrails](07-safety-and-guardrails.md) — `wrap_untrusted`, PII/secret redaction, Presidio, Prompt Shields, NeMo, output policy, code checks, red-team
8. [The MCP gateway and servers](08-mcp-gateway-and-servers.md) — `servers.yaml`, allow-lists, sealed single-use approvals, Jira/GitHub/code servers

**AI and workflows**

9. [Agents](09-agents.md) — spec YAML + prompt + schema, `BaseAgent`, every agent, context-first clarification, memory
10. [The workflow engine](10-workflow-engine.md) — LangGraph, checkpoints, `engine.gate()`, deciding approvals, budgets, traces
11. [Story to reviewed test cases, the test library, tester work](11-story-to-tests.md) — the main workflow, critic loop, review, publishing, results, My work, cycles
12. [Automation and pull requests](12-automation-and-pull-requests.md) — targets, test contract, validation, sandboxed pre-run, the two code gates
13. [CI results and failure triage](13-ci-results-and-triage.md) — polling, auto-triage, bug/quarantine/heal/rerun, retest on fix, measured coverage
14. [Test evidence and application onboarding](14-test-evidence-onboarding.md) — impact analyzer (warns, never blocks), app profiles

**Trust and operations**

15. [Reports, metrics and observability](15-reports-metrics-observability.md) — spans, App Insights, Langfuse, Metrics page, downloadable reports
16. [Governance](16-governance.md) — policy as code, change control, hash-chained audit, retention, sign-off checks, release sign-off
17. [Evals and the quality gate](17-evals.md) — golden sets, thresholds, DeepEval, online evals, Foundry nightly, CI gate
18. [The frontend](18-frontend.md) — shell, every page, tour, command palette, theme, patterns
19. [Deployment, scripts and CI/CD](19-deployment-scripts-ci.md) — Docker Compose, Caddy, Azure pipeline, `dev.py`, seed and sample app
20. [API reference](20-api-reference.md) — every endpoint with handler and required role
21. [Tests and test doubles](21-tests-and-test-doubles.md) — offline test strategy, the fake model, MCP doubles, what each test file covers

## Where CLAUDE.md rules are enforced

| Rule | Enforced in |
|---|---|
| 1 Agents ask for a tier | `llm/gateway.tier_chain`, `agents/base.ask` ([06](06-llm-gateway.md), [09](09-agents.md)) |
| 2 Writes go through `mcp_gateway.call(..., approval_id=...)` | `mcp_client/gateway.check_policy`, `servers.yaml`, `policy.yaml` ([08](08-mcp-gateway-and-servers.md)) |
| 3 Untrusted text wrapped; PII/secrets redacted | `guardrails/input_guards.wrap_untrusted`, `redactor` in the gateway ([07](07-safety-and-guardrails.md)) |
| 4 New agent = spec + prompt + schema (+ fake generator) | `agents/registry.py`, `schemas.py`, `tests/support/fake_llm.py` ([09](09-agents.md), [21](21-tests-and-test-doubles.md)) |
| 5 `engine.gate()` in a node with no other work | `workflows/engine.gate` ([10](10-workflow-engine.md#103-enginegate--human-in-the-loop)) |
| 6 Golden case for new agent behaviour | `evals/` ([17](17-evals.md)) |
| 7 Raw analyst questions never forwarded | `agents/clarification.triage_questions` ([09](09-agents.md#96-context-first-clarification-clarificationpy)) |
| 8 Code gates need lead/admin + second person | `governance/roles.authorize_gate`, `policy.yaml: four_eyes_gates` ([03](03-auth.md#34-roles-and-permissions-governancerolespy)) |
| 9 Only add tables | `db/session.init_db`, `db/migrations.py` ([02](02-startup-config-database.md#schema-evolution-rule-dbmigrationspy)) |
| 10–11 Secrets and TLS | `connections/persistence.py`, `auth/crypto.py`, `truststore` everywhere ([04](04-workspaces-connections-sync.md), [15](15-reports-metrics-observability.md)) |
| 12 Sessions, CSRF, `QAFORGE_AUTH=off` | `auth/middleware.py` ([03](03-auth.md)) |
| 14–16 Workspaces | `workspaces/context.current/check`, `middleware.py`, `mcp-servers/_common.ws_value`, `RunContext` ([04](04-workspaces-connections-sync.md)) |
| 18 Coverage measured by CI | `coverage/` ([13](13-ci-results-and-triage.md#135-measured-coverage-coverage)) |
| 19 QAForge clones repos itself; never touches a chosen folder | `workspaces/repo.py` ([04](04-workspaces-connections-sync.md#44-qaforges-own-clone-of-the-repository-workspacesrepopy)) |
| 20 Library is the system of record; entry only via approved review | `testing/library.publish` ([11](11-story-to-tests.md#112-the-test-library-testinglibrarypy)) |

## Places where the code and older docs differ

* **RAG backend**: CLAUDE.md mentions "numpy + FTS5 for RAG"; the code uses **Azure AI Search only** (numpy only holds
  embedding vectors). See [05](05-rag.md).
* **Sidebar labels**: CLAUDE.md lists "Failures" and "Test evidence"; the menu shows **Triage Board** and **Impact Analyzer**
  (`frontend/app/lib/nav.ts`). See [18](18-frontend.md#menu-libnavts).
* **Workflow name**: the automation workflow is registered as `automate_story` (`workflows/automation.py:22`).
* **Unused module**: `backend/app/work/ask_scope.py` (`story_sources`) has no caller.
* `docs/ROADMAP.md` is marked historical by its own header.

## File map

Every source file in the repository (outside `docs/` and generated files) and the section that explains it. UI primitives in
`frontend/components/ui/`, agent specs and prompts are explained as groups in their section.

### `(root)`

| File | Section |
|---|---|
| `.env.example` | [02](02-startup-config-database.md) |
| `.gitleaksignore` | [19](19-deployment-scripts-ci.md) |
| `.mcp.json` | [08](08-mcp-gateway-and-servers.md) |
| `CLAUDE.md` | [01](01-overview-architecture.md) |
| `README.md` | [01](01-overview-architecture.md) |
| `project_context.yaml` | [09](09-agents.md) |
| `ruff.toml` | [19](19-deployment-scripts-ci.md) |

### `.github`

| File | Section |
|---|---|
| `.github/dependabot.yml` | [19](19-deployment-scripts-ci.md) |
| `.github/workflows/ci.yml` | [19](19-deployment-scripts-ci.md) |
| `.github/workflows/deploy.yml` | [19](19-deployment-scripts-ci.md) |
| `.github/workflows/evals.yml` | [19](19-deployment-scripts-ci.md) |
| `.github/workflows/foundry-safety.yml` | [19](19-deployment-scripts-ci.md) |
| `.github/workflows/release.yml` | [19](19-deployment-scripts-ci.md) |

### `backend`

| File | Section |
|---|---|
| `backend/Dockerfile` | [19](19-deployment-scripts-ci.md) |
| `backend/requirements-eval.txt` | [19](19-deployment-scripts-ci.md) |
| `backend/requirements-foundry.txt` | [19](19-deployment-scripts-ci.md) |
| `backend/requirements-safety.txt` | [19](19-deployment-scripts-ci.md) |
| `backend/requirements.txt` | [19](19-deployment-scripts-ci.md) |
| `backend/tests/conftest.py` | [21](21-tests-and-test-doubles.md) |
| `backend/tests/doubles/atlassian_mock.py` | [21](21-tests-and-test-doubles.md) |
| `backend/tests/doubles/ci_mock.py` | [21](21-tests-and-test-doubles.md) |
| `backend/tests/fake_real_tools.py` | [21](21-tests-and-test-doubles.md) |
| `backend/tests/support/__init__.py` | [21](21-tests-and-test-doubles.md) |
| `backend/tests/support/fake_azure.py` | [21](21-tests-and-test-doubles.md) |
| `backend/tests/support/fake_llm.py` | [21](21-tests-and-test-doubles.md) |
| `backend/tests/support/fake_search.py` | [21](21-tests-and-test-doubles.md) |
| `backend/tests/support/workspaces.py` | [21](21-tests-and-test-doubles.md) |
| `backend/tests/test_agent_controls.py` | [21](21-tests-and-test-doubles.md) |
| `backend/tests/test_auth.py` | [21](21-tests-and-test-doubles.md) |
| `backend/tests/test_automation_quality.py` | [21](21-tests-and-test-doubles.md) |
| `backend/tests/test_azure_guardrails.py` | [21](21-tests-and-test-doubles.md) |
| `backend/tests/test_ci_report_expiry.py` | [21](21-tests-and-test-doubles.md) |
| `backend/tests/test_clarification.py` | [21](21-tests-and-test-doubles.md) |
| `backend/tests/test_connections.py` | [21](21-tests-and-test-doubles.md) |
| `backend/tests/test_deepeval.py` | [21](21-tests-and-test-doubles.md) |
| `backend/tests/test_deepeval_online_offline.py` | [21](21-tests-and-test-doubles.md) |
| `backend/tests/test_detail_reports.py` | [21](21-tests-and-test-doubles.md) |
| `backend/tests/test_entra.py` | [21](21-tests-and-test-doubles.md) |
| `backend/tests/test_evals_trend.py` | [21](21-tests-and-test-doubles.md) |
| `backend/tests/test_findings_coverage.py` | [21](21-tests-and-test-doubles.md) |
| `backend/tests/test_generated_checks.py` | [21](21-tests-and-test-doubles.md) |
| `backend/tests/test_governance.py` | [21](21-tests-and-test-doubles.md) |
| `backend/tests/test_governance_page.py` | [21](21-tests-and-test-doubles.md) |
| `backend/tests/test_langfuse_traces.py` | [21](21-tests-and-test-doubles.md) |
| `backend/tests/test_library.py` | [21](21-tests-and-test-doubles.md) |
| `backend/tests/test_llm_fallback.py` | [21](21-tests-and-test-doubles.md) |
| `backend/tests/test_metrics.py` | [21](21-tests-and-test-doubles.md) |
| `backend/tests/test_nemo_threads.py` | [21](21-tests-and-test-doubles.md) |
| `backend/tests/test_onboarding.py` | [21](21-tests-and-test-doubles.md) |
| `backend/tests/test_publish_pr.py` | [21](21-tests-and-test-doubles.md) |
| `backend/tests/test_real_connectors.py` | [21](21-tests-and-test-doubles.md) |
| `backend/tests/test_redteam.py` | [21](21-tests-and-test-doubles.md) |
| `backend/tests/test_release_evidence.py` | [21](21-tests-and-test-doubles.md) |
| `backend/tests/test_release_gate.py` | [21](21-tests-and-test-doubles.md) |
| `backend/tests/test_repo_clone.py` | [21](21-tests-and-test-doubles.md) |
| `backend/tests/test_report_exports.py` | [21](21-tests-and-test-doubles.md) |
| `backend/tests/test_reports.py` | [21](21-tests-and-test-doubles.md) |
| `backend/tests/test_rule_gaps.py` | [21](21-tests-and-test-doubles.md) |
| `backend/tests/test_safety.py` | [21](21-tests-and-test-doubles.md) |
| `backend/tests/test_security_review.py` | [21](21-tests-and-test-doubles.md) |
| `backend/tests/test_workflows.py` | [21](21-tests-and-test-doubles.md) |
| `backend/tests/test_workspaces.py` | [21](21-tests-and-test-doubles.md) |

### `backend/app`

| File | Section |
|---|---|
| `backend/app/__init__.py` | [01](01-overview-architecture.md) |
| `backend/app/main.py` | [02](02-startup-config-database.md) |

### `backend/app/agents`

| File | Section |
|---|---|
| `backend/app/agents/__init__.py` | [09](09-agents.md) |
| `backend/app/agents/ai_checks.py` | [09](09-agents.md) |
| `backend/app/agents/base.py` | [09](09-agents.md) |
| `backend/app/agents/clarification.py` | [09](09-agents.md) |
| `backend/app/agents/design_agents.py` | [09](09-agents.md) |
| `backend/app/agents/nfr_checks.py` | [09](09-agents.md) |
| `backend/app/agents/ops_agents.py` | [09](09-agents.md) |
| `backend/app/agents/prompts/app_onboarder.md` | [09](09-agents.md) |
| `backend/app/agents/prompts/ask_qa.md` | [09](09-agents.md) |
| `backend/app/agents/prompts/automation_engineer.md` | [09](09-agents.md) |
| `backend/app/agents/prompts/bug_reporter.md` | [09](09-agents.md) |
| `backend/app/agents/prompts/critic.md` | [09](09-agents.md) |
| `backend/app/agents/prompts/failure_triage.md` | [09](09-agents.md) |
| `backend/app/agents/prompts/requirements_analyst.md` | [09](09-agents.md) |
| `backend/app/agents/prompts/self_healing.md` | [09](09-agents.md) |
| `backend/app/agents/prompts/test_data.md` | [09](09-agents.md) |
| `backend/app/agents/prompts/test_designer.md` | [09](09-agents.md) |
| `backend/app/agents/prompts/test_designer_conditions.md` | [09](09-agents.md) |
| `backend/app/agents/registry.py` | [09](09-agents.md) |
| `backend/app/agents/schemas.py` | [09](09-agents.md) |
| `backend/app/agents/specs/app_onboarder.yaml` | [09](09-agents.md) |
| `backend/app/agents/specs/ask_qa.yaml` | [09](09-agents.md) |
| `backend/app/agents/specs/automation_engineer.yaml` | [09](09-agents.md) |
| `backend/app/agents/specs/bug_reporter.yaml` | [09](09-agents.md) |
| `backend/app/agents/specs/context_drafter.yaml` | [09](09-agents.md) |
| `backend/app/agents/specs/critic.yaml` | [09](09-agents.md) |
| `backend/app/agents/specs/deepeval_judge.yaml` | [09](09-agents.md) |
| `backend/app/agents/specs/failure_triage.yaml` | [09](09-agents.md) |
| `backend/app/agents/specs/memory.yaml` | [09](09-agents.md) |
| `backend/app/agents/specs/orchestrator.yaml` | [09](09-agents.md) |
| `backend/app/agents/specs/question_resolver.yaml` | [09](09-agents.md) |
| `backend/app/agents/specs/requirements_analyst.yaml` | [09](09-agents.md) |
| `backend/app/agents/specs/reranker.yaml` | [09](09-agents.md) |
| `backend/app/agents/specs/self_healing.yaml` | [09](09-agents.md) |
| `backend/app/agents/specs/test_data.yaml` | [09](09-agents.md) |
| `backend/app/agents/specs/test_designer.yaml` | [09](09-agents.md) |

### `backend/app/api`

| File | Section |
|---|---|
| `backend/app/api/__init__.py` | [20](20-api-reference.md) |
| `backend/app/api/auth_routes.py` | [03](03-auth.md) |
| `backend/app/api/case_routes.py` | [11](11-story-to-tests.md) |
| `backend/app/api/connections_routes.py` | [04](04-workspaces-connections-sync.md) |
| `backend/app/api/gate_routes.py` | [14](14-test-evidence-onboarding.md) |
| `backend/app/api/governance_routes.py` | [16](16-governance.md) |
| `backend/app/api/onboarding_routes.py` | [14](14-test-evidence-onboarding.md) |
| `backend/app/api/report_routes.py` | [15](15-reports-metrics-observability.md) |
| `backend/app/api/routes.py` | [20](20-api-reference.md) |
| `backend/app/api/work_routes.py` | [11](11-story-to-tests.md) |
| `backend/app/api/workspace_routes.py` | [04](04-workspaces-connections-sync.md) |

### `backend/app/auth`

| File | Section |
|---|---|
| `backend/app/auth/__init__.py` | [03](03-auth.md) |
| `backend/app/auth/cli.py` | [03](03-auth.md) |
| `backend/app/auth/crypto.py` | [03](03-auth.md) |
| `backend/app/auth/entra.py` | [03](03-auth.md) |
| `backend/app/auth/middleware.py` | [03](03-auth.md) |
| `backend/app/auth/passwords.py` | [03](03-auth.md) |
| `backend/app/auth/service.py` | [03](03-auth.md) |
| `backend/app/auth/totp.py` | [03](03-auth.md) |

### `backend/app/connections`

| File | Section |
|---|---|
| `backend/app/connections/__init__.py` | [04](04-workspaces-connections-sync.md) |
| `backend/app/connections/discover.py` | [04](04-workspaces-connections-sync.md) |
| `backend/app/connections/persistence.py` | [04](04-workspaces-connections-sync.md) |
| `backend/app/connections/store.py` | [04](04-workspaces-connections-sync.md) |

### `backend/app/core`

| File | Section |
|---|---|
| `backend/app/core/__init__.py` | [02](02-startup-config-database.md) |
| `backend/app/core/config.py` | [02](02-startup-config-database.md) |
| `backend/app/core/netguard.py` | [02](02-startup-config-database.md) |
| `backend/app/core/observability.py` | [15](15-reports-metrics-observability.md) |

### `backend/app/coverage`

| File | Section |
|---|---|
| `backend/app/coverage/__init__.py` | [13](13-ci-results-and-triage.md) |
| `backend/app/coverage/parse.py` | [13](13-ci-results-and-triage.md) |
| `backend/app/coverage/service.py` | [13](13-ci-results-and-triage.md) |

### `backend/app/db`

| File | Section |
|---|---|
| `backend/app/db/__init__.py` | [02](02-startup-config-database.md) |
| `backend/app/db/base.py` | [02](02-startup-config-database.md) |
| `backend/app/db/migrations.py` | [02](02-startup-config-database.md) |
| `backend/app/db/models.py` | [02](02-startup-config-database.md) |
| `backend/app/db/session.py` | [02](02-startup-config-database.md) |

### `backend/app/evaluation`

| File | Section |
|---|---|
| `backend/app/evaluation/__init__.py` | [17](17-evals.md) |
| `backend/app/evaluation/judge.py` | [17](17-evals.md) |
| `backend/app/evaluation/metrics.py` | [17](17-evals.md) |
| `backend/app/evaluation/offline.py` | [17](17-evals.md) |
| `backend/app/evaluation/online.py` | [17](17-evals.md) |

### `backend/app/gate`

| File | Section |
|---|---|
| `backend/app/gate/__init__.py` | [14](14-test-evidence-onboarding.md) |
| `backend/app/gate/analyzer.py` | [14](14-test-evidence-onboarding.md) |
| `backend/app/gate/service.py` | [14](14-test-evidence-onboarding.md) |

### `backend/app/governance`

| File | Section |
|---|---|
| `backend/app/governance/__init__.py` | [16](16-governance.md) |
| `backend/app/governance/audit_seal.py` | [16](16-governance.md) |
| `backend/app/governance/dashboard.py` | [16](16-governance.md) |
| `backend/app/governance/policy.py` | [16](16-governance.md) |
| `backend/app/governance/policy.yaml` | [16](16-governance.md) |
| `backend/app/governance/readiness.py` | [16](16-governance.md) |
| `backend/app/governance/registry.py` | [16](16-governance.md) |
| `backend/app/governance/release.py` | [16](16-governance.md) |
| `backend/app/governance/retention.py` | [16](16-governance.md) |
| `backend/app/governance/roles.py` | [03](03-auth.md) |

### `backend/app/guardrails`

| File | Section |
|---|---|
| `backend/app/guardrails/__init__.py` | [07](07-safety-and-guardrails.md) |
| `backend/app/guardrails/check-test-script.cjs` | [07](07-safety-and-guardrails.md) |
| `backend/app/guardrails/input_guards.py` | [07](07-safety-and-guardrails.md) |
| `backend/app/guardrails/output_guards.py` | [07](07-safety-and-guardrails.md) |

### `backend/app/llm`

| File | Section |
|---|---|
| `backend/app/llm/__init__.py` | [06](06-llm-gateway.md) |
| `backend/app/llm/gateway.py` | [06](06-llm-gateway.md) |
| `backend/app/llm/models.yaml` | [06](06-llm-gateway.md) |
| `backend/app/llm/pricing.py` | [06](06-llm-gateway.md) |
| `backend/app/llm/providers.py` | [06](06-llm-gateway.md) |

### `backend/app/mcp_client`

| File | Section |
|---|---|
| `backend/app/mcp_client/__init__.py` | [08](08-mcp-gateway-and-servers.md) |
| `backend/app/mcp_client/approvals.py` | [08](08-mcp-gateway-and-servers.md) |
| `backend/app/mcp_client/gateway.py` | [08](08-mcp-gateway-and-servers.md) |
| `backend/app/mcp_client/servers.yaml` | [08](08-mcp-gateway-and-servers.md) |

### `backend/app/memory`

| File | Section |
|---|---|
| `backend/app/memory/__init__.py` | [09](09-agents.md) |
| `backend/app/memory/service.py` | [09](09-agents.md) |

### `backend/app/onboarding`

| File | Section |
|---|---|
| `backend/app/onboarding/__init__.py` | [14](14-test-evidence-onboarding.md) |
| `backend/app/onboarding/agent.py` | [14](14-test-evidence-onboarding.md) |
| `backend/app/onboarding/scanner.py` | [14](14-test-evidence-onboarding.md) |
| `backend/app/onboarding/service.py` | [14](14-test-evidence-onboarding.md) |

### `backend/app/rag`

| File | Section |
|---|---|
| `backend/app/rag/__init__.py` | [05](05-rag.md) |
| `backend/app/rag/azure_search.py` | [05](05-rag.md) |
| `backend/app/rag/chunking.py` | [05](05-rag.md) |
| `backend/app/rag/graph.py` | [05](05-rag.md) |
| `backend/app/rag/ingest.py` | [05](05-rag.md) |
| `backend/app/rag/retriever.py` | [05](05-rag.md) |
| `backend/app/rag/story_code.py` | [05](05-rag.md) |

### `backend/app/reporting`

| File | Section |
|---|---|
| `backend/app/reporting/__init__.py` | [15](15-reports-metrics-observability.md) |
| `backend/app/reporting/coverage_report.py` | [15](15-reports-metrics-observability.md) |
| `backend/app/reporting/detail.py` | [15](15-reports-metrics-observability.md) |
| `backend/app/reporting/eval_meta.py` | [15](15-reports-metrics-observability.md) |
| `backend/app/reporting/evidence_pack.py` | [15](15-reports-metrics-observability.md) |
| `backend/app/reporting/langfuse.py` | [15](15-reports-metrics-observability.md) |
| `backend/app/reporting/metrics.py` | [15](15-reports-metrics-observability.md) |
| `backend/app/reporting/pdf.py` | [15](15-reports-metrics-observability.md) |
| `backend/app/reporting/report_pdfs.py` | [15](15-reports-metrics-observability.md) |
| `backend/app/reporting/reports.py` | [15](15-reports-metrics-observability.md) |

### `backend/app/safety`

| File | Section |
|---|---|
| `backend/app/safety/__init__.py` | [07](07-safety-and-guardrails.md) |
| `backend/app/safety/agent_limits.py` | [06](06-llm-gateway.md) |
| `backend/app/safety/azure_guardrails.py` | [07](07-safety-and-guardrails.md) |
| `backend/app/safety/nemo.py` | [07](07-safety-and-guardrails.md) |
| `backend/app/safety/output_policy.py` | [07](07-safety-and-guardrails.md) |
| `backend/app/safety/redteam.py` | [07](07-safety-and-guardrails.md) |

### `backend/app/services`

| File | Section |
|---|---|
| `backend/app/services/__init__.py` | [13](13-ci-results-and-triage.md) |
| `backend/app/services/ops.py` | [13](13-ci-results-and-triage.md) |

### `backend/app/sync`

| File | Section |
|---|---|
| `backend/app/sync/__init__.py` | [04](04-workspaces-connections-sync.md) |
| `backend/app/sync/service.py` | [04](04-workspaces-connections-sync.md) |

### `backend/app/testing`

| File | Section |
|---|---|
| `backend/app/testing/__init__.py` | [12](12-automation-and-pull-requests.md) |
| `backend/app/testing/case_types.py` | [11](11-story-to-tests.md) |
| `backend/app/testing/contract.py` | [12](12-automation-and-pull-requests.md) |
| `backend/app/testing/frameworks.py` | [12](12-automation-and-pull-requests.md) |
| `backend/app/testing/generated_checks.py` | [12](12-automation-and-pull-requests.md) |
| `backend/app/testing/isolated_runner.py` | [12](12-automation-and-pull-requests.md) |
| `backend/app/testing/library.py` | [11](11-story-to-tests.md) |
| `backend/app/testing/preflight.py` | [12](12-automation-and-pull-requests.md) |
| `backend/app/testing/script_validation.py` | [12](12-automation-and-pull-requests.md) |

### `backend/app/work`

| File | Section |
|---|---|
| `backend/app/work/__init__.py` | [11](11-story-to-tests.md) |
| `backend/app/work/ask_scope.py` | [11](11-story-to-tests.md) |
| `backend/app/work/cycles.py` | [11](11-story-to-tests.md) |
| `backend/app/work/notices.py` | [11](11-story-to-tests.md) |
| `backend/app/work/pulls.py` | [11](11-story-to-tests.md) |
| `backend/app/work/service.py` | [11](11-story-to-tests.md) |
| `backend/app/work/settings.py` | [04](04-workspaces-connections-sync.md) |
| `backend/app/work/story_code.py` | [11](11-story-to-tests.md) |

### `backend/app/workflows`

| File | Section |
|---|---|
| `backend/app/workflows/__init__.py` | [13](13-ci-results-and-triage.md) |
| `backend/app/workflows/automation.py` | [12](12-automation-and-pull-requests.md) |
| `backend/app/workflows/engine.py` | [10](10-workflow-engine.md) |
| `backend/app/workflows/failure_triage.py` | [13](13-ci-results-and-triage.md) |
| `backend/app/workflows/manual_bug.py` | [13](13-ci-results-and-triage.md) |
| `backend/app/workflows/publish.py` | [12](12-automation-and-pull-requests.md) |
| `backend/app/workflows/story_to_tests.py` | [11](11-story-to-tests.md) |

### `backend/app/workspaces`

| File | Section |
|---|---|
| `backend/app/workspaces/__init__.py` | [04](04-workspaces-connections-sync.md) |
| `backend/app/workspaces/context.py` | [04](04-workspaces-connections-sync.md) |
| `backend/app/workspaces/middleware.py` | [04](04-workspaces-connections-sync.md) |
| `backend/app/workspaces/repo.py` | [04](04-workspaces-connections-sync.md) |
| `backend/app/workspaces/service.py` | [04](04-workspaces-connections-sync.md) |

### `deploy`

| File | Section |
|---|---|
| `deploy/.env.example` | [19](19-deployment-scripts-ci.md) |
| `deploy/Caddyfile` | [19](19-deployment-scripts-ci.md) |
| `deploy/docker-compose.acr.yml` | [19](19-deployment-scripts-ci.md) |
| `deploy/docker-compose.yml` | [19](19-deployment-scripts-ci.md) |

### `evals`

| File | Section |
|---|---|
| `evals/azure_safety.py` | [17](17-evals.md) |
| `evals/demo_data.py` | [17](17-evals.md) |
| `evals/golden/askqa.json` | [17](17-evals.md) |
| `evals/golden/askqa_refusals.json` | [17](17-evals.md) |
| `evals/golden/automation_pay412.json` | [17](17-evals.md) |
| `evals/golden/foundry_safety_prompts.json` | [17](17-evals.md) |
| `evals/golden/grounding_pay412.json` | [17](17-evals.md) |
| `evals/golden/questions_pay460.json` | [17](17-evals.md) |
| `evals/golden/rag.json` | [17](17-evals.md) |
| `evals/golden/redteam.json` | [17](17-evals.md) |
| `evals/golden/story_pay412.json` | [17](17-evals.md) |
| `evals/golden/triage.json` | [17](17-evals.md) |
| `evals/golden/triage_labels.json` | [17](17-evals.md) |
| `evals/golden/workflow_contracts.json` | [17](17-evals.md) |
| `evals/run_evals.py` | [17](17-evals.md) |
| `evals/score_contracts.py` | [17](17-evals.md) |
| `evals/thresholds.yaml` | [17](17-evals.md) |

### `frontend`

| File | Section |
|---|---|
| `frontend/.dockerignore` | [18](18-frontend.md) |
| `frontend/AGENTS.md` | [18](18-frontend.md) |
| `frontend/Dockerfile` | [18](18-frontend.md) |
| `frontend/app/account/page.tsx` | [18](18-frontend.md) |
| `frontend/app/admin/page.tsx` | [18](18-frontend.md) |
| `frontend/app/ask/page.tsx` | [18](18-frontend.md) |
| `frontend/app/components/AppShell.tsx` | [18](18-frontend.md) |
| `frontend/app/components/AuthCard.tsx` | [18](18-frontend.md) |
| `frontend/app/components/Automation.tsx` | [18](18-frontend.md) |
| `frontend/app/components/CommandPalette.tsx` | [18](18-frontend.md) |
| `frontend/app/components/DetailReport.tsx` | [18](18-frontend.md) |
| `frontend/app/components/DiffView.tsx` | [18](18-frontend.md) |
| `frontend/app/components/GatePanel.tsx` | [18](18-frontend.md) |
| `frontend/app/components/ImpactCard.tsx` | [18](18-frontend.md) |
| `frontend/app/components/MetricArea.tsx` | [18](18-frontend.md) |
| `frontend/app/components/MetricCharts.tsx` | [18](18-frontend.md) |
| `frontend/app/components/MfaEnroll.tsx` | [18](18-frontend.md) |
| `frontend/app/components/PageReveal.tsx` | [18](18-frontend.md) |
| `frontend/app/components/ReportDownloads.tsx` | [18](18-frontend.md) |
| `frontend/app/components/RunStepper.tsx` | [18](18-frontend.md) |
| `frontend/app/components/Sidebar.tsx` | [18](18-frontend.md) |
| `frontend/app/components/StoryPath.tsx` | [18](18-frontend.md) |
| `frontend/app/components/SyncPanel.tsx` | [18](18-frontend.md) |
| `frontend/app/components/Tabs.tsx` | [18](18-frontend.md) |
| `frontend/app/components/TestCoverageReport.tsx` | [18](18-frontend.md) |
| `frontend/app/components/Tour.tsx` | [18](18-frontend.md) |
| `frontend/app/components/TypeFilterBar.tsx` | [18](18-frontend.md) |
| `frontend/app/components/WorkspaceSwitcher.tsx` | [18](18-frontend.md) |
| `frontend/app/components/admin/AgentControls.tsx` | [18](18-frontend.md) |
| `frontend/app/components/admin/LangfuseTraces.tsx` | [18](18-frontend.md) |
| `frontend/app/components/admin/ObservabilityPanel.tsx` | [18](18-frontend.md) |
| `frontend/app/components/admin/ReleaseSignoff.tsx` | [18](18-frontend.md) |
| `frontend/app/components/admin/SignIns.tsx` | [18](18-frontend.md) |
| `frontend/app/components/admin/sections.tsx` | [18](18-frontend.md) |
| `frontend/app/components/governance/AuditTrail.tsx` | [18](18-frontend.md) |
| `frontend/app/components/governance/Changes.tsx` | [18](18-frontend.md) |
| `frontend/app/components/governance/Controls.tsx` | [18](18-frontend.md) |
| `frontend/app/components/governance/Overview.tsx` | [18](18-frontend.md) |
| `frontend/app/components/qf.tsx` | [18](18-frontend.md) |
| `frontend/app/connections/ConnectStep.tsx` | [18](18-frontend.md) |
| `frontend/app/connections/DescribeStep.tsx` | [18](18-frontend.md) |
| `frontend/app/connections/FirstProjectSetup.tsx` | [18](18-frontend.md) |
| `frontend/app/connections/MembersStep.tsx` | [18](18-frontend.md) |
| `frontend/app/connections/WorkspaceSettings.tsx` | [18](18-frontend.md) |
| `frontend/app/connections/WorkspaceStep.tsx` | [18](18-frontend.md) |
| `frontend/app/connections/page.tsx` | [18](18-frontend.md) |
| `frontend/app/cycles/page.tsx` | [18](18-frontend.md) |
| `frontend/app/evals/OfflineDeepEval.tsx` | [18](18-frontend.md) |
| `frontend/app/evals/OnlineDeepEval.tsx` | [18](18-frontend.md) |
| `frontend/app/evals/OnlineEvals.tsx` | [18](18-frontend.md) |
| `frontend/app/evals/deepevalLabels.ts` | [18](18-frontend.md) |
| `frontend/app/evals/page.tsx` | [18](18-frontend.md) |
| `frontend/app/globals.css` | [18](18-frontend.md) |
| `frontend/app/governance/page.tsx` | [18](18-frontend.md) |
| `frontend/app/layout.tsx` | [18](18-frontend.md) |
| `frontend/app/lib/api.ts` | [18](18-frontend.md) |
| `frontend/app/lib/approvals.ts` | [18](18-frontend.md) |
| `frontend/app/lib/auth.tsx` | [18](18-frontend.md) |
| `frontend/app/lib/nav.ts` | [18](18-frontend.md) |
| `frontend/app/lib/runs.ts` | [18](18-frontend.md) |
| `frontend/app/lib/testTypes.ts` | [18](18-frontend.md) |
| `frontend/app/lib/theme.tsx` | [18](18-frontend.md) |
| `frontend/app/lib/toast.tsx` | [18](18-frontend.md) |
| `frontend/app/lib/useLoad.ts` | [18](18-frontend.md) |
| `frontend/app/lib/usePoll.ts` | [18](18-frontend.md) |
| `frontend/app/login/page.tsx` | [18](18-frontend.md) |
| `frontend/app/metrics/page.tsx` | [18](18-frontend.md) |
| `frontend/app/onboarding/page.tsx` | [18](18-frontend.md) |
| `frontend/app/oversight/page.tsx` | [18](18-frontend.md) |
| `frontend/app/page.tsx` | [18](18-frontend.md) |
| `frontend/app/release-gate/page.tsx` | [18](18-frontend.md) |
| `frontend/app/reports/page.tsx` | [18](18-frontend.md) |
| `frontend/app/review/page.tsx` | [18](18-frontend.md) |
| `frontend/app/runs/[id]/page.tsx` | [18](18-frontend.md) |
| `frontend/app/safety/page.tsx` | [18](18-frontend.md) |
| `frontend/app/security/page.tsx` | [18](18-frontend.md) |
| `frontend/app/setup/page.tsx` | [18](18-frontend.md) |
| `frontend/app/stories/[key]/Assumptions.tsx` | [18](18-frontend.md) |
| `frontend/app/stories/[key]/page.tsx` | [18](18-frontend.md) |
| `frontend/app/stories/page.tsx` | [18](18-frontend.md) |
| `frontend/app/tests/page.tsx` | [18](18-frontend.md) |
| `frontend/app/triage/page.tsx` | [18](18-frontend.md) |
| `frontend/app/users/page.tsx` | [18](18-frontend.md) |
| `frontend/components.json` | [18](18-frontend.md) |
| `frontend/components/ui/alert.tsx` | [18](18-frontend.md) |
| `frontend/components/ui/badge.tsx` | [18](18-frontend.md) |
| `frontend/components/ui/button.tsx` | [18](18-frontend.md) |
| `frontend/components/ui/card.tsx` | [18](18-frontend.md) |
| `frontend/components/ui/checkbox.tsx` | [18](18-frontend.md) |
| `frontend/components/ui/command.tsx` | [18](18-frontend.md) |
| `frontend/components/ui/dialog.tsx` | [18](18-frontend.md) |
| `frontend/components/ui/dropdown-menu.tsx` | [18](18-frontend.md) |
| `frontend/components/ui/empty.tsx` | [18](18-frontend.md) |
| `frontend/components/ui/input-group.tsx` | [18](18-frontend.md) |
| `frontend/components/ui/input.tsx` | [18](18-frontend.md) |
| `frontend/components/ui/label.tsx` | [18](18-frontend.md) |
| `frontend/components/ui/native-select.tsx` | [18](18-frontend.md) |
| `frontend/components/ui/progress.tsx` | [18](18-frontend.md) |
| `frontend/components/ui/separator.tsx` | [18](18-frontend.md) |
| `frontend/components/ui/skeleton.tsx` | [18](18-frontend.md) |
| `frontend/components/ui/sonner.tsx` | [18](18-frontend.md) |
| `frontend/components/ui/table.tsx` | [18](18-frontend.md) |
| `frontend/components/ui/tabs.tsx` | [18](18-frontend.md) |
| `frontend/components/ui/textarea.tsx` | [18](18-frontend.md) |
| `frontend/components/ui/tooltip.tsx` | [18](18-frontend.md) |
| `frontend/lib/utils.ts` | [18](18-frontend.md) |
| `frontend/next.config.mjs` | [18](18-frontend.md) |
| `frontend/package.json` | [18](18-frontend.md) |
| `frontend/postcss.config.mjs` | [18](18-frontend.md) |
| `frontend/tsconfig.json` | [18](18-frontend.md) |

### `mcp-servers`

| File | Section |
|---|---|
| `mcp-servers/README.md` | [08](08-mcp-gateway-and-servers.md) |
| `mcp-servers/_common.py` | [08](08-mcp-gateway-and-servers.md) |
| `mcp-servers/_http.py` | [08](08-mcp-gateway-and-servers.md) |
| `mcp-servers/atlassian_cloud.py` | [08](08-mcp-gateway-and-servers.md) |
| `mcp-servers/code_local.py` | [08](08-mcp-gateway-and-servers.md) |
| `mcp-servers/github_actions_ci.py` | [08](08-mcp-gateway-and-servers.md) |

### `sample-app`

| File | Section |
|---|---|
| `sample-app/.coveragerc` | [19](19-deployment-scripts-ci.md) |
| `sample-app/.github/workflows/ui-tests.yml` | [19](19-deployment-scripts-ci.md) |
| `sample-app/.gitignore` | [19](19-deployment-scripts-ci.md) |
| `sample-app/README.md` | [19](19-deployment-scripts-ci.md) |
| `sample-app/_history/v1/app/refunds.py` | [19](19-deployment-scripts-ci.md) |
| `sample-app/_history/v1/app/templates.py` | [19](19-deployment-scripts-ci.md) |
| `sample-app/app/__init__.py` | [19](19-deployment-scripts-ci.md) |
| `sample-app/app/main.py` | [19](19-deployment-scripts-ci.md) |
| `sample-app/app/refunds.py` | [19](19-deployment-scripts-ci.md) |
| `sample-app/app/templates.py` | [19](19-deployment-scripts-ci.md) |
| `sample-app/pytest.ini` | [19](19-deployment-scripts-ci.md) |
| `sample-app/qaforge_map.yaml` | [19](19-deployment-scripts-ci.md) |
| `sample-app/requirements.txt` | [19](19-deployment-scripts-ci.md) |
| `sample-app/tests/__init__.py` | [19](19-deployment-scripts-ci.md) |
| `sample-app/tests/conftest.py` | [19](19-deployment-scripts-ci.md) |
| `sample-app/tests/generated/__init__.py` | [19](19-deployment-scripts-ci.md) |
| `sample-app/tests/pages/__init__.py` | [19](19-deployment-scripts-ci.md) |
| `sample-app/tests/pages/refund_page.py` | [19](19-deployment-scripts-ci.md) |
| `sample-app/tests/test_refunds.py` | [19](19-deployment-scripts-ci.md) |

### `scripts`

| File | Section |
|---|---|
| `scripts/ci/import_scorecard.py` | [19](19-deployment-scripts-ci.md) |
| `scripts/ci/kv_env.sh` | [19](19-deployment-scripts-ci.md) |
| `scripts/ci/remote_deploy.sh` | [19](19-deployment-scripts-ci.md) |
| `scripts/ci/scorecard.py` | [19](19-deployment-scripts-ci.md) |
| `scripts/ci/smoke_test.py` | [19](19-deployment-scripts-ci.md) |
| `scripts/connect_check.py` | [19](19-deployment-scripts-ci.md) |
| `scripts/dev.py` | [19](19-deployment-scripts-ci.md) |
| `scripts/model_smoke.py` | [19](19-deployment-scripts-ci.md) |
| `scripts/qaforge_gate.py` | [14](14-test-evidence-onboarding.md) |
| `scripts/seed_real.py` | [19](19-deployment-scripts-ci.md) |

### `seed`

| File | Section |
|---|---|
| `seed/atlassian.json` | [19](19-deployment-scripts-ci.md) |
| `seed/build_seed.py` | [19](19-deployment-scripts-ci.md) |
| `seed/ci.json` | [19](19-deployment-scripts-ci.md) |
| `seed/coverage_demo.xml` | [19](19-deployment-scripts-ci.md) |
| `seed/design.json` | [19](19-deployment-scripts-ci.md) |
| `seed/test_library.json` | [19](19-deployment-scripts-ci.md) |
| `seed/testdb.json` | [19](19-deployment-scripts-ci.md) |
