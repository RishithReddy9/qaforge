# MCP servers

Each file is a standalone MCP server (stdio) built with the MCP Python SDK. QAForge starts them on demand
through the MCP gateway (`backend/app/mcp_client/servers.yaml`). State persists in `data/mock_state/`.

| Server | Stands in for | Tools |
|---|---|---|
| atlassian_mock.py / **atlassian_cloud.py** | Jira + Confluence (real: Atlassian Cloud REST, ATLASSIAN_MODE=cloud) | jira_get_issue, jira_search, jira_list_all, jira_add_comment, jira_create_issue, jira_transition, confluence_get_page, confluence_search |
| testrail_mock.py / **testrail_real.py** | TestRail (real: API v2, TESTRAIL_MODE=real) | testrail_search_cases, testrail_get_case, testrail_add_cases, testrail_get_runs |
| ci_mock.py / **jenkins_ci.py** | Jenkins (real: JSON API + JUnit + artifacts, CI_MODE=jenkins) | ci_list_runs, ci_get_run, ci_get_test_evidence, ci_get_test_history, ci_rerun_job, ci_quarantine_test |
| testdb_mock.py | Read-only test DB replica | testdb_describe, testdb_query (SELECT only) |
| design_mock.py | Figma + OpenAPI | figma_get_frames, openapi_get_spec |
| notify_mock.py | Slack / Teams | slack_post_message, slack_list_messages |
| code_local.py | GitHub/GitLab (local git) | code_list_files, code_read_file, code_search, code_get_diff, code_recent_commits, code_create_branch_with_patch, code_publish_branch_pr (push + pull request; own approval) |

Try one directly with any MCP client, e.g. Claude Code: `claude mcp add testrail -- python mcp-servers/testrail_mock.py`.

Real browser: Microsoft's official Playwright MCP (`npx @playwright/mcp`), enabled with `PLAYWRIGHT_MCP_ENABLED=true`.
Setup for the real systems: `docs/REAL_TOOLS_SETUP.md`.
