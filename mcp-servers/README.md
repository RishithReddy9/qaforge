# MCP servers

Each file is a standalone MCP server (stdio) built with the MCP Python SDK. QAForge starts them on demand
through the MCP gateway (`backend/app/mcp_client/servers.yaml`). Files they keep are in `data/tool_state/`.

| Server | Stands in for | Tools |
|---|---|---|
| **atlassian_cloud.py** | Jira + Confluence (Atlassian Cloud REST) | jira_get_issue, jira_search, jira_list_all, jira_add_comment, jira_create_issue, jira_transition, confluence_get_page, confluence_search |
| **github_actions_ci.py** | GitHub Actions | ci_list_runs, ci_get_run, ci_get_test_evidence, ci_get_test_history, ci_rerun_job, ci_quarantine_test |
| code_local.py | GitHub/GitLab (local git) | code_list_files, code_read_file, code_search, code_get_diff, code_recent_commits, code_create_branch_with_patch, code_publish_branch_pr (push + pull request; own approval) |

Try one directly with any MCP client, e.g. Claude Code: `claude mcp add atlassian -- python mcp-servers/atlassian_cloud.py`.

Real browser: Microsoft's official Playwright MCP (`npx @playwright/mcp`), enabled with `PLAYWRIGHT_MCP_ENABLED=true`.
Setup for the real systems: `docs/REAL_TOOLS_SETUP.md`.
