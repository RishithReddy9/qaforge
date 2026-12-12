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
| **Failures** | Failed tests from CI, sorted by likely cause |
| **Test evidence** | What has been tested for a change, and advice about risk |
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
From **My work** or **Test evidence**, open **Test cycles**: give it a name and release, pick cases and who runs them, record
results, and a lead signs it off. A failed result offers a bug draft here.

## Failures
Each failed CI test gets a likely cause:

| Cause | What happens |
|---|---|
| Product bug | A bug is drafted. It is filed in Jira only after approval |
| Broken test script | A fix is proposed. A lead approves it |
| Flaky | You can ask to quarantine it. This changes a file in the repository, so it needs approval |
| Environment or test data | A notice in "My work". The CI job may be rerun automatically |

If a rerun or quarantine is refused, the screen says it failed. When a bug moves to Done in Jira, its linked tests are rerun once.

## Approvals
Anything that writes to Jira or GitHub waits for a person (rerunning a CI job is the one exception). Code changes need a lead
or admin, and not the person who started the work. As a tester you will see **Send approval request to lead**.

## Test evidence
Shows two things separately: **what has been tested** for a change, and **code-risk advice**. It warns; it never blocks a merge.
Open pull requests are checked automatically. Nothing is posted to GitHub.

## What QAForge can get wrong
Check expected results against the story before you approve. Managed safety screens for hidden instructions and redacts
supported personal identifiers. Detection can miss names, addresses and identifiers outside the recognizer's language or
coverage. Use synthetic data in test drafts. You can mark an Ask answer helpful or unhelpful to give the team feedback.
