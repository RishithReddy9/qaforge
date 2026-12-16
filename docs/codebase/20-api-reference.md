# 20. API reference

Every HTTP endpoint of the FastAPI backend, generated from the route decorators in `backend/app/api/*.py`. All paths are under
`/api`; everything except `/api/auth/status`, `/login`, `/setup` and the two Entra redirects needs a signed-in, fully
MFA-verified session (see [03-auth.md](03-auth.md#33-the-middleware-authmiddlewarepy)); non-GET calls need the
`X-QAForge-CSRF: 1` header; project data is scoped to the workspace in `X-QAForge-Workspace`, checked against membership by
`WorkspaceMiddleware` and per object with `context.check()` (see [04](04-workspaces-connections-sync.md#42-how-the-active-workspace-is-decided--never-trusted-from-the-browser)).

**Role** shows the `require_role(request, …)` permission from `policy.yaml: roles` checked in the handler (`admin_actions` = admin;
`governance_approvers`, `onboarding_approvers`, `release_approvers` = lead or admin). Gate decisions are authorised per gate
with four-eyes in `authorize_gate_or_403`. An empty role means any signed-in member of the workspace; some handlers also hide
parts of a response by role (for example cost on the Metrics page). `GET /health` (outside `/api`) is unauthenticated.

## `backend/app/api/auth_routes.py`

| Method | Path | Handler (line) | Role | Notes |
|---|---|---|---|---|
| GET | `/api/auth/status` | `status` (auth_routes.py:91) |  |  |
| GET | `/api/auth/entra/start` | `entra_start` (auth_routes.py:103) |  | Sends the browser to Microsoft. A short-lived encrypted cookie holds state, nonce and the PKCE verifier. |
| GET | `/api/auth/entra/callback` | `entra_callback` (auth_routes.py:116) |  | Microsoft sends the browser back here. Only a short error code ever goes into the URL, never personal data. |
| POST | `/api/auth/setup` | `setup` (auth_routes.py:143) |  |  |
| POST | `/api/auth/login` | `login` (auth_routes.py:152) |  |  |
| POST | `/api/auth/logout` | `logout` (auth_routes.py:159) |  |  |
| GET | `/api/auth/me` | `me` (auth_routes.py:167) |  |  |
| POST | `/api/auth/mfa/verify` | `mfa_verify` (auth_routes.py:189) |  |  |
| GET | `/api/auth/mfa/setup` | `mfa_setup` (auth_routes.py:197) |  |  |
| POST | `/api/auth/mfa/enable` | `mfa_enable` (auth_routes.py:205) |  |  |
| POST | `/api/auth/mfa/disable` | `mfa_disable` (auth_routes.py:214) |  |  |
| POST | `/api/auth/mfa/recovery-codes` | `mfa_recovery` (auth_routes.py:220) |  |  |
| POST | `/api/auth/password` | `change_password` (auth_routes.py:227) |  |  |
| GET | `/api/auth/sessions` | `sessions` (auth_routes.py:233) |  |  |
| DELETE | `/api/auth/sessions/{session_id}` | `end_session` (auth_routes.py:239) |  |  |
| GET | `/api/auth/admin/sessions` | `all_sessions` (auth_routes.py:246) | admin_actions |  |
| DELETE | `/api/auth/admin/sessions/{session_id}` | `revoke_any_session` (auth_routes.py:255) | admin_actions |  |
| GET | `/api/auth/admin/events` | `sign_in_events` (auth_routes.py:264) | admin_actions |  |
| GET | `/api/auth/users` | `users` (auth_routes.py:271) | admin_actions |  |
| POST | `/api/auth/users` | `create_user` (auth_routes.py:280) | admin_actions |  |
| PATCH | `/api/auth/users/{username}` | `update_user` (auth_routes.py:289) | admin_actions |  |
| POST | `/api/auth/users/{username}/reset-password` | `reset_password` (auth_routes.py:296) | admin_actions |  |
| POST | `/api/auth/users/{username}/reset-mfa` | `reset_mfa` (auth_routes.py:302) | admin_actions |  |
| POST | `/api/auth/users/{username}/unlock` | `unlock` (auth_routes.py:308) | admin_actions |  |
| POST | `/api/auth/users/{username}/revoke-sessions` | `revoke_all` (auth_routes.py:314) | admin_actions |  |

## `backend/app/api/case_routes.py`

| Method | Path | Handler (line) | Role | Notes |
|---|---|---|---|---|
| GET | `/api/tests` | `list_cases` (case_routes.py:28) |  |  |
| POST | `/api/tests/results` | `record` (case_routes.py:35) |  | Any member of the workspace may record a result; the name comes from their session and it is audited. |

## `backend/app/api/connections_routes.py`

| Method | Path | Handler (line) | Role | Notes |
|---|---|---|---|---|
| GET | `/api/connections` | `get_connections` (connections_routes.py:25) | admin_actions |  |
| PUT | `/api/connections` | `save_connections` (connections_routes.py:30) | admin_actions |  |
| POST | `/api/connections/test/{system}` | `test_connection` (connections_routes.py:39) | admin_actions |  |
| POST | `/api/connections/discover/{what}` | `discover_what` (connections_routes.py:45) | admin_actions |  |

## `backend/app/api/gate_routes.py`

| Method | Path | Handler (line) | Role | Notes |
|---|---|---|---|---|
| GET | `/api/gate/policy` | `policy` (gate_routes.py:31) | release_approvers |  |
| POST | `/api/gate/evaluate-local` | `evaluate_local` (gate_routes.py:36) | release_approvers | Evaluate the workspace's repository on the QAForge server (an admin may name another folder). |
| GET | `/api/gate/runs` | `runs` (gate_routes.py:51) |  |  |
| GET | `/api/gate/runs/{run_id}` | `run` (gate_routes.py:56) |  |  |

## `backend/app/api/governance_routes.py`

| Method | Path | Handler (line) | Role | Notes |
|---|---|---|---|---|
| GET | `/api/governance/dashboard` | `governance_dashboard` (governance_routes.py:23) |  |  |
| GET | `/api/governance/audit/events` | `audit_events` (governance_routes.py:28) | admin_actions |  |
| GET | `/api/governance/audit/export.csv` | `audit_export` (governance_routes.py:33) | admin_actions |  |
| GET | `/api/governance/registry` | `get_registry` (governance_routes.py:41) |  |  |
| POST | `/api/governance/registry/sync` | `sync` (governance_routes.py:46) |  |  |
| GET | `/api/governance/changes` | `changes` (governance_routes.py:51) |  |  |
| GET | `/api/governance/changes/{change_id}` | `change` (governance_routes.py:56) |  |  |
| POST | `/api/governance/changes/{change_id}/decision` | `decide_change` (governance_routes.py:70) | governance_approvers |  |
| GET | `/api/governance/signoffs` | `signoffs` (governance_routes.py:86) |  |  |
| POST | `/api/governance/signoffs` | `sign_off` (governance_routes.py:98) | release_approvers |  |
| GET | `/api/governance/audit/verify` | `audit_verify` (governance_routes.py:110) | admin_actions |  |
| POST | `/api/governance/audit/seal` | `audit_do_seal` (governance_routes.py:115) | admin_actions |  |
| POST | `/api/governance/retention/run` | `retention_run` (governance_routes.py:126) | admin_actions |  |
| GET | `/api/safety/agents` | `safety_agents` (governance_routes.py:133) |  | Kill switch state and 24-hour token use for every agent. |
| POST | `/api/safety/agents/all` | `safety_all_agents` (governance_routes.py:151) | admin_actions | The big switch: stop (or resume) every agent at once. |
| POST | `/api/safety/redteam` | `run_redteam` (governance_routes.py:167) | admin_actions | Runs the red-team suite now (guard layer always; model layer only with live models) and stores the result. |
| GET | `/api/safety/latest` | `safety_latest` (governance_routes.py:183) |  |  |

## `backend/app/api/onboarding_routes.py`

| Method | Path | Handler (line) | Role | Notes |
|---|---|---|---|---|
| GET | `/api/onboarding/apps` | `apps` (onboarding_routes.py:36) |  |  |
| POST | `/api/onboarding/apps/draft` | `draft` (onboarding_routes.py:52) | onboarding_approvers |  |
| GET | `/api/onboarding/profiles/{pid}` | `get_profile` (onboarding_routes.py:76) | onboarding_approvers |  |
| PUT | `/api/onboarding/profiles/{pid}` | `update` (onboarding_routes.py:81) | onboarding_approvers |  |
| POST | `/api/onboarding/profiles/{pid}/confirm` | `confirm` (onboarding_routes.py:93) | onboarding_approvers |  |
| POST | `/api/onboarding/profiles/{pid}/verify` | `verify` (onboarding_routes.py:105) | onboarding_approvers |  |
| POST | `/api/onboarding/apps/{key}/revise` | `revise` (onboarding_routes.py:115) | onboarding_approvers |  |
| GET | `/api/onboarding/apps/{key}/drift` | `drift` (onboarding_routes.py:125) |  |  |

## `backend/app/api/report_routes.py`

| Method | Path | Handler (line) | Role | Notes |
|---|---|---|---|---|
| GET | `/api/reports/online-evals.pdf` | `online_evals_pdf` (report_routes.py:31) | admin_actions |  |
| GET | `/api/reports/test-coverage` | `coverage_json` (report_routes.py:49) |  |  |
| GET | `/api/reports/test-coverage.html` | `coverage_html` (report_routes.py:54) |  |  |
| GET | `/api/reports/test-coverage.pdf` | `coverage_pdf` (report_routes.py:59) |  |  |
| GET | `/api/reports/metrics` | `metrics_page` (report_routes.py:65) |  | Everything the Metrics page shows. Cost, security and the Azure setup view are only included for an admin. |
| GET | `/api/reports/detail/{name}.html` | `detail_html` (report_routes.py:84) |  |  |
| GET | `/api/reports/detail/{name}.pdf` | `detail_pdf` (report_routes.py:89) |  |  |
| GET | `/api/reports/detail/{name}` | `detail_json` (report_routes.py:95) |  |  |
| GET | `/api/reports/readiness.pdf` | `readiness_pdf` (report_routes.py:102) |  |  |
| GET | `/api/reports/system-card.pdf` | `card_pdf` (report_routes.py:107) | admin_actions |  |
| GET | `/api/reports/audit.pdf` | `audit_pdf` (report_routes.py:112) | admin_actions |  |
| GET | `/api/reports/readiness` | `readiness_json` (report_routes.py:118) |  |  |
| GET | `/api/reports/readiness.html` | `readiness_html` (report_routes.py:123) |  |  |
| GET | `/api/reports/system-card` | `card_json` (report_routes.py:128) |  |  |
| GET | `/api/reports/system-card.html` | `card_html` (report_routes.py:133) |  |  |
| GET | `/api/reports/evidence.html` | `evidence_html` (report_routes.py:161) | release_approvers |  |
| GET | `/api/reports/evidence.pdf` | `evidence_pdf` (report_routes.py:169) | release_approvers |  |
| GET | `/api/reports/run/{run_id}.html` | `run_html` (report_routes.py:181) |  |  |
| GET | `/api/reports/run/{run_id}.pdf` | `run_pdf` (report_routes.py:190) |  |  |
| GET | `/api/reports/run/{run_id}` | `run_json` (report_routes.py:196) |  |  |

## `backend/app/api/routes.py`

| Method | Path | Handler (line) | Role | Notes |
|---|---|---|---|---|
| GET | `/api/config` | `config` (routes.py:67) |  |  |
| GET | `/api/stories` | `stories` (routes.py:78) |  |  |
| GET | `/api/stories/{key}` | `story` (routes.py:96) |  |  |
| POST | `/api/assumptions/{asm_id}/review` | `review_assumption` (routes.py:115) |  |  |
| POST | `/api/stories/{key}/assumptions/confirm-all` | `confirm_all_assumptions` (routes.py:129) |  | Confirm every still-open assumption of a story in one click. |
| GET | `/api/admin/project-context` | `project_context` (routes.py:144) |  |  |
| POST | `/api/stories/{key}/generate` | `generate` (routes.py:155) |  |  |
| POST | `/api/stories/{key}/automate` | `automate_story` (routes.py:170) |  | Write automation for the story's published cases that are still manual. The scripts are reviewed before anything |
| GET | `/api/coverage/{key}` | `coverage` (routes.py:187) |  |  |
| GET | `/api/runs` | `runs` (routes.py:215) |  |  |
| POST | `/api/runs/terminate-all` | `terminate_all_runs` (routes.py:238) |  |  |
| GET | `/api/runs/{run_id}` | `run` (routes.py:262) |  |  |
| POST | `/api/runs/{run_id}/terminate` | `terminate_run` (routes.py:293) |  |  |
| GET | `/api/runs/{run_id}/trace` | `trace` (routes.py:311) | admin_actions |  |
| GET | `/api/approvals` | `approvals` (routes.py:329) |  |  |
| GET | `/api/approvals/{approval_id}` | `approval` (routes.py:348) |  |  |
| POST | `/api/approvals/{approval_id}/request-approval` | `request_approval` (routes.py:365) |  | A person who may not decide this gate (for example a tester on a code gate) asks someone who may. |
| POST | `/api/approvals/{approval_id}/decide` | `decide` (routes.py:411) |  |  |
| POST | `/api/ci/sync` | `ci_sync` (routes.py:434) |  |  |
| GET | `/api/ci/runs` | `ci_runs` (routes.py:439) |  |  |
| GET | `/api/ci/workflows` | `ci_workflows` (routes.py:463) |  |  |
| POST | `/api/ci/triage` | `triage_endpoint` (routes.py:474) |  |  |
| POST | `/api/ask` | `ask` (routes.py:496) |  |  |
| PUT | `/api/ask/{evaluation_id}/feedback` | `ask_feedback` (routes.py:521) |  |  |
| GET | `/api/defects` | `defects` (routes.py:529) |  |  |
| POST | `/api/defects/{key}/fixed` | `defect_fixed` (routes.py:536) | release_approvers |  |
| GET | `/api/admin/agents` | `admin_agents` (routes.py:548) |  |  |
| PATCH | `/api/admin/agents/{name}` | `patch_agent` (routes.py:570) | admin_actions |  |
| GET | `/api/admin/llm` | `admin_llm` (routes.py:586) | admin_actions |  |
| GET | `/api/admin/observability` | `observability_panel` (routes.py:603) | admin_actions | Operations → Observability: model and tool health from QAForge's own records, and the Azure export. |
| POST | `/api/admin/observability/test` | `observability_test` (routes.py:614) | admin_actions |  |
| GET | `/api/admin/observability/langfuse` | `langfuse_traces` (routes.py:624) | admin_actions |  |
| GET | `/api/admin/guardrails` | `admin_guardrails` (routes.py:633) |  |  |
| GET | `/api/admin/memory` | `admin_memory` (routes.py:643) |  |  |
| PATCH | `/api/admin/memory/{mem_id}` | `patch_memory` (routes.py:655) | admin_actions |  |
| GET | `/api/admin/evals` | `admin_evals` (routes.py:671) | admin_actions |  |
| GET | `/api/admin/evals/offline/deepeval` | `offline_deepeval` (routes.py:678) | admin_actions |  |
| GET | `/api/admin/evals/deepeval/runs` | `deepeval_runs` (routes.py:692) | admin_actions | Offline DeepEval runs: eval-suite runs (they gate releases) and on-demand runs (diagnostics), newest first. |
| GET | `/api/admin/evals/deepeval/runs/{run_id}` | `deepeval_run` (routes.py:703) | admin_actions |  |
| POST | `/api/admin/evals/deepeval/runs` | `start_deepeval_run` (routes.py:713) | admin_actions | Start an on-demand DeepEval run on the golden data. Uses real models (it costs tokens) and runs in the background. |
| GET | `/api/admin/evals/trend` | `admin_evals_trend` (routes.py:728) | admin_actions | Per-metric history from eval_results, oldest first, for the trend column on the Evals page. |
| GET | `/api/admin/evals/online` | `admin_evals_online` (routes.py:754) | admin_actions |  |
| GET | `/api/admin/knowledge` | `admin_knowledge` (routes.py:760) |  |  |
| GET | `/api/admin/mcp` | `admin_mcp` (routes.py:766) |  |  |

## `backend/app/api/work_routes.py`

| Method | Path | Handler (line) | Role | Notes |
|---|---|---|---|---|
| GET | `/api/work/mine` | `mine` (work_routes.py:41) |  |  |
| POST | `/api/work/notices/{notice_id}/read` | `read_notice` (work_routes.py:47) |  |  |
| GET | `/api/work/assignments` | `assignments` (work_routes.py:54) |  |  |
| PUT | `/api/work/assignments/{story_key}` | `assign` (work_routes.py:66) |  |  |
| GET | `/api/work/stories/{key}/status` | `status` (work_routes.py:75) |  |  |
| GET | `/api/work/stories/{key}/po-replies` | `po_replies` (work_routes.py:98) |  |  |
| POST | `/api/work/stories/{key}/po-replies/{reply_id}/confirm` | `confirm_reply` (work_routes.py:107) |  |  |
| GET | `/api/work/stories/{key}/automation-suggestion` | `automation_suggestion` (work_routes.py:123) |  |  |
| GET | `/api/work/stories/{key}/automation-targets` | `automation_targets` (work_routes.py:129) |  |  |
| GET | `/api/work/stories/{key}/code` | `code` (work_routes.py:136) |  |  |
| POST | `/api/work/stories/{key}/code` | `choose_code` (work_routes.py:151) |  |  |
| GET | `/api/workspace-settings` | `get_settings` (work_routes.py:169) |  |  |
| PUT | `/api/workspace-settings` | `put_settings` (work_routes.py:180) |  |  |
| GET | `/api/health/details` | `health_details` (work_routes.py:189) | admin_actions |  |
| GET | `/api/cycles` | `list_cycles` (work_routes.py:236) |  |  |
| POST | `/api/cycles` | `create_cycle` (work_routes.py:241) |  |  |
| GET | `/api/cycles/{cycle_id}` | `get_cycle` (work_routes.py:248) |  |  |
| POST | `/api/cycles/{cycle_id}/results` | `cycle_result` (work_routes.py:253) |  |  |
| POST | `/api/cycles/{cycle_id}/bug-draft` | `bug_draft` (work_routes.py:258) |  | Draft a bug for a failed manual result. Filing it still needs approval. |
| POST | `/api/cycles/{cycle_id}/signoff` | `sign_cycle` (work_routes.py:268) |  |  |

## `backend/app/api/workspace_routes.py`

| Method | Path | Handler (line) | Role | Notes |
|---|---|---|---|---|
| GET | `/api/workspaces` | `workspaces` (workspace_routes.py:54) |  | The workspaces this person may see (admins: all). The browser picks one of these. |
| GET | `/api/workspaces/choices` | `choices` (workspace_routes.py:64) | admin_actions |  |
| GET | `/api/workspaces/{key}` | `workspace` (workspace_routes.py:70) | admin_actions |  |
| POST | `/api/workspaces` | `create` (workspace_routes.py:76) | admin_actions |  |
| PATCH | `/api/workspaces/{key}` | `update` (workspace_routes.py:85) | admin_actions |  |
| PUT | `/api/workspaces/{key}/members` | `members` (workspace_routes.py:94) | admin_actions |  |
| GET | `/api/setup/health` | `health` (workspace_routes.py:100) | admin_actions |  |
| GET | `/api/sync` | `sync_status` (workspace_routes.py:106) | onboarding_approvers |  |
| POST | `/api/sync` | `sync_now` (workspace_routes.py:112) | onboarding_approvers |  |

