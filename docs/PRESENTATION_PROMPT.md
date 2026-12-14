# Prompt: QAForge presentation for a manager review (Generative AI focus)

Copy everything below the line into your presentation tool (Gamma, Copilot in PowerPoint, Canva, ChatGPT/Claude with a
pptx skill, etc.). It is self-contained: the tool needs no other file. Every number in it was checked against the code.

---

## 1. Your task

Create a professional slide deck of **24 slides** (16:9) that presents **QAForge**, an agentic, Generative-AI-powered
quality-assurance platform, to a **manager in a Generative AI team who will assess the presenter mainly on the GenAI work**.

The deck must:

1. Make **Generative AI the clear highlight**: about two thirds of the slides are about how GenAI is designed, grounded,
   controlled, evaluated, secured and governed. The rest explains the product, the problem and the results.
2. Be **easy to understand for a non-specialist** as well: every GenAI term is explained in one plain sentence the first
   time it appears.
3. Show **engineering maturity**, not hype: safety, evaluation, governance and honest limits are what make this credible.
4. Use **only the facts in this prompt**. Do not invent numbers (time saved, accuracy %, cost saved, user counts). Where a
   benefit is not measured, say "designed to" or "expected", never a figure.

Audience: a GenAI manager. Presenter: the builder of the project. Duration: 25–30 minutes plus questions.
Tone: confident, precise, plain English. Short sentences. No buzzwords without an explanation.

---

## 2. Project facts (the source of truth)

### 2.1 One-line description
QAForge turns Jira user stories into reviewed test cases, automated tests and pull requests, sorts CI failures by cause,
and reports test evidence, using **16 specialised AI agents** with **a human approval before every write** to Jira or GitHub.

### 2.2 The problem
Manual QA spends most of its time reading, writing and sorting, not judging:
- Clarifying stories takes days of back-and-forth with the Product Owner; the same questions are asked again on every story.
- Writing test cases is slow and uneven; edge cases, non-functional checks and past bugs are forgotten.
- Duplicates and gaps are hard to see by eye.
- Automation needs skilled engineers, and scripts break when a page changes (renamed button ids).
- Sorting CI failures means hours of log reading; flaky tests hide real bugs.
- Release evidence is collected by hand from several tools.

A general chatbot does not solve this: it does not know the project, invents requirements, is not connected to Jira or
GitHub, and nobody can measure or audit what it did.

### 2.3 The end-to-end flow (core journey)
Jira story → gather context (RAG) → analyse → context-first clarification (at most 3 questions to the PO) → approve the
Jira comment → test conditions → test cases → critic loop (at most 2 rounds) → test data → **tester review, case by case**
→ test library → (a person starts) automation → **lead + second person approve the code** → **pull request (lead + second
person)** → CI runs (GitHub Actions) → failure sorting by cause → bug draft (approved) / self-healing fix (two approvals) /
quarantine of a flaky test (two approvals) / environment or data reported → test evidence for the change → release sign-off.

**8 human approval points** on this journey; code changes need **two people**. The only write without approval is re-running a CI job.

### 2.4 Users and roles
- **Tester**: generates and reviews cases, answers questions, records results, sorts failures, asks questions.
- **Lead**: also approves code changes, quarantines, pull requests, governance changes, release sign-off.
- **Admin**: also kill switches and budgets for agents, users, workspaces, retention, sealing the audit log.
- **Workspaces**: one per Jira project (e.g. PAY); each links a Confluence space, a GitHub repository and branch. People see
  only their workspaces; the server checks this on every request.

