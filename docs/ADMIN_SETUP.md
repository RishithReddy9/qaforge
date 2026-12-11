# Setting up and running QAForge

For the person who installs QAForge and manages it. Testers and leads need only the [tester guide](TESTER_GUIDE.md).

Related: [Azure deployment](AZURE_DEPLOYMENT.md) · [pipeline](PIPELINE_SETUP.md) · [Azure guardrails](AZURE_GUARDRAILS.md) ·
[Azure AI Foundry and DeepEval](AZURE_AND_DEEPEVAL.md) · [safety and governance controls](PRODUCTION_READINESS.md)

## 1. What you need

- Python 3.12+, Node.js 20+, git 2.31+
- At least one model key (see `.env.example`)
- Jira Cloud and Confluence Cloud (the free plans are enough) and a GitHub repository with GitHub Actions

## 2. Install and start

```bash
pip install -r backend/requirements.txt
python scripts/dev.py setup      # first time only
python scripts/dev.py dev        # API :8000, web :3000
```

For a server, use [Azure deployment](AZURE_DEPLOYMENT.md). The browser and the API must share a site (`localhost` for
both, not `localhost` and `127.0.0.1`). Behind HTTPS set `QAFORGE_COOKIE_SECURE=true`.

## 3. The first admin

Open the web app: the first visit asks you to create the admin, scan a QR code and save recovery codes.

- If other machines can reach the API, set `QAFORGE_BOOTSTRAP_TOKEN` first; the page then asks for it.
- Back up `data/secret.key` (or set `QAFORGE_SECRET_KEY`): it encrypts the MFA secrets.
- Locked out? On the server: `cd backend && python -m app.auth.cli list | reset-password USER | reset-mfa USER | unlock USER`.
- `QAFORGE_AUTH=off` removes sign-in and role checks. For a local demo only.

## 4. Prepare Jira and GitHub

**Atlassian:** create an API token at id.atlassian.com/manage-profile/security/api-tokens (a plain token, not "with scopes").

**GitHub:** a fine-grained token for the repository with **Actions**, **Contents** and **Pull requests** read and write.
QAForge does not need **Workflows**, and refuses to change workflow files.

Your test workflow must:

1. have a `workflow_dispatch` trigger, ideally with a `tests` input passed to the test runner (otherwise a re-run runs
   everything, and QAForge says so);
2. upload an artifact named `reports` containing `junit.xml`. Optional in the same artifact: `dom/<test name>.html`
   (used to repair broken locators) and `coverage.xml` or `lcov.info`.

`sample-app/.github/workflows/ui-tests.yml` is a working example.

## 5. Setup page

1. **Connect and test** Jira and GitHub. Saved values are kept in `data/connections.json` (owner-only), override `.env`,
   and are never shown again.
2. **Create a workspace:** one Jira project with its Confluence space, repository, workflow, branch and the address of the
   application under test. Press **Check GitHub**: every line should say ok. Optionally name critical modules, or keep
   the workspace's data on internal model providers only.
3. **Members:** testers and leads see only workspaces they belong to. Admins see all.
4. **Describe the app** (optional): QAForge drafts a description from the code; a lead or admin confirms it, and the AI
   uses it.

QAForge downloads the repository into `data/repos/` and keeps it up to date. You can instead name a folder on the server;
QAForge reads it and never changes it. There is no default workspace.

## 6. People

**Users → Add user.** Roles are `tester`, `lead`, `admin`. `roles.assignments` in `backend/app/governance/policy.yaml`
wins over the role set on the page.

- Give each user **the same email address as in Jira**: that is how stories are assigned. Jira often hides addresses;
  a lead then assigns by hand.
- Code approvals need a second person, so a team needs at least one lead besides whoever starts the work.
- MFA is required for the roles in `auth.mfa_required_roles` (default: all).

## 7. Day-to-day settings

**Setup → Day-to-day settings:** how long a result stays valid, how often to sync and look for CI results, when to ask a
person about a failure, how many questions per story, and the token budget. They apply immediately.

**AI oversight → Safety** has the kill switch and a daily budget for each AI agent.

Everything else (keys, TLS, which providers may receive data) is in `.env`.

