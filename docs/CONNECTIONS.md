# Connections

## 1. Setup wizard (`/connections`, admin only)
Three steps, with a checklist at the top that shows what is missing:

1. **Connect and test** each system. These credentials apply to the whole installation.

   | System | You enter |
   |---|---|
   | Jira / Confluence | site URL, email, API token |
   | GitHub | fine-grained token |

2. **Create a workspace**: pick a Jira project; QAForge suggests the Confluence space and repository that
   match its key or name. Add the workflow file and branch, and save them together. QAForge clones the repository itself.
3. **Assign members**. Testers and leads see only their workspaces. See [WORKSPACES.md](WORKSPACES.md).
4. **Describe the app** (optional, admin or lead). See [ONBOARDING.md](ONBOARDING.md).

- Each card has **Test connection** (plain-language reason when it fails) and **Save**. Saving applies immediately; no restart.
- Values are saved in `data/connections.json` (owner-only file) and override `.env`. Tokens are write-only: the screen shows "saved", never the value. Blank token field = keep the saved one.
- Saving needs the `admin_actions` role and is audited (setting names only, never values).
- GitHub token permissions (fine-grained, selected repositories only): **Contents: Read and write, Workflows: Read and write, Actions: Read and write, Metadata: Read**.
- Behind a company proxy: `pip install truststore` or set `REAL_TOOLS_CA_BUNDLE`.
- Works with the old `scripts/dev.py` because it is a normal page of the app.

## 2. Loading the sample scenario into your own systems (optional)
Use an **empty or throw-away Jira project and repository**: `python scripts/dev.py seed-real` (one system name optional) creates the sample stories, test cases and CI workflow. Nothing is overwritten silently; run it only against test systems.

## API
`GET/PUT /api/connections`, `POST /api/connections/reset|test/{system}|discover/{list}` (test and discover: admin only).
