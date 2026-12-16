# Prompt: QAForge slide deck (28 slides, Gen AI focus)

Copy everything below the line into your slide generator (Claude, Gamma, Copilot in PowerPoint, etc.).

---

## Instructions to the slide generator

Create a **28-slide** presentation about **QAForge**, an agentic Gen AI platform for software testers. Audience: a technical
jury and engineering leads at a Gen AI hackathon. Goal: show (1) what the product does end to end, (2) **how Generative AI is used
in every step**, and (3) why it is safe to trust: a person approves every action that changes another system.

**Style rules**
- One idea per slide. Max 5 bullets, max ~12 words per bullet. Put detail in the speaker notes.
- Visual identity: dark ink-blue/verdigris as the dominant colour (#1F4E5A-ish), one sharp ember-orange accent (#E8772E-ish) for
  highlights, warm off-white "paper" background. Fonts: Fraunces (titles), Bricolage Grotesque (body), JetBrains Mono (code/labels).
  No purple-to-blue gradients.
- Mark every Gen AI element with a small ember "GenAI" tag so the AI parts stand out on each slide.
- Use diagrams (flowcharts, layered architecture, swimlanes) instead of text walls wherever a slide says "Visual".
- Do **not** invent numbers. Where a slide mentions eval thresholds, say they are provisional targets.
- Every slide: title, bullets, a "Visual" suggestion, and speaker notes (3–5 sentences).

---

## Slide-by-slide content

### Slide 1 — Title
- **QAForge: from Jira story to tested — with AI agents and a human in control**
- Subtitle: Agentic Gen AI platform for software testers
- Tagline: "AI does the work. People approve every change."
- Visual: hero with layered gradient; flow ribbon Story → Questions → Test cases → Automation → CI → Triage.
- Notes: Introduce QAForge as a web platform for testers and QA leads that works against real Jira, Confluence, GitHub and GitHub Actions.

### Slide 2 — The problem
- Testers spend days turning vague stories into test cases
- Questions to Product Owners pile up and get ignored
- Automation lags behind; CI failures wait for someone to sort them
- Generic AI tools hallucinate, leak data and act without approval
- Visual: "before" timeline with bottlenecks marked in red.
- Notes: Frame the pain: manual analysis, slow clarification, automation debt, noisy CI, and lack of trust in AI tools.

### Slide 3 — The solution in one line
- An agentic pipeline covering the whole testing lifecycle
- Specialised AI agents for each step (GenAI)
- Human approval gates before any outside write
- Safety, security, evals and governance built in, not bolted on
- Visual: the end-to-end flow with gate icons (person) at approval points.
- Notes: Priorities, in order: Safety, Security, Evals, Governance, Reporting. Everything else is cut.

### Slide 4 — End-to-end workflow
- Jira story → clarifying questions → test cases (critic loop)
- Human review → test library → automation → pull request
- CI results → failure triage → bug / quarantine / fix
- Test evidence and reports for sign-off
- Visual: horizontal swimlane: Agents (GenAI) / Human gates / Outside systems.
- Notes: Walk the full loop once. Stress that nothing calls into QAForge: Jira and CI are polled, no webhooks.

### Slide 5 — System architecture
- Next.js 16 web app → Caddy (HTTPS) → FastAPI backend
- LangGraph workflows → 16 agents (spec + prompt + schema)
- LLM gateway · MCP gateway · RAG on Azure AI Search
- SQLite (data + workflow checkpoints), one Azure VM, Docker Compose
- Visual: layered architecture diagram: Browser / Proxy / API (middleware, workflows, agents, gateways) / External systems (GenAI Lab, Azure OpenAI, Azure AI Search, Jira, GitHub).
- Notes: Single process by design; background threads handle sync, CI polling and housekeeping.

### Slide 6 — Gen AI stack overview (GenAI)
- Models by **tier**: reasoning, code, fast, nano, judge
- Providers: TCS GenAI Lab, Azure AI Foundry; Groq/Gemini only if allowed
- Agents orchestrated with **LangGraph** (stateful, resumable)
- Tools via **Model Context Protocol (MCP)**
- Retrieval: hybrid vector + keyword search (Azure AI Search)
- Visual: stack diagram with each GenAI layer tagged.
- Notes: Agents never name a model; they ask for a tier. Models change in one governed file, models.yaml.

### Slide 7 — The agent team (GenAI)
- Requirements Analyst · Test Designer · Test Data · Critic
- Automation Engineer · Self-Healing · Failure Triage · Bug Reporter
- Ask-QA · Question Resolver · Memory · App Onboarder · Judge
- Each agent = YAML spec + prompt + typed output schema
- Visual: grid of agent cards with model tier and allowed tools.
- Notes: Least privilege: only the Bug Reporter may create Jira issues; the Analyst can only read one issue. Allowed tools are listed in each spec.

### Slide 8 — LLM gateway: one door for every model call (GenAI)
- Tier → model chain with retry and fallback
- PII and secrets redacted before any model sees text
- Structured output: JSON schema validation + one repair turn
- Response cache, token budgets per run and per agent, kill switch
- Every call metered: tokens, latency, cost, fallback reason
- Visual: pipeline diagram: request → budget check → redaction → safety screen → model chain → validation → record.
- Notes: Content-filter blocks are never retried on another provider; sensitive workspaces never leave internal providers.

### Slide 9 — RAG: grounding the AI in the team's knowledge (GenAI)
- Syncs Jira stories/bugs, Confluence pages, test library, code, OpenAPI specs
- Type-aware chunking: one chunk per story, test case, doc section, function, endpoint
- Code chunks tagged: route / validation / auth
- Hybrid search (vectors + keywords), filtered by workspace
- Retrieved text is fenced as untrusted data before prompting
- Visual: ingestion → chunk → redact → embed → index → retrieve → fenced context.
- Notes: Only changed content is re-embedded. If embeddings fail, search degrades to keywords and says so.

### Slide 10 — Workflow 1: Story → clarifying questions (GenAI)
- Analyst scores ambiguity and testability per acceptance criterion
- Finds story-vs-code mismatches from the story's own PR
- Flags injection attempts in Jira comments
- Questions pass a context-first filter before reaching the PO
- Visual: story card → analyst → list of questions with "blocking" badges.
- Notes: The analyst reads the story, related bugs, docs and the code that implements it, plus known project facts.

### Slide 11 — Context-first clarification (GenAI)
- 1 Already answered? 2 Project glossary/facts? 3 Past PO decisions?
- 4 Knowledge base (answer must cite evidence)
- 5 At most 3 blocking questions go to the PO
- Everything else becomes a labelled, sourced assumption
- PO confirms or corrects assumptions later, in one batch
- Visual: funnel from "many questions" to "≤3 asked", side bucket "assumptions with sources".
- Notes: The same question is never asked twice on any story: answers become remembered decisions.

### Slide 12 — Workflow 1: Test design with a critic loop (GenAI)
- Step A: test conditions (functional + non-functional)
- Step B: test cases via equivalence, boundary, decision table, state, past bugs
- Critic: deterministic coverage/duplicate/grounding checks + model review, max 2 loops
- Test Data agent creates synthetic datasets
- Code citations kept only if the designer was actually shown that code
- Visual: loop diagram Designer ⇄ Critic, then Test Data.
- Notes: Non-functional checks (usability, accessibility, compatibility, reliability, security) are added automatically; AI-feature stories get AI-specific checks.

### Slide 13 — Human review and the test library
- Reviewer approves, edits or rejects each case, or asks for more
- Nothing is approved by default
- Approved cases get library ids (C9001…) — QAForge is the system of record
- Tester edits are learned as team conventions (GenAI memory)
- Visual: review panel mock-up; arrow to library.
- Notes: Results come from manual runs and from CI via test markers; results older than 30 days count as not run.

### Slide 14 — Workflow 2: Automation and pull request (GenAI)
- Person picks cases and a detected framework (pytest, Playwright, Jest, Vitest)
- Automation Engineer writes tests from a deterministic "test contract"
- Static safety checks + pre-run in a network-less Docker sandbox
- Up to 2 automatic repair rounds; real bugs are not "repaired away"
- Lead approves scripts, then separately approves the pull request
- Visual: pipeline with two gate icons and "second person" label.
- Notes: Only qaforge/* branches, never workflow files, token never on disk or in argv.

### Slide 15 — Workflow 3: CI failure triage (GenAI)
- CI is polled; fresh failures are sorted automatically
- Evidence: error, logs, history, DOM before/after, code diff
- Labels: product bug · flaky · script/locator · environment · test data
- Low confidence → a person chooses
- Visual: decision tree from failure to four actions.
- Notes: Confidence threshold is configurable; wrong-but-confident answers are measured in evals.

### Slide 16 — Triage actions (GenAI + humans)
- Product bug → Bug Reporter drafts, de-duplicates → approval → Jira
- Flaky → quarantine approval (lead, second person)
- Broken locator → Self-Healing patch → approval → pull request
- Environment → one automatic rerun (the only write without approval)
- Fixed bug in Jira → linked tests rerun automatically
- Visual: four parallel lanes ending in gate icons.
- Notes: Self-healing prefers data-testid locators and verifies candidates on the live page when a browser is enabled.

### Slide 17 — Ask-QA: the team's knowledge assistant (GenAI)
- Answers only from retrieved team knowledge, with citations
- Refuses off-topic questions and injection attempts
- Citations must be sources actually shown to the model
- Answers pass the output policy (no leaks, PII redacted)
- Visual: chat mock-up with citation chips.
- Notes: Low-citation answers get capped confidence; users can rate answers, feeding online evals.

### Slide 18 — Human-in-the-loop by design
- LangGraph pauses at gates; runs can wait days and survive restarts
- Approval bound to a hash of the exact content, usable once
- Approval names the tools it allows; other workspaces can't reuse it
- Four-eyes on code gates: the starter can't approve
- Testers see "Send approval request to lead" instead of buttons
- Visual: gate sequence diagram: interrupt → decide → seal → resume.
- Notes: Approvals are enforced inside the MCP gateway, so even a compromised agent cannot write.

### Slide 19 — MCP: how agents touch the outside world
- Internal MCP client; servers for Jira/Confluence, GitHub Actions, code, optional Playwright browser
- Per-agent tool allow-lists
- Write tools require an approval id
- Workspace mapping injected by the gateway, never by the caller
- Every write audited (redacted)
- Visual: agents → gateway (policy checks) → MCP servers → systems.
- Notes: Logical tool names like jira.add_comment map to server tools; one server process serves all workspaces safely.

### Slide 20 — Safety layers (GenAI guardrails)
- Untrusted text fenced in <untrusted_data> tags
- PII/secret redaction: regex → Microsoft Presidio → Azure AI Language
- Injection detection: patterns (incl. Hindi/Hinglish) + Azure Prompt Shields
- NeMo Guardrails input/output rails in production
- Output policy: leak → refusal, content moderation; generated-code checks
- Visual: defence-in-depth onion: input → model → output → action.
- Notes: Managed safety fails closed in production. Injection detection is honest about limits: a person still approves writes.

### Slide 21 — Security
- Local accounts: scrypt passwords, TOTP MFA, recovery codes, lockout
- Sign in with Microsoft Entra ID (OIDC + PKCE, single tenant)
- httpOnly session cookies + CSRF header; sessions hashed at rest
- Workspace isolation on every request; other teams' ids return 404
- Secrets encrypted at rest; SSRF guard; TLS never disabled
- Visual: security checklist with icons.
- Notes: Entra roles map from app roles; identities linked by tenant + object id, never by email.

### Slide 22 — Evals: testing the AI that helps testers (GenAI)
- Golden sets for every agent behaviour, run on real models
- Metrics: question recall, AC coverage, grounding, triage accuracy, RAG hit@5
- DeepEval: faithfulness, relevancy, hallucination, toxicity, bias, quality rubrics
- Automation eval: generated tests must catch planted bugs
- Thresholds are provisional; missing or crashed metrics count as failures
- Visual: scorecard table PASS/FAIL with trend sparkline.
- Notes: The judge model is from a different family than the generators; DeepEval calls go through the same gateway.

### Slide 23 — Online evals and red-teaming (GenAI)
- Samples of real output scored in the background (opt-in per workspace)
- Red-team suite: guard layer must block 100%
- Model-layer attacks: indirect injection, secret extraction
- Nightly Azure AI Foundry safety evaluators + AI Red Teaming Agent
- Visual: attack categories vs blocked rate.
- Notes: Online judging never slows or fails the work it scores; only scores and short reasons are stored.

### Slide 24 — Governance
- Policy as code (policy.yaml): roles, gates, MFA, retention
- Prompts, specs, models, tools, thresholds tracked by hash
- Changes need approval; in production only after passing evals
- Hash-chained, sealed audit log with external anchor
- Release sign-off freezes the evidence pack
- Visual: change-control state diagram (baseline → pending → approved).
- Notes: Sign-off checks list blockers with fixes; production-only checks are warnings in demo mode.

### Slide 25 — Test evidence and impact analysis
- Every pull request checked automatically (read-only)
- Facts from git: changed files, dependents, co-change, hotspots
- Evidence: CI for this exact commit, P1 tests, measured coverage
- Advice, not a gate: it warns, never blocks
- Visual: impact card mock-up with evidence vs risk sections.
- Notes: No model involved here — deterministic and explainable; coverage is measured by CI, never estimated.

### Slide 26 — Observability, cost and reports
- Span tree per run: workflow → agent → LLM/tool/retrieval
- Export to Azure Application Insights and Langfuse — metadata only
- Cost = tokens × list prices; unpriced models shown as unpriced
- Reports: traceability, triage, safety, cost, governance, system card (HTML/PDF)
- Visual: metrics dashboard screenshot.
- Notes: Prompts, answers and ticket text never leave in traces.

### Slide 27 — The product experience
- My work: everything waiting for you, one button each
- Stories, Test cases, Triage Board, Impact Analyzer, Ask, Reports
- AI oversight for admins: Safety, Evals, Governance, Metrics, Operations
- Ctrl+K palette, guided tour, dark mode, mobile-friendly tables
- Visual: 3–4 app screenshots in a collage.
- Notes: Testers see plain words — no run ids, tokens or agent names.

### Slide 28 — Deployment, CI/CD and what's next
- Docker Compose on one Azure VM behind Caddy (auto HTTPS)
- Pipeline: lint, secret scan, tests → evals → Trivy scan → staging → approved production
- OIDC + Key Vault: no stored keys; automatic rollback on failed health check
- Next: calibrate eval thresholds on real-model runs, scale beyond SQLite
- Closing line: "Agentic AI you can trust: every change approved, every step measured."
- Visual: pipeline diagram ending in a checkmark.
- Notes: Summarise the three pillars (agents, human gates, measured safety) and invite questions.