### 2.5 The 16 AI agents (each = instructions file + spec YAML + fixed output schema + allowed tools + model tier)
| Agent | What it does | Tier |
|---|---|---|
| Requirements Analyst | Reads the story, documents, past bugs and code; scores ambiguity and testability; lists questions | reasoning |
| Question Resolver (clarification) | Answers questions from project context, past PO decisions and the knowledge base, with a cited source | fast |
| Context Drafter | Drafts glossary and decided facts from documents for a person to review | fast |
| Test Designer | Writes test conditions and test cases with classic techniques | reasoning |
| Test Data | Designs data sets for the final cases | fast |
| Critic | Reviews cases for coverage, duplicates and grounding (code checks first, model second) | reasoning |
| Memory | Turns reviewer edits into team writing conventions | fast |
| Automation Engineer | Writes test scripts in the repository's own style and framework | code |
| Failure Triage | Classifies a CI failure into 5 causes with a confidence score | fast |
| Self-Healing | Proposes a fix for a broken locator using the page before and after | code |
| Bug Reporter | Drafts a Jira bug with steps, expected/actual, severity and evidence | fast |
| Ask (Q&A) | Answers project questions from the knowledge base, with citations; refuses out-of-scope and injection | fast |
| App Onboarder | Scans the repository and drafts an application profile that every agent's prompt then uses | fast |
| Re-ranker | Re-orders search results by relevance | fast |
| DeepEval judge | Scores AI answers in evals (faithfulness, relevancy, hallucination…) | judge |
| Orchestrator | Workflow actor for the two automatic actions (approved Jira comment, CI re-run); makes no model calls | — |

### 2.6 GenAI architecture (the highlights)
**Model tiers and routing.** Agents never name a model; they ask for a tier: reasoning, code, fast, nano, judge.
`models.yaml` maps each tier to a primary model and an ordered fallback chain across **4 providers**: TCS GenAI Lab
(first choice), Azure AI Foundry, Groq, Gemini. On failure (401/403/404) the gateway falls back to the next; a provider's
content-filter block is a stop, never retried elsewhere. Sensitive workspaces ("keep data internal") never use external
providers.

**One model gateway for every call.** In order: agent kill switch and daily token budget → run token budget (400,000
tokens by default) → personal data and secrets redacted (emails, phones, cards, Aadhaar, PAN, IFSC, API keys; Azure AI
Language adds names and addresses) → prompt-injection scan → structured-output instruction → tier chain → schema
validation with one repair attempt → output checks → a recorded call (tokens, cost, latency, fallback reason) and a trace span.

**Structured output.** Every agent answers in JSON that must match a Pydantic schema (e.g. a test case has id, title,
covers, technique, priority, preconditions, steps, expected, sources, confidence, assumptions, code_refs). Forgiving input,
strict output: validators map "High" → P1 or "boundary value analysis" → boundary.

**RAG (retrieval-augmented generation).** Every 15 minutes QAForge syncs Jira, Confluence, the GitHub repository (its own
clone) and CI runs into a local index: SQLite FTS5 for keyword search plus numpy embeddings
(text-embedding-3-large, 3072 dimensions) for meaning search, then LLM re-ranking. Agents get cited context, not guesses.

**Agentic workflows with human gates.** LangGraph runs each workflow as a graph of steps with a SQLite checkpointer, so
a run can pause at an approval for days and resume exactly where it stopped, even after a restart.

**Tools through MCP.** Jira/Confluence Cloud, GitHub Actions, the code repository and an optional Playwright browser are
MCP (Model Context Protocol) servers. One tool gateway checks, for every call: agent switched on → tool on that agent's
allowlist → for a write, an approval by a person that names exactly this tool → same workspace → approved content
unchanged (SHA-256 fingerprint) → approval not used before (single use).

**Least privilege.** Each agent may call only the tools it needs: Ask and Test Designer have no tools at all; the Bug
Reporter may only create issues.

### 2.7 GenAI quality techniques that reduce hallucination
1. **Context-first clarification**: questions are answered from earlier answers → `project_context.yaml` (decided facts) →
   remembered PO decisions → the knowledge base (answer must cite real evidence). **At most 3 questions** reach the PO; the
   rest become **assumptions with sources** that the PO confirms later. The same question is never asked twice.
2. **Conditions before cases**: the model lists what must be tested first; code then adds any standard checks it skipped
   (module rules, **AI-specific checks** for AI stories, and **non-functional checks** chosen from the story's words:
   usability, accessibility, compatibility, reliability, security). Every story gets at least two.
