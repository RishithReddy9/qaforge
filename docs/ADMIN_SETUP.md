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
- **Run generated tests before review (recommended).** Configure `QAFORGE_ISOLATED_TEST_IMAGE` with a trusted local Docker image that already has the project's dependencies (and Docker on the backend host). Generated unit, integration and API tests then run in it before a person reviews them. The container has no network and gets a read-only staging copy of tracked source with known credential files filtered out. API tests pass there when the project can serve its API in-process (for example a FastAPI `TestClient` when `BASE_URL` is unset). Each failure is sorted against the story: a **test mistake** goes back to the model (up to 2 repair rounds, together with static-check findings); a **possible product bug** or a test that **needs the running app** is shown to the reviewer and does not block approval. Browser tests always run in CI after approval. Without the image, the review screen says "not run" and only the static checks apply.
- **Describe how tests sign in.** In **Setup → Describe the application**, set the sign-in method and list the **synthetic** test users (username, role). Generated tests use exactly these, together with the fixtures, helpers, API routes and request defaults QAForge reads from the repository (the *test contract*, shown on every automation review). If PII redaction hides those usernames, add them to `pii_allow_names` in `governance/policy.yaml` (a governed change; never a real person's name).
- **Which cases get automated with which test type.** Each case is labelled unit, API, browser or manual from its wording. A run only takes the cases its test type can check; the others are listed on the review with the reason (for example "needs a browser test").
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

### Sign in with Microsoft (Entra ID): one user list for every QAForge
Local accounts live in each server's own database. To create people once and use them on every QAForge (your laptop, the
Azure VM, a second team's server), let Microsoft Entra ID do the sign-in. Every installation that uses the same app
registration accepts the same people with the same roles.

1. **Azure portal → Microsoft Entra ID → App registrations → New registration.** Name `QAForge`, *Accounts in this
   organizational directory only* (single tenant). Redirect URI, platform **Web**: `https://<your domain>/api/auth/entra/callback`.
   Add `http://localhost:8000/api/auth/entra/callback` too if you run QAForge locally.
2. **App roles → Create app role** three times, allowed member type *Users/Groups*, with the **values** `admin`, `lead` and
   `tester` (the value must be exactly that).
3. **Certificates & secrets → New client secret.** Copy the value once.
4. **Enterprise applications → QAForge → Properties:** set *Assignment required?* to **Yes**. Then **Users and groups → Add
   user/group** and give each person or group one of the three roles. Someone without a role cannot get in.
5. **Conditional Access** (optional, recommended): require MFA for the QAForge app. QAForge does not ask Microsoft users for
   its own MFA code, so MFA for these people is Entra's job.
6. Set these in `.env` on every QAForge server and restart the API (`pip install -r backend/requirements.txt` first: it adds `pyjwt`):
   `ENTRA_TENANT_ID` (the Directory (tenant) ID), `ENTRA_CLIENT_ID` (the Application (client) ID), `ENTRA_CLIENT_SECRET`,
   `ENTRA_REDIRECT_URI` (the redirect URI from step 1 for *this* server). The sign-in page then shows **Sign in with Microsoft**.

How it behaves:
- The first Microsoft sign-in creates a QAForge user (username from the email before `@`). Later sign-ins find that person by
  their Entra object id, never by email, so an existing local account with the same name is never taken over (the new user
  gets `-2`).
- The role is read from Entra on **every** sign-in, so change roles in Entra, not on the Users page. A name listed under
  `roles.assignments` in `policy.yaml` still wins. Workspace membership is still given in QAForge (Setup → Assign members).
- Microsoft users have no QAForge password; reset their password or MFA in Entra. Disabling a user on the Users page still
  blocks them. Removing their role assignment in Entra blocks their next sign-in; sessions already open last until they
  expire (`session_hours` in `policy.yaml`), or end them from **Users**.
- Keep one local admin with MFA as the way in if Entra is unreachable.
- Only one tenant: `common` or `organizations` as the tenant switch Microsoft sign-in off.

## Langfuse traces

Set `LANGFUSE_BASE_URL`, `LANGFUSE_PUBLIC_KEY`, and `LANGFUSE_SECRET_KEY` in the QAForge server's environment, then restart it.
Use a Langfuse deployment with the v2 Observations API. Open **Metrics → Observability** as an admin and select a workspace.
The list shows traces exported with that workspace's tag and links to their QAForge runs when available.
Traces exported before workspace tagging are still available in Langfuse.

## Optional demo material
Run `python scripts/dev.py demo` to start QAForge with the sample app on port 8100. The command uses the existing QAForge database.
Use `python scripts/seed_real.py` to load example data into a throw-away Jira project and repository.


## Azure AI Search for workspace knowledge

QAForge uses Azure AI Search for keyword and vector retrieval. Jira, Confluence, the QAForge test library,
and the workspace repository are still synced by QAForge. SQLite still holds application records such as
workspaces, runs, approvals, and test cases.

1. In Azure Portal, create an **Azure AI Search** service that the QAForge backend can reach. Copy the service
   URL (for example, https://your-service.search.windows.net). Use a dedicated index for each environment.
   The backend creates the index on the first sync using the admin key.
2. In the Azure OpenAI resource used by `AZURE_FOUNDRY_ENDPOINT` and `AZURE_FOUNDRY_API_KEY`, deploy
   `text-embedding-3-large` or `text-embedding-3-small`. Use your **deployment name**, which can differ from
   the model name. Match the configured dimensions to that deployment (3072 for the default large
   configuration or 1536 for the default small configuration).
3. Add these values to the backend environment. For Docker Compose, use `deploy/.env`. For local development,
   use the repository's `.env`. Keep the keys in server configuration or your secret store.

   ```dotenv
   AZURE_SEARCH_ENDPOINT=https://your-service.search.windows.net
   AZURE_SEARCH_INDEX=qaforge-knowledge
   AZURE_SEARCH_ADMIN_KEY=<Azure AI Search admin key>
   AZURE_SEARCH_QUERY_KEY=<optional separate query key>
   AZURE_SEARCH_EMBEDDING_DEPLOYMENT=<your Azure OpenAI embedding deployment name>
   AZURE_SEARCH_EMBEDDING_DIMENSIONS=3072
   AZURE_SEARCH_SEMANTIC_RANKER=false
   ```

   Enable `AZURE_SEARCH_SEMANTIC_RANKER=true` after enabling semantic ranker on the service if you want semantic
   reranking. Hybrid keyword and vector search works without it. Queries can still use Azure keyword search
   if the embedding endpoint is temporarily unavailable.
4. Restart the backend with those settings. In each workspace, open **AI oversight > Operations > Sync** and
   choose **Full re-sync** so historical Jira and Confluence content reaches the Azure index. If using the API,
   send `POST /api/sync` with `{"full": true}` in the selected workspace. A first sync may take longer than later
   syncs because it creates and embeds the full index.
5. Check the sync status for errors, then ask a question about an indexed story ID or code symbol in **Ask**.
   The RAG knowledge panel shows the sources and embedding deployment in Azure. Allow time for new documents
   to become searchable after upload.

If you change the embedding model or dimensions, choose a new index name and run **Full re-sync** for each
workspace. Old SQLite search data and other existing SQLite records are left on disk. The app queries the
configured Azure index.

For the hosted evaluation jobs, use a **separate evaluation search index or service**. Add the same settings
to the eval Key Vault under the `eval-` prefix, for example `eval-azure-search-endpoint`,
`eval-azure-search-admin-key`, `eval-azure-search-index`, and `eval-azure-search-embedding-deployment`.
Make sure the evaluation Azure OpenAI credentials can call the embedding deployment.


## Model cost in Metrics

Open **Metrics > Cost > Cost by model** to see each model or deployment, its metered calls, input and output
tokens, current rates in USD per million tokens, and estimated spend over the selected date range. Embeddings
use an input rate only. Cached answers don't add model spend.

For private deployment aliases or a negotiated rate, set `LLM_MODEL_RATES_JSON` on the backend and restart.
Use the exact model reference shown in the table. The input and output values are USD per million tokens.

    LLM_MODEL_RATES_JSON='{"azure/my-chat-deployment":{"input":2.5,"output":15},"azure/my-embedding-deployment":{"input":0.02,"output":0}}'

These numbers illustrate the configuration format. Enter your own Azure or gateway rates. For the current
Azure Search embedding deployment, you can also set `AZURE_EMBEDDING_PRICE_IN_PER_M` directly. If you want a
public OpenAI reference estimate for a deployment with an opaque name, set `AZURE_EMBEDDING_BASE_MODEL` to
its actual embedding model. Otherwise, unrecognized deployments without a rate show **Unpriced**.
QAForge preserves previously recorded costs and can backfill older successful calls that lacked a price.
Azure AI Search and safety service charges are outside this model estimate.
