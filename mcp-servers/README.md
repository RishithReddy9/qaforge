# MCP servers

Each file is a standalone MCP server (stdio) built with the MCP Python SDK. QAForge starts them on demand
through its internal MCP gateway (`backend/app/mcp_client/servers.yaml`).

| Server | Connects to | Tools |
|---|---|---|
| atlassian_cloud.py | Jira and Confluence Cloud | issue read/search/create/transition/comment, Confluence pages |
| github_actions_ci.py | GitHub Actions | runs, results, evidence, rerun, quarantine |
| code_local.py | The workspace's repository clone | list, read, search, diff, branch with patch, pull request |

Real browser: Microsoft's official Playwright MCP (`npx @playwright/mcp`), enabled with `PLAYWRIGHT_MCP_ENABLED=true`.

The Jira and CI simulators used by the test suite live in `backend/tests/doubles/`.
Setup for the real systems: `docs/ADMIN_SETUP.md`.