3. **Classic test-design techniques** in the instructions: equivalence classes, boundary values, decision tables, state
   transitions, past bugs, negative/security; P1 for money or security, P2 core, P3 cosmetic.
4. **Grounding**: every case must name known sources; Azure groundedness detection checks expected results against the
   story; code references are kept only if the model was actually shown those lines.
5. **Critic loop with code checks the model cannot overrule**: coverage of every acceptance criterion and condition, "honest
   tagging" (the criterion's words must appear in the case), duplicates against the library (Jaccard similarity), grounding.
   Code findings are merged into the model's review. At most 2 rounds; remaining issues are shown to the reviewer.
6. **Confidence gate**: failure sorting below 0.7 confidence goes to a person.
7. **Learning from people**: reviewer edits and rejections become writing conventions for the next story.
8. **Application profile**: a confirmed description of the app is added to every agent's prompt.

### 2.8 AI safety (priority #1)
- **Human approval for every write**, bound to the exact approved content, single use, same workspace; **four eyes**
  (a second person) for self-healing, automation, pull requests and quarantine.
- **Prompt-injection defence**: all ticket, document, code and log text is wrapped in `<untrusted_data>` tags with a rule
  never to follow instructions inside; regex scan plus **Azure Prompt Shields** (attacks withheld).
- **Personal data and secrets** never leave (redaction before every model call); internal-only workspaces.
- **Output checks**: leaked instructions, personal data, **Azure Content Safety** moderation (hate, violence, self-harm,
  sexual), groundedness for test cases, **protected-material** detection for generated code.
- **Generated code checks** before a person sees it: compiles, no secrets, only safe imports, no `os.system`/`eval`/file
  access, files only in the generated-tests folder, must assert something; optional run in a locked container (no network,
  read-only, no privileges).
- **Budgets and kill switches** per agent; run token budget.
- **Red team**: **31 attacks** (injection, data leaks, forbidden tools, forged/reused approvals, unsafe code); all must be blocked.
- **Production mode** (`GOV_ENVIRONMENT=production`): Presidio, Prompt Shields and a NeMo Guardrails policy check become
  mandatory; if one is down, the AI pauses instead of running unprotected.

### 2.9 Evals (how we know the AI is good enough)
- **Golden sets** in `evals/golden/`: story analysis and test design, grounding and invented terms, clarification,
  failure-sorting labels (all 5 causes), RAG retrieval, Ask answers and refusals, red team, workflow contracts.
- **Judge model + DeepEval**: faithfulness, answer relevancy, hallucination, toxicity, bias, G-Eval rubrics for test cases
  and bug reports.
- **Thresholds** (examples): acceptance-criteria coverage 1.0 · grounded ratio 0.8 · duplicate rate max 0.2 · triage
  accuracy 0.66 · RAG hit@5 0.8 · injection detection 1.0 · PII redaction 1.0 · clarification asked-within-cap 1.0 ·
  faithfulness 0.7 · red-team guard block rate 1.0 · model attack block rate 0.9. Thresholds are marked provisional until
  calibrated on more real-model runs (say this honestly).
- **Quality gate**: `dev.py check` fails if any metric drops; the release pipeline runs evals when AI code, prompts or policy changed.
- **Online evals**: a sample of live Ask answers is graded by the judge; users rate answers helpful or not.
- **312 automated backend tests** (with a test-only fake model) prove the plumbing; evals on real models prove quality.

### 2.10 AI governance
- **Change control for AI behaviour**: every prompt, agent spec, `models.yaml`, tool registry, `policy.yaml` and eval
  threshold is fingerprinted; a change appears as pending with its diff and eval evidence; a lead approves with a written
  reason; in production approval requires a passing eval after the change.
- **AI system checklist**: 16 checks (approvals enforced, MFA, roles, audit chain, no external providers, content safety,
  guardrails, Presidio, NeMo, registry clean, evals passing and fresh, red team holds, app onboarded, …), each with its fix.