## 8. Questions the project has already answered

Put decided rules in `project_context.yaml` at the root of the repository. QAForge uses them instead of asking, and
treats every statement as true, so keep it accurate.

```yaml
glossary:
  guest: A customer checking out without an account.
facts:
  - id: F-CVV-1
    keywords: [[cvv, mandatory], [cvv, every]]   # answers a question containing all words of any group
    statement: CVV re-entry is mandatory on every saved-card payment.
standard_checks:                                  # extra test conditions for matching stories
  - applies_to_modules: [payments.checkout]
    applies_to_keywords: [card, cvv]
    checks:
      - {name: Card data is never shown in the UI, API, logs or URLs, type: security, risk: high}
```

`qaforge_map.yaml` in the repository maps code paths to modules and their tests. Test evidence uses it to work out which
tests a change affects.

## 9. Data, safety and what to check

- Emails, card and ID numbers, phone numbers, keys, tokens and passwords are removed before any model call. **Names and
  addresses are removed only with Azure AI Language** ([setup](AZURE_GUARDRAILS.md)). Audio is not redacted.
- Groq and Gemini are used only with `ALLOW_EXTERNAL_FALLBACK=true`, and never for a workspace set to internal providers.
- Never turn off certificate checking. Behind an inspecting proxy: `pip install truststore`, or set the `*_CA_BUNDLE` value.
- Old traces and model records are deleted daily (`retention_days` in the policy). The audit log is not.
- Audit seals are also written to `data/audit_anchor.jsonl`. Put `AUDIT_ANCHOR_FILE` somewhere the app's operators
  cannot edit. If you delete the data folder by hand, delete that file too.

Changes to prompts, agent settings, models or policy appear in **AI oversight → Governance** for approval. In production
they need a passing eval run:

```bash
pip install -r backend/requirements-eval.txt
python scripts/dev.py evals
```

The pass marks are provisional until you have run the evals several times on your own models.

## 10. Optional extras

**A real browser** for grounding generated tests: `PLAYWRIGHT_MCP_ENABLED=true` (uses installed Chrome).

**Running generated tests before review** needs Docker on the server:

```bash
docker build -f deploy/script-runner.Dockerfile -t qaforge-runner .
# .env
SCRIPT_RUNNER_IMAGE=qaforge-runner
```

The container gets only the test files, no secrets, and can reach only the application under test. Do not give the
QAForge API container the Docker socket: that would give the app control of the machine. Without a runner, reviewers see
"Not run".

**Traces in Azure:** `APPLICATIONINSIGHTS_CONNECTION_STRING`.

## 11. Is it working?

- `GET /health` answers `ok`, `degraded` or `down`. Admins get detail at `/api/admin/health`.
- Failures show on **My work**; syncs are under **AI oversight → Operations → Sync**.
- Logs: the console and `data/logs/qaforge.log` (rotates), one line per request with a request id, user and workspace.
- Back up the `data/` folder.

| Problem | Fix |
|---|---|
| "Jira is not connected" / "GitHub is not connected" | Setup, step 1 |
| Jira 401 | Wrong email and token pair, or a token with scopes |
| GitHub 401, 403 or 404 | The token needs Actions, Contents and Pull requests read and write |
| Runs appear without test details | The `reports` artifact is missing or expired, or the network blocks `*.blob.core.windows.net` |
| A user sees nothing | They are not a member of a workspace |
| Approve is not offered | They started that work: someone else must approve |
| Every connection fails | A proxy or TLS inspection: see section 9 |

## 12. A demo with sample data

Use throw-away accounts. In `.env` set the Atlassian and GitHub values plus `JIRA_PROJECT_KEY=PAY`,
`CONFLUENCE_SPACE_KEY=QA` and `GITHUB_REPO=<you>/shoppay-ui-tests`; give the token **Workflows** write while loading, then:

```bash
python scripts/dev.py seed-real
```

Remove the Workflows permission afterwards. Create a workspace with application URL `http://localhost:8100`, add a
tester and a lead, and follow the [tester guide](TESTER_GUIDE.md) as the tester, approving code as the lead in a private
browser window.
