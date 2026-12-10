# Connect QAForge to real tools (free accounts)

QAForge ships with mocks. This guide switches it to **real** systems you can set up for free:

| Area | Tool | Cost | How QAForge connects |
|---|---|---|---|
| Stories, bugs | **Jira Cloud** (Free plan, up to 10 users) | Free | `mcp-servers/atlassian_cloud.py` — Jira REST (enhanced JQL search) |
| QA docs | **Confluence Cloud** (Free plan) | Free | same server — Confluence REST v2 |
| Test cases | **TestRail Cloud** | 30-day free trial | `mcp-servers/testrail_real.py` — TestRail API v2 |
| CI (cloud, nothing to install) | **GitHub Actions** | Free (2,000 min/month on private repos, unlimited on public) | `mcp-servers/github_actions_ci.py` — Actions REST API, JUnit + DOM-snapshot artifact |
| CI (alternative) | Jenkins on your laptop | Free | `mcp-servers/jenkins_ci.py` — only if you are allowed to install it |
| Real browser | **Microsoft Playwright MCP** | Free | official `@playwright/mcp` server via `npx` |

The real servers expose the same tools as the mocks, so every agent, workflow and screen works unchanged.
You can switch each area independently (e.g. real Jira, mock TestRail).

Total setup time: about 40 minutes. Do the steps in order; each ends with a check.

---

## 0. Prerequisites

- QAForge runs with its built-in Jira, TestRail and CI simulators (demo data) until you connect real systems; model keys are always required.
- Run every command below **from the activated virtual environment** (`.venv`), because the Jenkins job will
  use the same Python.
- Node.js 20+ and Google Chrome installed (for the real browser).

---

## 1. Jira + Confluence (Atlassian Cloud Free)

1. Go to **atlassian.com/software/jira/free** → sign up with your email → pick a site name, e.g. `qaforge-demo`.
   Your site is `https://qaforge-demo.atlassian.net`. When asked, also add **Confluence (Free)**.
2. Create the Jira project: **Projects → Create project → Scrum** → name `ShopPay Payments`, **key `PAY`**.
   (Scrum gives you the Story and Bug issue types.)
