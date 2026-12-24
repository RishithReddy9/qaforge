# Fewer questions for the Product Owner

A thin story ("Saved cards at checkout") can make a model raise a dozen questions. Most of them are already
decided somewhere (a Confluence page, a past story, the code). QAForge therefore never sends the model's raw
question list to the PO. Every question goes through this pipeline first:

```
raw questions (analyst) ─► already answered in this run?
                        ─► remembered PO decisions (this workspace)                  → assumption, source "decision:mem_…"
                        ─► knowledge base (Jira stories / bugs, Confluence, code, API spec) → assumption, source "<doc id>"
                        ─► cap: at most 3 blocking questions are asked (AC-linked first)
                        ─► everything else → labelled assumption, source "ai_default"
```

There is no hand-written context file. Everything comes from the workspace's own Jira, Confluence and repository
(synced automatically) and from answers the PO gave before. To stop a question being asked, write the decision where
the team keeps decisions (a Confluence page or the story), or answer it once: the answer is remembered.

| Kind | Status | Meaning |
|---|---|---|
| `R-n` (decision / kb) | `resolved` | A decided fact with a source. Treated as a requirement, not asked. |
| `A-n` (assumed) | `open` | AI's conventional default. Test cases that depend on it are tagged with `A-n`. |
| `A-n` | `confirmed` / `corrected` | PO reviewed it. The answer is remembered and never asked again. |

A knowledge-base answer is accepted only if it cites an evidence item that was really retrieved; otherwise it is
discarded and the question falls through to asking/assuming.

## Where the PO sees this
* **Clarify gate** — only the blocking questions, then the open assumptions (optional correction), and a collapsed list
  of what the project already answered. "Skip unanswered" turns the remaining questions into labelled assumptions.
* **Jira comment** — the same short list, so the PO can reply there.
* **Story workspace → Assumptions card** — confirm or correct any assumption later, or "Confirm all" in one click.
  Correcting flags every test case tagged with that assumption (review note). Re-run *Generate test cases* to regenerate
  them; nothing already published is changed silently.
* **Review gate** — each case lists the assumptions it relies on.
* **Admin → Clarifying questions** — where answers come from, and the remembered PO decisions.

## Settings
| Variable | Default | Meaning |
|---|---|---|
| `MAX_BLOCKING_QUESTIONS` | `3` | Most questions sent to the PO per story |

## Quality gate
`evals/golden/questions_pay460.json` replays 12 questions against the synthetic fixture, using the same knowledge-base
lookup as a live run: at most 3 asked, at least 60 % answered from decisions or documents (the decided rules are on the
synthetic Confluence page `CONF-SAVED-CARDS-RULES`), every assumption has a source, no question is lost, and the
genuinely open product decisions ("what is a returning customer?", "what happens when authorization fails?") must
still reach the PO.
