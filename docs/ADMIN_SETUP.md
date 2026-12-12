# QAForge admin setup guide

## 1. Install and start
Needs Python 3.12+, Node.js 20+ and git.

```bash
python -m venv .venv          # then activate it
pip install -r backend/requirements.txt
python scripts/dev.py setup   # creates .env and installs the web app
python scripts/dev.py dev
```

For a server deployment see [AZURE_DEPLOYMENT.md](AZURE_DEPLOYMENT.md) and [PIPELINE_SETUP.md](PIPELINE_SETUP.md).

## 2. `.env`: only what starts the server, and secrets
Day-to-day settings are changed in the web page. Never commit `.env`.

| Key | Why |
|---|---|
| `GENAILAB_BASE_URL`, `GENAILAB_API_KEY` (or `AZURE_FOUNDRY_ENDPOINT`, `AZURE_FOUNDRY_API_KEY`, `AZURE_DEPLOYMENT`; or `GROQ_API_KEY`, `GEMINI_API_KEY`) | At least one real model provider. There is no mock mode |
| `ALLOW_EXTERNAL_FALLBACK=false` | Keeps data away from Groq and Gemini. A workspace can also be set to internal providers only |
| `QAFORGE_AUTH=on` | Sign-in. Leave it on |
| `QAFORGE_SECRET_KEY` | Encrypts MFA secrets (otherwise `data/secret.key` is created; back it up) |
| `QAFORGE_COOKIE_SECURE=true`, `FRONTEND_ORIGIN` | When served over HTTPS |
| `QAFORGE_BOOTSTRAP_TOKEN` | Set it if other machines can reach the API before the first admin exists |
| `CONTENT_SAFETY_ENDPOINT/KEY`, `AZURE_LANGUAGE_ENDPOINT/KEY`, `GUARDRAIL_PROVIDER` | Optional Azure guardrails ([AZURE_GUARDRAILS.md](AZURE_GUARDRAILS.md)). Without Azure PII detection, **names and addresses are not redacted** |
| `APPLICATIONINSIGHTS_CONNECTION_STRING` | Optional traces |

Check the models: `python scripts/dev.py models`.

## 3. First admin
Open the web page; it shows **Set up**. Create the admin, scan the QR code, save the recovery codes.
Locked out? On the server: `cd backend && python -m app.auth.cli list | reset-password USER | reset-mfa USER | unlock USER`.

## 4. Two users for second-person approval
Code changes must be approved by a lead or admin who did **not** start them.

1. **Users → Add user**: for example `tina`, role **tester**. Use the same email as her Jira account, so Jira assignees match.
2. **Users → Add user**: for example `leo`, role **lead**.
3. After step 7, add both as members of the workspace.

Each gets a temporary password, shown once. Tina starts the automation; Leo approves it.

## 5. Jira and Confluence Cloud
1. At id.atlassian.com → **Security → API tokens**, create a token for an account that can read and write the project.
2. **Setup → Connect**: site URL (`https://<you>.atlassian.net`), email, token. Press **Test connection**, then **Save**.

## 6. GitHub
Create a fine-grained token limited to the repository:

| Permission | Access | Used for |
|---|---|---|
| Contents | Read and write | Reading code, pushing `qaforge/*` branches, the quarantine file |
| Actions | Read and write | Reading results, starting and rerunning the test workflow |
| Pull requests | Read and write | Opening pull requests and reading them |
| Metadata | Read | Required by GitHub |

`Workflows` is not needed. Paste the token in **Setup → Connect**.

## 7. Create the workspace
Select the Jira project, Confluence space, GitHub repository and branch on the first-project screen or in **Setup → Workspace**.
QAForge downloads the code from GitHub and finds its workflows. Browser and API tests use the test environment configured in
the repository's CI workflow. Add members in Setup if other people need access to the workspace.

## 8. Test workflows in your repository
QAForge discovers every workflow, including build and deploy jobs. You can configure a workspace before adding CI.
For test evidence, upload JUnit XML as a workflow artifact. QAForge looks in `reports`, `junit`, and `test-results` artifacts first.
Use separate artifact names for matrix jobs, such as `reports-chromium` and `reports-firefox`. QAForge keeps their results distinct.
To dispatch a fixed-bug retest against the configured branch, the originating workflow needs `workflow_dispatch`.

```yaml
# .github/workflows/ui-tests.yml
name: ui-tests
on:
  workflow_dispatch:
  push:
    branches: [main]
jobs:
  tests:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with: { python-version: "3.12" }
      - run: pip install -r requirements.txt
      - run: pytest --junitxml=reports/junit.xml
      - uses: actions/upload-artifact@v4
        if: always()
        with:
          name: reports
          path: reports        # junit.xml; optionally coverage.xml or lcov.info
          retention-days: 7
```

- Link a Python test to a QAForge case with `@pytest.mark.case("<id>")` and `record_property("qaforge_case", "<id>")` so the case key reaches JUnit. Use `[case:<id>]` in Jest, Vitest and Playwright test titles.
- To enable optional isolated unit or integration test execution, configure `QAFORGE_ISOLATED_TEST_IMAGE` with a trusted local Docker image that already has the project's dependencies. The container has no network and gets a read-only staging copy of tracked source with known credential files filtered out. Browser and external API tests wait for an approved CI environment with access to the app.
- **Quarantine** commits the test name to `quarantine.json` at the repository root. Your tests must skip what it lists:

```python
# conftest.py
import json, pathlib, pytest
def pytest_collection_modifyitems(items):
    p = pathlib.Path(__file__).parent / "quarantine.json"
    listed = json.loads(p.read_text()) if p.exists() else {}
    for item in items:
        if item.name.split("[")[0] in listed:
            item.add_marker(pytest.mark.skip(reason="quarantined by QAForge"))
```

## 9. Approvals and safety
- Writes to Jira and GitHub need a person, including the Jira analysis comment and quarantine. Rerunning a CI job does not.
- **AI oversight → Safety**: kill switch and daily token budget for each agent.
- **Injection detection is not complete.** Pattern rules catch common phrasings, including some paraphrases and Hindi, but a
  new wording can get through. The human approval is the real control.
- **Audit log:** events are hash-chained and sealed, with an anchor kept outside the database so that deleted or rebuilt seals
  are noticed. Remaining limit: someone who can rewrite both the database and the anchor file on the server can still forge
  history. For stronger proof, copy the anchor to storage that person cannot write to.

## 10. Users, roles and sessions
`tester < lead < admin`, defined in `backend/app/governance/policy.yaml`. Testers and leads see only their workspaces.
MFA is required for all roles by default. **Users** and **AI oversight → Governance & security** show sessions, lockouts and
the audit log.

## Langfuse traces

Set `LANGFUSE_BASE_URL`, `LANGFUSE_PUBLIC_KEY`, and `LANGFUSE_SECRET_KEY` in the QAForge server's environment, then restart it.
Use a Langfuse deployment with the v2 Observations API. Open **Metrics → Observability** as an admin and select a workspace.
The list shows traces exported with that workspace's tag and links to their QAForge runs when available.
Traces exported before workspace tagging are still available in Langfuse.

## Optional demo material
Run `python scripts/dev.py demo` to start QAForge with the sample app on port 8100. The command uses the existing QAForge database.
Use `python scripts/seed_real.py` to load example data into a throw-away Jira project and repository.