3. Create a Confluence space: **Spaces → Create space** → name `QA Knowledge`, **key `QA`**.
   (The seed script tries to create it for you; do it by hand if it can't.)
4. Create an API token: **id.atlassian.com/manage-profile/security/api-tokens → Create API token**
   (the plain token, not "with scopes"). Copy it.
5. In `.env`:
   ```ini
   ATLASSIAN_MODE=cloud
   ATLASSIAN_SITE_URL=https://qaforge-demo.atlassian.net
   ATLASSIAN_EMAIL=you@example.com
   ATLASSIAN_API_TOKEN=<token>
   JIRA_PROJECT_KEY=PAY
   CONFLUENCE_SPACE_KEY=QA
   ```

## 2. TestRail (30-day trial)

1. Go to **testrail.com → Free trial** → choose Cloud → your site is e.g. `https://qaforge-demo.testrail.io`.
2. Enable the API: **Administration → Site Settings → API → Enable API** (tick "Enable session authentication
   for API" too) → Save.
3. Create an API key: top-right **your name → My Settings → API Keys → Add Key** → copy it.
4. In `.env`:
   ```ini
   TESTRAIL_MODE=real
   TESTRAIL_URL=https://qaforge-demo.testrail.io
   TESTRAIL_USER=you@example.com
   TESTRAIL_API_KEY=<key>
   TESTRAIL_PROJECT=ShopPay
   ```
   The seed script creates the `ShopPay` project for you.

> The trial lasts 30 days. Afterwards, set `TESTRAIL_MODE=mock` (or buy a licence).

## 3. CI in the cloud: GitHub Actions (nothing to install)

The UI tests of the sample app run on GitHub's machines. GitHub cannot call a webhook on your laptop, so QAForge
**polls** the GitHub API every minute (`CI_POLL_SECONDS`), downloads each finished run's `reports` artifact
(JUnit + a DOM snapshot of every test) and starts triage for new failures automatically.

1. Create a free GitHub account if needed, then **New repository** → name `shoppay-ui-tests`, **Private**, leave it
   empty (no README). Your repository is `<your-user>/shoppay-ui-tests`.
2. Create a token: **Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token**.
   - Repository access: **Only select repositories** → `shoppay-ui-tests`
   - Permissions: **Actions: Read and write**, **Contents: Read and write**, **Workflows: Read and write** (needed to create
     the pipeline file), **Metadata: Read-only**
   - Copy the token (starts with `github_pat_`).
3. In `.env`:
   ```ini
   CI_MODE=github
   GITHUB_REPO=<your-user>/shoppay-ui-tests
   GITHUB_ACTIONS_TOKEN=<token>
   ```
   (`GITHUB_WORKFLOW=ui-tests.yml` and `GITHUB_BRANCH=main` are the defaults.)
4. Before seeding, `connect-check` reports that the workflow is not in the repo yet — that is expected. A 401/403 means
   the token permissions above are wrong.
5. Uploading the sample app and starting two runs is done by `seed-real` (section 5). **You do not need git, a remote
   or a push**: QAForge uploads the files through the GitHub API.

**What QAForge does in the cloud**
- *Flaky test:* QAForge commits `quarantine.json` to the repo; the test is skipped on the next run.
- *Self-healing locator fix:* QAForge still creates the fix branch in your **local** sample-app copy. After you review
  and merge it, run `python scripts/dev.py push-sample`: it uploads the changed files, GitHub runs the tests again, and
  the next poll shows the test passing.
- *Rerun:* QAForge can start a new run of the workflow (`workflow_dispatch`).

**If something is blocked by your company network:** the API calls go to `api.github.com`; downloading a run's
artifact additionally goes to GitHub's blob storage (`*.blob.core.windows.net`). If only the second is blocked you will
see runs but no test details: ask IT to allow it, or use the Jenkins alternative below.

### 3b. Alternative: Jenkins on your laptop (only if installing is allowed)

1. Install **Java 21** (e.g. Eclipse Temurin from adoptium.net). Check: `java -version`.
2. Download the **Jenkins LTS `jenkins.war`** from jenkins.io/download (Generic Java package).
3. Start it in its own terminal (keep it running):
   ```bash
   java -jar jenkins.war --httpPort=8080
   ```
4. Open http://localhost:8080 → paste the initial admin password (printed in that terminal) →
   **Install suggested plugins** (includes Pipeline and JUnit) → create your admin user.
5. Create an API token: top-right **your name → Security → API Token → Add new token** → copy it.
6. Install the browser for the UI tests (from the QAForge folder, venv active):
   ```bash
   python scripts/dev.py browsers
   ```
7. In `.env`:
   ```ini
   CI_MODE=jenkins
   JENKINS_URL=http://localhost:8080
   JENKINS_USER=<your Jenkins user>
   JENKINS_API_TOKEN=<token>
   JENKINS_JOB=shoppay-ui-tests
   ```

## 4. Real browser (Playwright MCP)

```ini
PLAYWRIGHT_MCP_ENABLED=true
APP_UNDER_TEST_URL=http://localhost:8100/
```
The first use downloads `@playwright/mcp` via npx and uses your installed Google Chrome. To use Edge instead:
`PLAYWRIGHT_MCP_ARGS=-y @playwright/mcp@latest --headless --isolated --browser msedge`.

With this on, the **Self-Healing agent** opens the live app and checks that its proposed locator matches
exactly one element before it suggests a fix, and the **Automation Engineer** reads the live accessibility
tree so generated tests use real labels and test ids.

---

## 5. Check, seed, run

```bash
python scripts/dev.py connect-check      # PASS/FAIL per system with hints
python scripts/dev.py seed-real          # loads the demo scenario into Jira, Confluence, TestRail and your CI (GitHub or Jenkins)
python scripts/dev.py reset              # re-ingests everything from the real systems
python scripts/dev.py dev                # API, sample app and web app
```

`seed-real` creates in your accounts:
- **Jira:** 5 stories (the "Partial refunds" story is labelled `ready-for-qa` and has the injected comment),
  15 bugs (closed ones moved to Done). Real keys are new (e.g. `PAY-16`); the mapping is in `data/real_seed_map.json`.
- **Confluence:** 3 pages: refund rules, QA conventions, how we test refunds.
- **TestRail:** project `ShopPay` with 40 existing cases in sections per module.
- **GitHub Actions:** uploads the sample app (tests, `requirements.txt`, `.github/workflows/ui-tests.yml`) to your repo and
  starts two runs (about 2 minutes each) so there is pass/fail history. The workflow starts the app, runs the Playwright
  tests, and uploads `junit.xml` plus a DOM snapshot of every test.
- **Jenkins (if used):** pipeline job `shoppay-ui-tests` that runs the sample app's Playwright tests, publishes JUnit
  results, archives a DOM snapshot of every test, and **calls QAForge's webhook when it finishes**.

`connect-check` again should now show PASS for every enabled system.

---

## 6. Demo with real tools

1. **GitHub → Actions → ui-tests → Run workflow** (or Jenkins → Build Now), 2–3 times so there is history.
   The flaky demo test fails about half the time. Keep `dev.py dev` running.
2. QAForge **syncs finished runs and starts triage automatically** (GitHub: within about a minute through polling,
   or press **Sync CI** on the Triage board; Jenkins: through its webhook). Open
   **Triage board** in QAForge:
   - `test_partial_refund_rounding` → **product bug** (real bug: ₹500.01 instead of ₹500.00). Approve and
     the bug is created in **your Jira**, noted as a regression of the closed rounding bug.
   - `test_submit_refund_button` → **script/locator**. Self-healing compares the archived DOM of the last
     passing build (if any) or the live page, verifies the new locator in the real browser and proposes a diff.
     Approve → branch `qaforge/heal-…` in `sample-app`. Merge it to see the test go green on the next build:
     `git -C sample-app merge qaforge/heal-test-submit-refund-button`
   - `test_refund_history_pagination` → **flaky** (history alternates) → quarantined; the Jenkins job skips it
     from the next build on (it reads QAForge's quarantine file).
3. **Dashboard → Generate tests for PAY-xx (Partial refunds)**: QAForge reads the story and comments from
   your Jira, the docs from Confluence, posts the PO questions as a **Jira comment**, and after your review
   **publishes the cases to TestRail** (section `payments.refunds`) and comments the summary on the story.
4. Check the results in Jira, TestRail and Jenkins themselves.

---

## Troubleshooting

| Symptom | Fix |
|---|---|
| Jira 401 | Wrong email/token pair, or you used a "token with scopes" — create a plain API token |
| Jira 404 project | `JIRA_PROJECT_KEY` must match the project key exactly |
| "The requested API has been removed" | You're on old code: QAForge uses `/rest/api/2/search/jql` |
| Confluence space not found | Create space with key `QA` or set `CONFLUENCE_SPACE_KEY` |
| TestRail 403 "API disabled" | Administration → Site Settings → API → Enable API |
| TestRail 400 on add_case | Your project uses a different template/required custom fields — make them optional, or use the "Test Case (Text)" template |
| Jenkins 403 | Use the API token (not your password) as `JENKINS_API_TOKEN` |
| Jenkins build fails at `pytest` | Run `python scripts/dev.py browsers`; re-run `seed-real jenkins` from the activated venv so the job uses that Python |
| Jenkins "Scripts not permitted" | Manage Jenkins → In-process Script Approval → Approve |
| No auto-triage after build | Jenkins: QAForge API must be running on :8000; check the build log for "QAForge webhook". GitHub: wait one poll (`CI_POLL_SECONDS`) or press **Sync CI**; only runs from the last `CI_AUTO_TRIAGE_HOURS` (6) are triaged automatically |
| GitHub 401 / 403 / 404 | Token needs Actions + Contents read/write on that repository (plus **Workflows** only for `seed-real`, and **Pull requests** read/write to open PRs); `GITHUB_REPO` must be `owner/name` |
| GitHub run fails before tests | Open the run in the Actions tab: usually `pip install` or `playwright install` is blocked or timed out; re-run |
| Runs visible but no test details | The artifact expired (kept 7 days) or GitHub's blob storage is blocked by your network |
| Browser check fails | Install Google Chrome, or set `PLAYWRIGHT_MCP_ARGS` with `--browser msedge` |
| Every system FAILs in `connect-check` | The message now names the cause. On a company network it is almost always TLS inspection or a proxy: run `pip install truststore` (QAForge then trusts the Windows certificate store), or set `REAL_TOOLS_CA_BUNDLE=C:\path\company-ca.pem`; if a proxy is required set `HTTPS_PROXY=http://proxy:port` |
| Browser check: `ERR_CONNECTION_REFUSED` at localhost:8100 | Only means the sample app is not running: start `dev.py dev` first |

## Notes

- Atlassian may deactivate **inactive** Free sites; open Jira occasionally.
- For using Jira from your IDE (Claude Code, Cursor), Atlassian also offers its official hosted **Rovo MCP
  server**. QAForge itself uses the REST APIs directly so it works headless without Rovo admin settings.
- Agents still never write without approval: creating bugs, publishing cases and creating branches always
  pass through a human gate, whether the target is a mock or a real system.

## Pull requests from QAForge (push the approved branch and open the PR)

After a lead approves generated Playwright tests or a self-healing fix, QAForge creates a local branch (`qaforge/...`). When
GitHub is configured it then opens a **second approval**, "Push branch + open PR". Only after that approval does QAForge push
the branch and open a pull request into `GITHUB_BRANCH` (default `main`). It never pushes `main`, never forces, never merges
and never deploys. The release gate still decides whether the change may go to production.

What you need:
1. `CODE_REPO_PATH` must be a **clone of `GITHUB_REPO`** with an `origin` remote: `git clone https://github.com/<you>/<repo>.git`
   and set `CODE_REPO_PATH` to that folder. `git` 2.31 or newer (`git --version`).
2. The fine-grained token (this repository only) needs **Contents: Read and write** and **Pull requests: Read and write**.
   It does **not** need Workflows. QAForge refuses to publish a branch that touches `.github/workflows/`, so a CI change always
   goes through a person. (`seed-real` needs Workflows once to upload the pipeline; remove that permission afterwards.)
3. Without `GITHUB_REPO` and `GITHUB_ACTIONS_TOKEN` the second gate is simply not offered and the branch stays local, as before.

Rules enforced by the tool and policy:
- Approval is mandatory (`code.publish_branch_pr` is in `approval_required` and `must_require_approval`, never in
  `auto_allowed_writes`). The approval must name this tool: the approval of the earlier automation or heal gate cannot be reused.
- Gate `publish_pr` is for **lead or admin** and needs a **second person**: whoever started the run cannot approve it.
- Only branches that start with `qaforge/` are published; `origin` must match `GITHUB_REPO`; a PR that is already open for
  the branch is returned instead of creating another.
- The token is passed to git through the environment for that one command (never in the command line, `.git/config` or logs)
  and is scrubbed from every message QAForge returns. Pushes and pull requests are audited (`pr_opened`, `pr_found`, `pr_failed`).
- If the push or PR fails after approval, the run shows the reason on its page; fix the cause (remote, token, permissions)
  and re-run, because the approval was used up.
