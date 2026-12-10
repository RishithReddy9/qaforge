# Connections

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

## 2. Loading the sample scenario into your own systems (optional)
Use an **empty or throw-away Jira project and repository**: `python scripts/dev.py seed-real` (one system name optional) creates the sample stories, test cases and CI workflow. Nothing is overwritten silently; run it only against test systems.

## API
`GET/PUT /api/connections`, `POST /api/connections/reset|test/{system}|discover/{list}`.
