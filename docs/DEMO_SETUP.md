# Demo setup: from nothing to an approved pull request

About 45 minutes the first time. Do the steps in order.

## What you need

- Python 3.12+, Node.js 20+ and git
- At least one model key (see `.env.example`)
- A free Atlassian site (Jira and Confluence) and a GitHub account
- An authenticator app on your phone
- Two browser windows: a normal one and a private one

## 1. Get a project to demo

**Your own project:** you need a Jira project with at least one story, and a GitHub repository whose workflow uploads
`junit.xml` in an artifact named `reports` ([details](REAL_TOOLS_SETUP.md#2-github)). Skip to step 2.

**The sample refund project:**

1. In Atlassian, create a Scrum project with key `PAY` and a Confluence space with key `QA`, and an
   [API token](https://id.atlassian.com/manage-profile/security/api-tokens).
2. In GitHub, create an empty private repository, for example `shoppay-ui-tests`, and a fine-grained token for it with
   **Actions**, **Contents**, **Pull requests** and **Workflows** read and write.
3. Put these in `.env`:
   ```ini
   ATLASSIAN_SITE_URL=https://your-site.atlassian.net
   ATLASSIAN_EMAIL=you@example.com
   ATLASSIAN_API_TOKEN=<token>
   GITHUB_ACTIONS_TOKEN=<token>
   JIRA_PROJECT_KEY=PAY
   CONFLUENCE_SPACE_KEY=QA
   GITHUB_REPO=<your-user>/shoppay-ui-tests
   ```
4. Load the sample data. It also starts two CI runs (about 2 minutes each):
   ```bash
   python scripts/dev.py seed-real
   ```
5. Remove the **Workflows** permission from the token afterwards.

## 2. Start QAForge

```bash
pip install -r backend/requirements.txt
python scripts/dev.py setup      # first time only
python scripts/dev.py dev
```

Open http://localhost:3000.

## 3. Create the admin

The first visit opens a setup page. Choose a user name and a password of at least 12 characters, scan the QR code with
your authenticator app and save the recovery codes.

## 4. Connect Jira and GitHub

**Setup → 1. Connect and test.** Enter the site URL, email, API token and GitHub token (skip what is already in `.env`).
Press **Test connection** on both.

## 5. Create the workspace

**Setup → 2. Create a workspace.**

| Field | Sample project | Your project |
|---|---|---|
| Jira project | PAY | your project |
| Confluence space | QA | your space |
| GitHub repository | `<your-user>/shoppay-ui-tests` | your repository |
| Workflow file | `ui-tests.yml` | your workflow |
| Branch | `main` | your default branch |
| Application URL | `http://localhost:8100` | where your app runs |
| Critical modules | `payments.refunds` | optional |

Press **Create workspace**, then **Check GitHub** next to it. Every line should say **ok**. If it says there is no
finished run, open your repository's **Actions** tab, run the workflow, wait for it to finish and check again.

## 6. Add the two people

Code needs approval from a **second person**: whoever starts a run cannot approve its code. So you need two users.

**Users → Add user**, twice:

| User name | Role | In the demo |
|---|---|---|
| `tina` | tester | writes the tests and starts automation |
| `lee` | lead | approves the code |

Each gets a temporary password, shown once. Then **Setup → 3. Assign members**: add both to the workspace and save.

Sign in as `tina` in your normal window and as `lee` in the private window. Each chooses a new password and scans their
own QR code.

## 7. Run the demo

**As tina (tester)**

1. **Stories** → open a story that is Ready for QA → **Generate test cases**.
2. Answer the questions, then review the cases. None is approved until you choose: approve, edit or reject them one by one,
   or press **Approve all shown**. Then **Add to test library**.
3. Back on the story, press **Automate**.
4. Open the approval. Instead of Approve, tina has **Send approval request to lead**. Press it.

**As lee (lead)**

5. **Review queue** → open the request → read the code → approve.
6. A second approval appears: push the branch and open a pull request. Approve it and open the link on GitHub.

**A failing test**

7. **Triage board** → pick a failed test → triage it. A product bug produces a bug draft; approve it and it appears in
   Jira. A broken locator produces a fix that lee approves. A flaky test asks lee to approve quarantining it.
8. In Jira, move that bug to **Done**. In QAForge, **Operations → Sync → Sync now**. QAForge re-runs the linked test.

## If something goes wrong

| What you see | What to do |
|---|---|
| "Jira is not connected" or "GitHub is not connected" | Redo step 4 |
| No stories | **Operations → Sync** shows why |
| A line in **Check GitHub** says missing | It says what to change; change it and check again |
| lee cannot see anything | lee is not a member of the workspace (step 6) |
| Approve is not offered | You started that run: the other person has to approve |
