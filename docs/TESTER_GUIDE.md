# QAForge tester guide

Everything here happens in the web page. You need a sign-in from your admin and membership of a workspace (one workspace per
Jira project).

## Sign in
1. Open the QAForge address your admin gave you.
2. Enter your username and temporary password, choose a new password, and scan the QR code with an authenticator app.
3. Save the recovery codes. Each works once.

## Your menu
| Page | What it is for |
|---|---|
| **My work** | Your home page. What is waiting for you, oldest first, with one action each. Notices appear here too |
| **Stories** | Jira stories in your workspace |
| **Test cases** | Your test library, grouped by story. Record results here |
| **Triage Board** | Recent CI runs, likely failure causes, and next steps |
| **Impact Analyzer** | Affected modules, tests, and evidence for a change |
| **Ask** | Questions about your stories, documents and code, with sources |
| **Reports** | Coverage, traceability, failures and sign-off summary |

Use the switcher at the top to change workspace.

## From a story to "tested"
Open a story. The page shows one path and your next step.

1. **Questions.** QAForge reads the story and asks only what your documents cannot answer. Answer them, or send them to the
   product owner. If the product owner replies in Jira, check the reply QAForge picked up and confirm it before it is used.
2. **Cases.** QAForge writes test cases and test data. Both functional and non-functional cases are written.
3. **Review.** Approve, edit or reject **each** case. Nothing is approved for you: a case you do not decide stays pending.
   Approved cases join the library. A comment on the Jira story is posted only after it is approved.
4. **Automate.** Choose which cases to automate (QAForge suggests some and says why). A lead approves the code, and it goes to
   GitHub as a pull request. A case counts as **automated** only after the pull request is merged and the test passes in CI.
5. **Results.** CI results fill in automated cases. For manual cases, record **passed**, **failed** or **blocked** (the last two
   need a note). A failed result in a test cycle offers a bug draft; nothing is filed until it is approved.

If the story changes in Jira, its test cases are flagged for you to look at again. A result older than 30 days counts as not run.

## New code for a story
The story page lists pull requests or branches that mention the story key. Pick the right one; QAForge shows the branch and
commit it read. If there is none it says **new code not available** and does not report mismatches between story and code.
You get a notice when that pull request changes. Generated scripts are not run before review.

## Test cycles
From **My work** or **Impact Analyzer**, open **Test cycles**: give it a name and release, pick cases and who runs them, record
results, and a lead signs it off. A failed result offers a bug draft here.

## Triage Board

Open **Work > Triage Board** and choose **Get latest results** to sync CI now. The background poll also imports results and queues fresh failures automatically. A failed workflow can appear without individual test results. If the board says **No test results available for triage**, use **Open run** to check the failed job. If the tests ran, check that the workflow uploaded a JUnit XML report, then sync again.

In **Recent CI runs**, use **Show tests** to expand a run. Failed tests appear first. Check **Category**, **Confidence**, and **Next step**, then open **Triage details** to see the evidence or **Open review** to see a pending decision. Use **Start triage** for an imported failure the automatic queue has not picked up.

| Cause | What happens |
|---|---|
| Product bug | A bug is drafted. It is filed in Jira only after approval |
| Broken test script | A fix is proposed. A lead approves it |
| Flaky | You can ask to quarantine it. This changes a file in the repository, so it needs approval |
| Environment or test data | A notice in "My work". The CI job may be rerun automatically |

If confidence is low, the board asks a reviewer to confirm the category. The **Defects** section tracks drafts and filed bugs. Release approvers can choose **Mark fixed to retest** on a filed AI defect to queue its linked tests. **GitHub Actions workflows** shows the latest status for each connected workflow.

## Approvals
Anything that writes to Jira or GitHub waits for a person (rerunning a CI job is the one exception). Code changes need a lead
or admin, and not the person who started the work. As a tester you will see **Send approval request to lead**.

## Impact Analyzer
Open a recent check to see the affected modules and dependencies, test evidence for the commit, and code-risk advice. Evidence warnings do not block a merge.
Open pull requests are checked automatically. Nothing is posted to GitHub.

## What QAForge can get wrong
Check expected results against the story before you approve. Managed safety screens for hidden instructions and redacts
supported personal identifiers. Detection can miss names, addresses and identifiers outside the recognizer's language or
coverage. Use synthetic data in test drafts. You can mark an Ask answer helpful or unhelpful to give the team feedback.
