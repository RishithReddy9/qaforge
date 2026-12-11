# Connect QAForge to Jira, Confluence and GitHub

QAForge works only against real systems. Until they are connected it starts, shows what is missing and sends the admin
to Setup. Free accounts are enough:

| What | Tool | How QAForge connects |
|---|---|---|
| Stories, bugs | Jira Cloud (Free plan, up to 10 users) | `mcp-servers/atlassian_cloud.py` (Jira REST) |
| QA documents | Confluence Cloud (Free plan) | same server (Confluence REST v2) |
| Code and CI | GitHub and GitHub Actions | `mcp-servers/github_actions_ci.py`, and a clone QAForge makes itself |
| Real browser (optional) | Microsoft Playwright MCP | official `@playwright/mcp` server via `npx` |

You also need a model key (see `.env.example`).

## 1. Atlassian

1. Sign up at **atlassian.com/software/jira/free** and add **Confluence (Free)**.
2. Have a Jira project (Scrum gives you the Story and Bug issue types) and a Confluence space for your QA documents.
3. Create an API token at **id.atlassian.com/manage-profile/security/api-tokens** (the plain token, not "with scopes").

## 2. GitHub

1. Have a repository whose tests run in a GitHub Actions workflow with a `workflow_dispatch` trigger. To let QAForge
   re-run only some tests, give the trigger a `tests` input and pass it to your test runner (see the example below).
   Without it, a re-run runs everything, and QAForge says so.
2. The workflow must upload an artifact named **`reports`** containing **`junit.xml`**. Optional, in the same artifact:
   `dom/<test name>.html` snapshots (used to repair broken locators) and `coverage.xml` or `lcov.info` (shown as
   coverage). `sample-app/.github/workflows/ui-tests.yml` is a working example.
3. Create a **fine-grained token** for that repository only: **Actions**, **Contents** and **Pull requests** read and write.

## 3. Setup page

Sign in as an admin and open **Setup**.

1. **Connect:** paste the Atlassian site URL, email and API token, and the GitHub token. Test each connection.
   (You can put the same values in `.env` instead: `ATLASSIAN_SITE_URL`, `ATLASSIAN_EMAIL`, `ATLASSIAN_API_TOKEN`,
   `GITHUB_ACTIONS_TOKEN`.)
2. **Workspace:** choose the Jira project, then its Confluence space, repository, workflow and branch. The repository
   and the **application URL** (where the app under test runs) are required. List any **critical modules**: the release
   check weighs changes to them more heavily.
3. **Members:** add the testers and leads. Code approvals need a lead or admin who did not start the run.
4. **Describe the app:** optional, but the AI writes better tests with it.

QAForge syncs the workspace straight away and then every `SYNC_INTERVAL_MINUTES`. It checks GitHub for finished runs
every `CI_POLL_SECONDS` and starts triage for new failures; only runs from the last `CI_AUTO_TRIAGE_HOURS` are triaged
automatically.

## 4. Real browser (optional)

```ini
PLAYWRIGHT_MCP_ENABLED=true
```
It opens the workspace's application URL with your installed Google Chrome. For Edge:
`PLAYWRIGHT_MCP_ARGS=-y @playwright/mcp@latest --headless --isolated --browser msedge`.

## 5. Check the connections

```bash
python scripts/dev.py connect-check      # PASS or FAIL per system, with a hint
```

## Pull requests from QAForge

After a lead approves generated tests or a locator fix, QAForge creates a local `qaforge/...` branch in its clone of the
workspace's repository. A **second approval** is then needed to push it and open a pull request into the workspace's
branch. QAForge never pushes that branch itself, never forces, never merges and never deploys.

- `git` 2.31 or newer is needed. If the workspace uses a source folder of your own instead of QAForge's clone, it must
  be a clone of the repository with an `origin` remote.
- QAForge refuses to publish a branch that touches `.github/workflows/`, so a CI change always goes through a person.
- The approval must name `code.publish_branch_pr`; the earlier automation or locator approval cannot be reused.
- The token is passed to git through the environment for that one command and is scrubbed from every message.

## Optional: demo data in a trial account

`scripts/seed_real.py` loads a sample refund scenario (stories, bugs, three pages and the sample app) into accounts you
set aside for demos. The product never reads it. Set `JIRA_PROJECT_KEY`, `CONFLUENCE_SPACE_KEY` and `GITHUB_REPO` in
`.env`, give the token **Workflows: read and write** while it runs (remove it afterwards), then:

```bash
python scripts/dev.py seed-real
```

## Story code, API files and running scripts

- On a story page, **New code for this story** lists open pull requests and branches with the story key in their name.
  The token needs **Pull requests: read** and **Contents: read**. Pick one before creating test cases if the story's
  code is not on the main branch yet.
- OpenAPI and Swagger files in the repository are read automatically.
- To run generated tests before they are reviewed, the server needs Docker:
  `docker build -f deploy/script-runner.Dockerfile -t qaforge-runner .`, then `SCRIPT_RUNNER_IMAGE=qaforge-runner` in `.env`.
  Do not mount the Docker socket into the QAForge API container: it would give the app control of the whole machine.
  Without a runner the reviewer sees "Not run".

## Troubleshooting

| Symptom | Fix |
|---|---|
| "Jira is not connected" or "GitHub is not connected" | Add the missing value on the Setup page, step 1 |
| Jira 401 | Wrong email and token pair, or a "token with scopes": create a plain API token |
| GitHub 401, 403 or 404 | The token needs Actions, Contents and Pull requests read and write on that repository |
| Runs visible but no test details | The `reports` artifact is missing or expired, or your network blocks `*.blob.core.windows.net` |
| No automatic triage | Wait one poll or press **Check for new results** on the Failures page |
| Every system fails | Usually TLS inspection or a proxy: `pip install truststore`, or set `REAL_TOOLS_CA_BUNDLE`; set `HTTPS_PROXY` if a proxy is required. Do not turn off certificate checking |