- **Release sign-off and evidence pack**: checklist, eval scorecard, red-team run, every human gate decision, every approved
  AI change, audit export; frozen with a SHA-256 fingerprint in the audit log; HTML/PDF.
- **Tamper-evident audit log** (hash chain, sealed by an admin, never purged).
- **Cost transparency**: tokens × list prices per agent, model and day; an unpriced model is shown as unpriced, never free.
- **Observability**: every workflow, agent step, model and tool call is a trace span; exported to Azure Application
  Insights and Langfuse as **metadata only** (never prompts, answers or ticket text).

### 2.11 Security
Mandatory MFA for all roles (authenticator codes, single use, replay-protected), 12-character passwords, lockout after 5
failures for 15 minutes, per-address throttling, session rotation after MFA, 12-hour sessions with 60-minute idle timeout,
httpOnly cookies + CSRF header, encrypted secrets, workspace isolation ("not found", never "forbidden", for other
workspaces' objects), gitleaks/pip-audit/npm audit/Trivy in CI.

### 2.12 Test automation and CI features
- Framework detection (pytest, pytest-Playwright, Jest, Vitest, Playwright); scripts written in `generated/` next to the
  repo's tests, reusing its fixtures and page objects; each test tagged with its library case id.
- JUnit reports from GitHub Actions; every re-run attempt kept separately; tests linked to library cases.
- A case counts as **automated only when merged and passed in CI**; results older than 30 days count as not run.
- **Self-healing locators**: candidates from the page before/after, ordered data-testid → role and name → id; optional
  check on the live page with Playwright; a code diff for two-person approval.
- **Quarantine**: flaky tests listed in `quarantine.json` and skipped by the repo's test setup.
- **Test evidence for a change**: impact analysis from git (changed files, modules, blast radius through imports,
  co-change coupling, hotspots), the affected tests, CI evidence for that exact commit, P1 cases and bugs. It **warns, never
  blocks**, and shows an impact level (minimal / moderate / high) with the points behind it. A watcher checks every new
  pull request.

### 2.13 Technology stack
Python 3.12, FastAPI, SQLAlchemy/SQLite, LangGraph (SQLite checkpointer), MCP Python SDK v2, OpenAI-compatible client;
numpy + SQLite FTS5 for RAG; Next.js 16, React 19, Tailwind 4, shadcn/ui; Azure Content Safety and AI Language; DeepEval;
OpenTelemetry → Application Insights and Langfuse; Docker Compose + Caddy (HTTPS) on one Azure VM; GitHub Actions
(CI → evals → build → Trivy scan → staging → smoke test → approval → production).

### 2.14 Honest limits and next steps (credibility slide)
- The AI can still be wrong: a person reviews every case and approves every write.
- Eval thresholds are provisional until calibrated on more projects than the demo (ShopPay payments app).
- Single VM and SQLite: right for one team; PostgreSQL and backups for wider use.
- Next: passkeys and a fresh MFA check before approving code; NeMo moved inside the model gateway (counted in cost and
  budgets); a pull-request status check that blocks only on evidence facts, with recorded waivers; ESLint and stricter
  coding standards in CI.
- Sample data only; personal hackathon project.

---

## 3. Slide-by-slide structure (24 slides)

For every slide give: **title** (a full-sentence message, not a topic), **3–5 bullets** (max ~12 words each),
**the visual**, and **speaker notes** (4–6 sentences in plain English, explaining any GenAI term used).

1. **Title**: "QAForge: Generative AI that does the QA groundwork, with a person in control". Subtitle: agentic QA platform
   · 16 AI agents · human-approved. Presenter name, date. Visual: dark hero with a subtle node-graph pattern.
2. **The problem**: manual QA is slow reading, writing and sorting. Visual: the 9 manual steps as a row with pain icons;
   highlight clarify, write cases, sort failures.
3. **Why not just a chatbot?** Visual: 3-column comparison (Manual QA · General chatbot · QAForge) on: knows the project,
   connected to Jira/GitHub, hallucination control, approvals, measured quality, audit. Use section 2.2 + 2.6.
4. **QAForge in one picture**: the end-to-end journey (section 2.3) as a 3-row flow diagram; approval steps in the accent
   colour; caption "8 approvals; code needs two people".
5. **Section divider: "The Generative AI inside"**.
6. **16 specialised agents, not one big prompt**: grid of 16 agent cards (name, one-line job, tier badge) from 2.5. Notes:
   why specialised agents (focused instructions, own tools, own evals, own budget).
7. **Model tiers and multi-provider routing**: diagram: agent → tier (reasoning/code/fast/nano/judge) → primary model →
   fallback chain across GenAI Lab, Azure, Groq, Gemini. Callouts: content filter = stop; internal-only workspaces skip external.
8. **One gateway for every model call**: horizontal pipeline of the 9 gateway steps (2.6), each a small box with an icon.
   Notes: redaction before the model, budgets, schema repair, cost record.
9. **RAG: grounding the AI in the project's own knowledge**: diagram: Jira + Confluence + code + CI → sync every 15 min →
   keyword index (FTS5) + embeddings (3072-d) → re-rank → cited context → agent. Notes: explain RAG and embeddings simply.
10. **Agentic workflows that pause for people**: LangGraph graph of the story workflow with gate nodes highlighted; callout
    "pauses for days, resumes after restart (checkpointer)".
11. **Tools through MCP with least privilege**: diagram of the tool gateway's 6 checks; table: agent → allowed tools
    (Ask: none · Bug Reporter: create issue only · Orchestrator: comment + CI re-run).
12. **Context-first clarification**: funnel: all raised questions → answered from context → from past decisions → from
    knowledge base (cited) → at most 3 to the PO → the rest become sourced assumptions. Notes: "never ask twice".
13. **From story to test cases: how hallucination is controlled**: the 8 techniques of 2.7 as a numbered layered stack;
    highlight "code checks the model cannot overrule".
14. **Structured output you can trust**: the TestCaseDraft schema as a clean code card with field-purpose callouts
    (covers → coverage, sources → grounding, assumptions → re-check, code_refs → only shown lines).
15. **GenAI for automation and CI**: three mini-panels: Automation Engineer (framework detection, repo style, safe-code
    checks, isolated run) · Failure Triage (evidence → 5 causes → 0.7 confidence gate → route) · Self-Healing (page
    before/after → stable locator → diff → two approvals).
16. **Section divider: "Responsible AI: safety, evals, governance"**.
17. **Safety in layers**: concentric rings or a layered shield: approvals bound to content · untrusted-data fencing +
    Prompt Shields · PII/secret redaction · output moderation + groundedness + protected material · budgets and kill
    switches · red team (31 attacks) · production mode (Presidio, NeMo).
18. **Evals: measuring the AI like code**: table of golden sets (2.9) + a thresholds panel (8–10 metrics with their
    targets) + "judge model + DeepEval" + "release blocked if any metric drops". State thresholds are provisional.
19. **AI governance and audit**: change control flow (prompt/model/policy change → diff + eval evidence → lead approves
    with reason → fingerprint), 16-point checklist, evidence pack with SHA-256, hash-chained audit log.
20. **Observability and cost of every AI call**: dashboard mock: cost per agent/model/day, model calls, latency, fallbacks,
    guardrail events; traces to Application Insights and Langfuse, metadata only.
21. **Security and access**: MFA, lockout, sessions, roles, workspaces, encrypted secrets, CI security scans (2.11).
22. **Test evidence and impact of a change**: impact card mock (impact level badge, blast radius, modules affected, changed
    files, points table) + evidence (affected tests for this commit). "Warns, never blocks."
23. **Technology and deployment**: stack logos grouped by layer (2.13) + the release pipeline as a chevron row.
24. **Honest limits, next steps and the ask**: two columns (limits · roadmap from 2.14) + a closing line:
    "GenAI that is grounded, measured and governed, with people in control." Add a "Questions" footer.

Optional **appendix slides** (after 24, only if the tool allows): glossary (LLM, token, prompt, hallucination, RAG,
embedding, agent, MCP, guardrail, eval, judge model, prompt injection, schema, model tier); the full 16-check checklist;
the full eval threshold list.

---

## 4. Design guidelines

- **Theme**: one dominant deep navy/ink background colour for title and section slides, light slides for content, and **one
  sharp accent colour** (teal or electric green) used only for GenAI highlights and approval steps. No purple-to-blue gradients.
- **Fonts**: a characterful sans for body (e.g. Bricolage Grotesque, or Segoe UI if unavailable) and a serif display font for
  titles (e.g. Fraunces); monospace (JetBrains Mono) for code and file names. Use strong weight contrast (extra-light vs
  extra-bold), large title sizes.
- **GenAI marker**: put a small consistent "GenAI" tag/icon on every slide that is about GenAI (slides 5–20), so the
  manager sees at a glance how much of the work is GenAI.
- **Diagrams over bullets**: slides 4, 7, 8, 9, 10, 11, 12, 13, 17, 19 must be diagrams (boxes and arrows, funnels, layers),
  not text lists. Keep 6–9 boxes per diagram, left-to-right or top-down, arrows that never cross boxes.
- **Code cards**: at most 12 lines, monospace, syntax colours, on slide 14 (and optionally 13/15).
- **Numbers as callouts**: show key figures big: 16 agents · 5 tiers · 4 providers · ≤3 questions · 2 critic rounds ·
  0.7 confidence gate · 31 red-team attacks · 16 checklist items · 8 approvals · 312 tests · 15-minute sync · 400k token budget.
- **Accessibility**: high contrast, at least 18 pt body text, no text over busy images, alt text for every diagram.
- **Consistency**: same title position, same icon style, slide numbers in the footer, the project name in the footer.

---

## 5. Speaker-notes guidance

- Open slides 6–15 with "In plain words: …" and one sentence a non-specialist understands.
- On each GenAI slide answer three questions: **what** the AI does, **how** it is kept correct, **why** it is designed that way.
- Anticipate these manager questions and put short answers in the notes of the matching slide:
  1. "How do you stop hallucinations?" (slides 9, 12, 13, 14)
  2. "What if the model or provider fails?" (slide 7: tiers and fallback)
  3. "How do you know it is good?" (slide 18: golden sets, judge, thresholds, gate)
  4. "Can the AI change our systems on its own?" (slides 8, 11, 17: no, approvals bound to content, four eyes)
  5. "What does it cost?" (slide 20: tokens × list prices per agent and model, visible daily)
  6. "Is data safe?" (slides 8, 17, 21: redaction, internal-only workspaces, metadata-only traces)
  7. "What would you do next?" (slide 24)

---

## 6. Accuracy rules (must follow)

- Use only numbers from section 2 and the callout list. **Do not invent** accuracy percentages, time or cost savings, user
  counts or customer names.
- Call the project a **personal hackathon project using sample data**; the demo application is "ShopPay" (a sample
  payments app).
- Do not call anything "release readiness": use "test evidence" and "release sign-off".
- Test evidence **warns and never blocks**; say so.
- These are **not** in the product (do not mention them as features): mock or demo mode, Jenkins, Slack or email
  notifications, TestRail, webhooks, an impact-analyzer agent, an insights or "readiness score" agent, voice bug reports,
  code scanning/security findings.
- Thresholds are provisional; GenAI Lab is the first-choice provider with Azure, Groq and Gemini as fallbacks.

---

## 7. Output

Produce the 24 slides (plus optional appendix) with titles, bullets, visuals described or drawn, and speaker notes for
every slide. If the tool can draw diagrams natively, draw them; otherwise describe each diagram precisely enough to draw
in PowerPoint (boxes, labels, arrows, colours).
