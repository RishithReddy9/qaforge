# QAForge for testers and leads

QAForge helps you turn Jira stories into test cases, run them, deal with failures and show what was tested.
Nothing is changed in Jira or GitHub until a person approves it.

## Signing in

Your admin gives you a user name and a temporary password. On first sign-in you choose your own password and scan a QR
code with an authenticator app. Save the recovery codes: each works once if you lose your phone.

If you belong to more than one team, pick the workspace at the top of the screen.

## My work

This is your home page: everything waiting for you, oldest first, with one button each. For example:

| Item | What to do |
|---|---|
| Create test cases | A story assigned to you has none yet |
| Answer the questions | Something in a story is unclear |
| Review the new test cases | Approve, edit or reject them |
| Run test cases | Record whether they passed |
| Check test cases: the story changed | Confirm each is still right |
| Pull request #12: 2 warnings | See what has and has not been tested for it |
| Choose who tests this | Leads: a story nobody has |

The number in the menu is how many items you have. A message appears when a new one arrives. If something is broken
(Jira unreachable, the AI not answering, a budget used up), a red box at the top says so.

A story is yours when its Jira assignee has the same email address as your QAForge account. A lead can give it to
someone else, and set a due date, on the story page.

## From story to tested

Open a story. The bar at the top shows where it stands: **Questions → Cases → Review → Automate → Results**, with the
one thing to do next.

### 1. New code (before you create the cases)
If the story's code is not on the main branch yet, pick its pull request or branch under **New code for this story**.
QAForge reads it for this story only. If you do not pick one, it says "New code not available" and does not compare the
story with any code.

### 2. Create test cases and answer questions
Press **Create test cases**. QAForge may ask up to a few questions.

- Answer them, or press **Skip unanswered** and it records what it assumed.
- To ask the product owner, press **Post to Jira and wait for a reply**. The questions stay open. They reply with the
  question number first, such as `Q1: yes`. Press **Read replies from Jira**: the answers fill in for you to check.
  Nothing is used until you submit.

### 3. Review
Nothing is approved until you say so. Approve, edit or reject each case, or press **Approve all shown**, then
**Add to test library**. A case you leave undecided stays a draft. You can tick a box to post a short summary on the
Jira story.

### 4. Automate (optional)
Press **Automate…** and choose the cases. The suggested ones are ticked, each with a reason.

QAForge writes the test code. A lead who did not start it approves the code, then approves the pull request. The case
shows:

| Label | Meaning |
|---|---|
| Script in review | Waiting for a lead |
| Waiting to be merged | Approved, but the pull request is not merged |
| Waiting to pass in CI | Merged, but the test has not passed yet |
| Automated | Merged and passing; CI now fills in the results |

If your server can run the new code safely before review, the lead sees whether it passed. Otherwise it says **Not run**.

### 5. Results
On **Test cases**, record **Passed**, **Failed** or **Blocked**. Failed and blocked need a note. After a failed result you
can press **Report a bug**: QAForge drafts it from your note, and it is filed in Jira only after you approve it.

A result older than 30 days (your admin can change this) counts as not run.

## Test cycles

For a release, tick cases on **Test cases**, type a name and the release, and press **Start a test cycle**. On the
**Test cycles** tab, give each case to someone and record results. A lead signs the cycle off; if anything did not pass,
they have to say why that is acceptable. A signed cycle cannot be changed.

## Failures

Failed tests from CI, with why QAForge thinks each failed:

| Reason | What happens |
|---|---|
| Bug in the product | A bug report is drafted; you approve it before it goes to Jira |
| Test needs updating | A fix is proposed; a lead approves it |
| Unreliable test | A lead decides whether to skip it |
| Environment or test data problem | The test is re-run and you get a notice |

When QAForge is not sure, it asks you.

## Test evidence

**Changes:** for a pull request or commit, two lists.

- **What has been tested:** has CI run it, did the affected tests pass, do the affected test cases have a recent pass,
  are there open P1 bugs (a change that names the bug it fixes is not counted against it).
- **Worth a closer look in the code:** advice, such as a critical area changed or no tests for part of it.

It warns and never blocks. People decide what to release. New pull requests are checked automatically.

**Releases:** each release with its test cycles, what did not pass, who signed off, and open P1 bugs.

## Ask and Reports

**Ask** answers questions from your team's stories, bugs, test cases, documents and code, and shows its sources.

**Reports** has coverage, traceability (story → criteria → cases → results), failures and the sign-off summary. Each can
be saved as a PDF.

## Who can approve what

| Approval | Tester | Lead or admin |
|---|---|---|
| Questions, test case review, bug report, why a test failed | yes | yes |
| New test code, test fix, pull request, skipping a test | no: send the request to a lead | yes, if they did not start it |
| Test cycle sign-off, reassigning a story | no | yes |

## Good to know

- The AI can be wrong. That is why you review everything it writes.
- It tries to ignore instructions hidden in tickets, but it cannot catch every one. Read what you approve.
- Press **Ctrl+K** to search from anywhere. Take the tour again from the menu under your name.
