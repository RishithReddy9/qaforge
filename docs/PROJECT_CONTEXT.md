# Fewer questions for the Product Owner

A thin story ("Saved cards at checkout") can make a model raise a dozen questions. Most of them are already
decided somewhere (a standard, a past story, a Confluence page). QAForge therefore never sends the model's raw
question list to the PO. Every question goes through this pipeline first:

```
raw questions (analyst) ─► already answered in this run?
                        ─► project_context.yaml   (glossary + decided facts)      → assumption, source "project_context:F-CVV-1"
                        ─► remembered PO decisions (any earlier story)             → assumption, source "decision:mem_…"
                        ─► knowledge base (Confluence / stories / bugs / API spec) → assumption, source "kb:<doc id>"
                        ─► cap: at most 3 blocking questions are asked (AC-linked first)
                        ─► everything else → labelled assumption, source "ai_default"
```

| Kind | Status | Meaning |
|---|---|---|
| `R-n` (context / decision / kb) | `resolved` | A decided fact with a source. Treated as a requirement, not asked. |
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
* **Admin → Project context** — the facts, standard checks and remembered decisions.

## `project_context.yaml`
Edit it in your editor; changes are picked up automatically. The file shipped with QAForge contains **sample** rules for
the demo PAY project — replace them with your product's real rules, because every statement is treated as decided.

```yaml
glossary:                       # used only for "what is / what qualifies / define …" questions
  guest: A customer checking out without an account.
facts:
  - id: F-CVV-1
    keywords: [[cvv, mandatory], [cvv, every]]   # a fact answers a question that contains ALL words of ANY group
    statement: CVV re-entry is mandatory on every saved-card payment, for all brands.
standard_checks:                # extra test conditions for every matching story (nothing to ask, nothing to forget)
  - applies_to_modules: [payments.checkout]
    applies_to_keywords: [card, cvv, checkout]
    checks:
      - {name: Card data is never exposed in UI, API, logs or URLs, type: security, risk: high}
```

Matching tips: plurals are ignored, `re-entry` and `reentry` are equal, the fact with the longest matching group wins, and
keep groups specific (two or three words) so a fact does not answer a different question.

`python scripts/dev.py context-draft` asks the fast model to draft glossary entries and facts from your ingested
Confluence pages into `project_context.draft.yaml`. It is never applied automatically — review every line first.

## Settings
| Variable | Default | Meaning |
|---|---|---|
| `MAX_BLOCKING_QUESTIONS` | `3` | Most questions sent to the PO per story |
| `PROJECT_CONTEXT_FILE` | `./project_context.yaml` | Use another file or a shared path |

## Quality gate
`evals/golden/questions_pay460.json` replays 12 questions: at most 3 asked, at least 60 % answered from context, every
assumption has a source, no question is lost, and the genuinely open product decisions ("what is a returning
customer?", "what happens when authorization fails?") must still reach the PO.
