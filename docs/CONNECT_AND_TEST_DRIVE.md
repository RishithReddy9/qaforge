# Connections and the test drive

## 1. Connections page (`/connections`)
Choose real systems without editing `.env`:

| System | You enter | You pick from a list |
|---|---|---|
| Jira / Confluence | site URL, email, API token | Jira project, Confluence space |
| TestRail | URL, user, API key | TestRail project |
| GitHub Actions | fine-grained token | repository, workflow file, branch |

- Each card has **Test connection** (plain-language reason when it fails) and **Save**. Saving applies immediately; no restart.
- Values are saved in `data/connections.json` (owner-only file) and override `.env`. Tokens are write-only: the screen shows "saved", never the value. Blank token field = keep the saved one.
- Saving needs the `admin_actions` role and is audited (setting names only, never values).
- GitHub token permissions (fine-grained, selected repo only): **Contents: Read and write, Workflows: Read and write, Actions: Read and write, Metadata: Read**.
- Behind a company proxy: `pip install truststore` or set `REAL_TOOLS_CA_BUNDLE`.
- Works with the old `scripts/dev.py` because it is a normal page of the app.

## 2. Test drive (`/test-drive`)
Use an **empty or throw-away repository** and a **test Jira project**.

1. Connections: real Jira, real GitHub, pick project and repository.
2. **Create sample Jira tickets**: preview, then confirm. Creates 3 stories (refunds, saved cards, an AI chatbot) and 3 bugs, all labelled `qaforge-sample`. Running again skips existing ones. The refund story contains a vague criterion and a harmless prompt-injection comment to exercise the guards.
3. **Push the sample app**: preview lists every file, then one commit adds the app, its Playwright tests and the CI workflow. The push starts the workflow itself (about 2 minutes).
4. **Load now**: reads Jira and the finished CI run.
5. Stories: generate test cases for the refund story, answer the clarifying questions, approve (human in the loop stays on).
6. Triage: the CI run has a rounding failure, a fragile locator and a flaky pagination test.
7. Chatbot story: onboard the app, then use AI app testing.

Nothing is deleted or overwritten silently: the preview names each action and writes happen only after "Yes, do it" (API: `confirm: true`).

## API
`GET/PUT /api/connections`, `POST /api/connections/reset|test/{system}|discover/{list}`, `GET /api/test-drive`, `GET /api/test-drive/preview/{jira|github}`, `POST /api/test-drive/apply/{jira|github|ci}`, `POST /api/test-drive/ingest`.
