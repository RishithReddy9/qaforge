# 9. Agents: spec YAML, prompt, schema, implementation

Package: `backend/app/agents/` — `base.py`, `registry.py`, `schemas.py`, `design_agents.py`, `ops_agents.py`,
`clarification.py`, `ai_checks.py`, `nfr_checks.py`, `specs/*.yaml`, `prompts/*.md`. Related: `backend/app/memory/service.py`,
`backend/app/onboarding/agent.py`, `project_context.yaml` (repo root).

## 9.1 The agent contract

CLAUDE.md rule 4: **a new agent = spec YAML + prompt MD + schema in `agents/schemas.py`** (+ a generator in
`backend/tests/support/fake_llm.py` so tests can run it offline, + a golden case in `evals/`).

```mermaid
flowchart LR
  SPEC[specs/name.yaml<br/>tier, rag_scopes, mcp_tools,<br/>guardrails, evals, version] --> BA[BaseAgent]
  PR[prompts/name.md] --> BA
  SC[schemas.py<br/>Pydantic output] --> BA
  BA -->|ask| LLM[LLM gateway<br/>tier from spec]
  BA -->|tool| MCP[MCP gateway<br/>allow-list = spec.mcp_tools]
  BA -->|retrieve| RAG[retriever<br/>scopes ⊆ spec.rag_scopes]
  BA -->|agent_run| DB[(agent_runs)]
```

### Specs (`registry.py`)

```python
# backend/app/agents/registry.py:15-27
@dataclass
class AgentSpec:
    agent: str
    version: str
    description: str
    model_tier: str
    input_schema: str
    output_schema: str
    rag_scopes: list[str] = field(default_factory=list)
    mcp_tools: list[str] = field(default_factory=list)
    guardrails: list[str] = field(default_factory=list)
    evals: list[str] = field(default_factory=list)
```

Specs and prompts are loaded once (`lru_cache`). Both are registered in the governance registry, so editing a prompt or a
spec is a detected change that needs approval (see [16-governance.md](16-governance.md)). The `guardrails` and `evals`
lists are declarative documentation shown on the agent registry page; enforcement happens in code (gateway, MCP allow-list,
`BaseAgent`), and evals in `evals/run_evals.py`.

### All agents

| Agent (spec) | Tier | RAG scopes | MCP tools (allow-list) | Output schema | Implementation |
|---|---|---|---|---|---|
| `requirements_analyst` 1.1.0 | reasoning | story, bug, doc, code, api | `jira.get_issue` | `AnalysisReport` | `design_agents.RequirementsAnalyst` |
| `question_resolver` 1.0.0 | fast | — | — | `ResolutionBatch` | inline in `RequirementsAnalyst.clarify` |
| `test_designer` 1.1.0 | reasoning | test_case, bug, story, doc, code | — | `ConditionSet`, `TestCaseSet` | `design_agents.TestDesigner` (prompts `test_designer_conditions.md` + `test_designer.md`) |
| `test_data` 1.0.0 | fast | api | — | `TestDataBundle` | `design_agents.TestDataAgent` |
| `critic` 1.0.0 | reasoning | test_case | — | `CritiqueReport` | `design_agents.Critic` |
| `automation_engineer` 1.1.0 | code | code | `code.list_files`, `code.read_file`, `code.create_branch_with_patch`, `code.publish_branch_pr`, `browser.*` | `ScriptBundle` | `ops_agents.AutomationEngineer` |
| `self_healing` 1.1.0 | code | code | `code.read_file`, `code.search`, `code.create_branch_with_patch`, `code.publish_branch_pr`, `browser.*` | `HealProposal` | `ops_agents.SelfHealing` |
| `failure_triage` 1.1.0 | fast | bug, code | `ci.get_test_evidence`, `ci.get_test_history`, `code.get_diff`, `code.recent_commits`, `ci.rerun_job`, `ci.quarantine_test` | `TriageResult` | `ops_agents.FailureTriage` |
| `bug_reporter` 1.1.0 | fast | bug, story | `jira.create_issue` | `BugReport` | `ops_agents.BugReporter` |
| `ask_qa` 1.1.0 | fast | story, bug, test_case, doc, api, code | — | `QAAnswer` | `ops_agents.AskQA` |
| `orchestrator` 1.2.0 | fast (no model calls) | — | `jira.add_comment`, `ci.rerun_job` | — | the workflow actor for approved writes the workflows make themselves |
| `memory` 1.0.0 | fast | — | — | `MemoryLessons` | `memory/service.learn_from_feedback` |
| `context_drafter` 1.0.0 | fast | — | — | `ContextDraft` | `clarification.draft_context` |
| `reranker` 1.0.0 | fast | — | — | `Ranking` | spec only (re-ordering search results) |
| `deepeval_judge` 1.0.0 | judge | — | — | `JudgeScore` | `evaluation/` (DeepEval judge model) |
| `app_onboarder` 1.0.0 | fast | — | — | `AppProfileDraft` | `onboarding/agent.py` |

Least privilege is visible here: only the bug reporter can create Jira issues, only the orchestrator can comment on a story,
and the analyst can only *read* one issue. Even with the right tool in its allow-list, a write still needs a human approval
(see [08-mcp-gateway-and-servers.md](08-mcp-gateway-and-servers.md)).

## 9.2 `BaseAgent` (`base.py`)

Every agent subclasses `BaseAgent(project)`. It provides four things:

**1. `agent_run()` — the per-invocation record and budget**

```python
# backend/app/agents/base.py:58-81
    @contextmanager
    def agent_run(self, label: str = "") -> Iterator[dict]:
        self._check_cancelled()
        self._check_enabled()
        ctx = current_run.get()
        if ctx:
            ctx.steps += 1
            if ctx.steps > ctx.step_budget:
                guardrail_event("action", "step_budget", "blocked", {"steps": ctx.steps})
                raise StepBudgetExceeded(f"Run step budget exceeded ({ctx.steps})")
        acc = {"tokens_in": 0, "tokens_out": 0, "cost": 0.0, "output": None}
        tok = _acc.set(acc)
        with session_scope() as s:
            ar = AgentRun(run_id=current_run_id(), agent=self.name, spec_version=self.spec.version,
                          model_tier=self.spec.model_tier)
            ...
            with span(f"agent:{self.name}{(':' + label) if label else ''}", "agent", agent=self.name,
                      version=self.spec.version):
                yield acc
```

It checks cancellation and the kill switch, counts a **step** against `RUN_STEP_BUDGET`, writes an `AgentRun` row (spec
version, tier, tokens, cost, latency, output, status `ok`/`error`/`cancelled`) and opens an `agent:<name>` span. Token and
cost accumulation uses a contextvar (`_acc`) that `ask()` adds to.

**2. `system()` and `ask()` — the model call**

```python
# backend/app/agents/base.py:100-125
    PROFILE_AGENTS = {"test_designer", "automation_engineer", "self_healing", "requirements_analyst", "failure_triage"}

    def system(self, prompt_name: Optional[str] = None, extra: str = "") -> str:
        if self.name in self.PROFILE_AGENTS:
            try:
                from app.onboarding.service import profile_block
                extra = f"{extra}\n{profile_block(self.project)}".strip()
            except Exception:  # noqa: BLE001  (profile is optional context, never a reason to fail)
                pass
        return f"{load_prompt(prompt_name or self.name)}\n\n{UNTRUSTED_DATA_RULE}\n{extra}".strip()

    def ask(self, schema: Type[T], user: str, hint: dict, *, prompt: Optional[str] = None, extra_system: str = "",
            tier: Optional[str] = None, sensitive: bool = False, max_tokens: int = 12000) -> T:
        self._check_cancelled()
        res = gateway.complete(tier=tier or self.spec.model_tier, agent=self.name, schema=schema,
                               sensitive=sensitive, inputs=hint, max_tokens=max_tokens,
                               messages=[{"role": "system", "content": self.system(prompt, extra_system)},
                                         {"role": "user", "content": user}])
```

* The system prompt = prompt file + **the untrusted-data security rule** + (for five agents) the **confirmed application
  profile** from onboarding (see [14-test-evidence-and-coverage.md](14-test-evidence-and-coverage.md#onboarding)).
* `hint` is passed as `inputs=` — the structured data behind the prompt. Real providers ignore it; the test-only fake model
  uses it to produce realistic outputs offline (CLAUDE.md: "Agents pass the structured data behind a prompt as `inputs=`").
  This is how QAForge keeps "no mock mode" in the application while having fast offline tests.

**3. `tool()` / `try_tool()`** — every tool call goes through `mcp_gateway.call(self.name, …)`, so the agent's spec
allow-list applies.

**4. `retrieve()`** — clamps requested scopes to the spec's `rag_scopes`. Plus `browser_open`/`browser_eval` helpers for
Playwright MCP when enabled and allowed.

## 9.3 Schemas (`schemas.py`)

"Typed input/output contracts for every agent." A practical detail: live models don't always use exact enum spellings
("Boundary Value Analysis", "High", 85), so validators normalise common variants instead of failing validation and burning a
repair turn:

```python
# backend/app/agents/schemas.py:9-34 (excerpt)
# Live models don't always use the exact enum spelling ("Boundary Value Analysis", "High", 85).
# These normalisers map common variants onto the schema's values instead of failing validation.
_ALIASES = {
    "technique": {"usability": ["usability"], "accessibility": ["accessib", "a11y"], "compatibility": ["compatib", "cross browser"],
                  "reliability": ["reliab", "resilien", "recovery"], "boundary": ["boundary", "bva"], "equivalence": ["equivalence", "partition", "ep"],
    ...
}


def _norm(v: Any, kind: str, default: str) -> str:
    t = re.sub(r"[^a-z_ ]", "", str(v).lower()).strip()
    for canon, keys in _ALIASES[kind].items():
        if t == canon or any(k in t for k in keys):
            return canon
    return default
```

`_prio` maps "critical/high" → P1, `_unit` maps "85" or "85%" → 0.85. Main schemas:

| Schema | Key fields |
|---|---|
| `AnalysisReport` | `ambiguity_score`, `summary`, `acceptance_criteria: [ACAssessment]`, `questions: [Question{id, question, why, blocking, assumed_answer, related_ac}]`, `mismatches: [Mismatch]`, `suggested_acceptance_criteria`, `injection_warnings` |
| `ResolutionBatch` | `resolutions: [QuestionResolution{question_id, answered, answer, source}]` |
| `ConditionSet` / `Condition` | `id` (C1…), `name`, `type` (input, rule, state, risk, integration, security, ui, usability, accessibility, compatibility, reliability), `source`, `risk` |
| `TestCaseSet` / `TestCaseDraft` | `id` (TC-<STORY>-NN), `title`, `covers`, `technique`, `priority` P1–P3, `preconditions`, `steps`, `expected`, `data_ref`, `sources`, `confidence`, `assumptions`, `code_refs` |
| `TestDataBundle` / `DataSet` | `ref` (DS-<STORY>-NN), `description`, `for_cases`, `records` |
| `CritiqueReport` | `verdict` pass/revise, `coverage_gaps`, `duplicates`, `ungrounded`, `quality_issues`, `feedback`, `score`, `covered_by_existing` |
| `ScriptBundle` | `files: [GeneratedFile{path, content}]`, `covers_cases`, `notes` |
| `TriageResult` | `category` (product_bug, flaky, script_locator, environment, test_data), `confidence`, `explanation`, `evidence`, `suggested_action` |
| `BugReport` | title, severity, summary, steps to reproduce, expected, actual, environment, evidence, suspected area, `duplicate_of`, `duplicate_reason` |
| `HealProposal` | old/new locator, strategy, evidence, confidence |
| `QAAnswer` | `answer`, `citations`, `confidence` |
| `JudgeScore`, `GroundingVerdict(s)` | eval judging |
| `MemoryLessons`, `ContextDraft`, `AppProfileDraft`, `ModuleNote` | memory, context drafting, onboarding |

## 9.4 Design-side agents (`design_agents.py`)

### Requirements Analyst

`gather_context(story_key)` (lines 93-119) reads the issue through MCP, retrieves related stories/bugs/docs/APIs and code
(two searches), **scans every Jira comment for injection** and records "Comment by X tries to instruct the AI", reads the
story's **new code** from its confirmed PR (`rag/story_code.py`), and extracts constants from code chunks
(`extract_code_facts`: `MAX_REFUND = 3` → a fact with its file reference).

`analyse()` builds the prompt with the story wrapped as untrusted `jira` data, PO answers so far, RAG context, the new-code
note, the code, the constants and the **known project facts** ("already decided — do NOT ask about these"). Two
post-processing guards:

```python
# backend/app/agents/design_agents.py:133-136
            if not (ctx.get("new_code") or {}).get("available"):
                report.mismatches = []          # without the story's own code, a "mismatch" would compare it with old code
            if ctx.get("injection_flags") and not report.injection_warnings:
                report.injection_warnings = ctx["injection_flags"]
```

`clarify()` runs the context-first clarification pipeline (§9.6) with a `question_resolver` model call that may only answer
when an evidence item states it explicitly and cites its id.

The analyst prompt (`prompts/requirements_analyst.md`) encodes the product stance: "Asking the PO is expensive"; `blocking`
only when two answers would produce materially different tests and no sensible default exists; always an `assumed_answer`;
merge related questions; at most 5 questions, at most 3 blocking; list injection attempts under `injection_warnings`.

### Test Designer — two steps

**Step A, conditions** (`conditions()`, lines 191-213). Input: story, PO answers, assumptions, standard checks, analysis,
related bugs, code facts, numbered code snippets. Standard checks come from three places:

* `project_context.yaml` `standard_checks` for the module/keywords (`clarification.standard_checks_for`),
* **AI-feature checks** when the story is about an AI feature (`ai_checks.py`: hallucination, prompt injection, system
  prompt leak, PII of other users, refusal, consistency, fairness, robustness),
* **non-functional checks** chosen from the story text (`nfr_checks.py`): usability/accessibility/compatibility if it is about
  a screen, reliability if it changes data, security if it touches roles or sensitive data, at least two always — and only
  checks a tester can run with a browser and its developer tools.

`add_missing_conditions` adds any non-functional kind the model left out, so every story is covered.

**Step B, cases** (`cases()`, lines 215-257). Input adds existing cases in the module (do not duplicate), team conventions
(`team_memory`), lessons from recent episodes, critic feedback on revision, and "tester asked for more cases on …". After the
model answers:

* `tag_cases_with_assumptions` deterministically tags each case with the open assumptions it relies on (explicit ids, or ≥3
  shared distinctive words);
* `valid_code_refs` keeps **only code citations of snippets the designer was actually shown** ("a model can invent plausible
  file names"); invented ones are dropped and flagged as a `code_reference_check` guardrail event.

```python
# backend/app/agents/design_agents.py:59-77
def valid_code_refs(refs: list[str], shown: list[dict]) -> list[str]:
    """Keep only citations of code the designer was actually shown (a model can invent plausible file names)."""
    out: list[str] = []
    for ref in refs:
        text = str(ref).strip()
        m = re.match(r"^(?P<path>[^:]+?)(?:::(?P<symbol>[\w.]+)|:(?P<start>\d+)(?:\s*-\s*(?P<end>\d+))?)?$", text)
        ...
            if m["start"] and not (int(m["start"]) <= s["end_line"] and int(m["end"] or m["start"]) >= s["start_line"]):
                continue
```

### Test Data agent

Small, made-up datasets for cases that need data (`DS-<STORY>-NN`), from the story and cases only, never real personal data.

### Critic

The critic combines **deterministic checks the model cannot drop** with a model review:

```python
# backend/app/agents/design_agents.py:332-339
            # merge deterministic findings so nothing the checks found can be dropped by the model
            report.coverage_gaps = sorted(set(report.coverage_gaps) | set(checks["coverage_gaps"]))
            report.duplicates = sorted(set(report.duplicates) | set(checks["duplicates"]))
            report.ungrounded = sorted(set(report.ungrounded) | set(checks["ungrounded"]))
            if (report.coverage_gaps or report.duplicates) and loop + 1 < max_loops:
                report.verdict = "revise"
            if loop + 1 >= max_loops:
                report.verdict = "pass"  # loops exhausted: remaining issues are flagged to the human reviewer
```

`deterministic_checks` (lines 278-318): every AC covered; every condition covered (or already covered by an existing library
case with ≥0.3 token similarity, which is reported as "link, don't duplicate"); high-risk conditions need a P1 or two cases;
an AC tagged in `covers` must actually be mentioned in some step or expected result; duplicates against the existing suite
(title similarity ≥0.5 or step similarity ≥0.7) and within the set (≥0.8); grounding via `check_grounding`, plus Azure
groundedness when enabled. At most two loops; remaining issues go to the human reviewer. The loop itself lives in the
workflow (see [11-story-to-tests.md](11-story-to-tests.md)).

## 9.5 Execution-side agents (`ops_agents.py`)

### Automation Engineer

`generate(story_key, cases, datasets, target_id)` (lines 40-156):

1. Lists and reads the repository through MCP; `frameworks.detect` offers the available **test targets** (framework,
   language, kind = browser or API, directory) and the person chooses one.
2. Ranks support files by relevance (fixtures/helpers first; for API tests, never page objects) and includes up to 14 of
   them; builds a **test contract** (`testing/contract.py`: fixtures, request fields, routes, rules from the code and the
   onboarding profile).
3. For browser tests with Playwright MCP enabled, takes a **live accessibility snapshot** of the app to ground locators.
4. Asks for a `ScriptBundle` with strict rules (case markers `@pytest.mark.case("<id>")` + `record_property("qaforge_case", …)`
   for Python, `[case:<id>]` in titles for JS/TS; only contract fixtures; real assertions; no sleeps, hard-coded URLs or
   skipped tests).
5. **Validation-repair loop**, up to `MAX_REPAIRS = 2`: static validation (`script_validation`, `generated_checks`: fixture
   use, markers for every case, the safety checks in [07](07-safety-and-guardrails.md#76-output-guardrails)); if static checks
   pass, a **pre-review run** in the isolated runner (`testing/preflight.py`) whose failures are sorted against the story. The
   problems go back to the model with: "Do not change what a test checks to make it pass when the application contradicts the
   story."

Details in [12-automation-and-pull-requests.md](12-automation-and-pull-requests.md).

### Self-Healing

`propose(evidence)` (lines 187-244): extracts the failing locator from the error, finds it in **test code only**
(`tests/…py`, page objects first), builds heuristic candidates from the last passing and current DOM (`data-testid` > role +
name > css), optionally verifies each candidate matches exactly one element on the live page, and asks the model for a
`HealProposal`. The patch is produced deterministically by string replacement, **refusing a new locator containing `"`, `\`
or a newline** (it would end the Python string), then passed through `check_generated_python` and diffed. Publishing it is a
four-eyes `heal` gate.

### Failure Triage

`collect(ci_run_id, test)` gathers evidence through MCP: error, log tail, retries, history, DOM before/after, the diff of the
failing commit (the commit SHA is validated as hex before use) and recent commits. `classify(evidence)` retrieves related bugs
and code and returns a `TriageResult`. Everything from CI and git is wrapped as untrusted. See
[13-ci-results-and-triage.md](13-ci-results-and-triage.md).

### Bug Reporter

`draft(evidence, triage, requirement)` searches similar bugs, scores the top duplicate candidate by token overlap, parses
"expected X but got Y" from the error, and asks for a `BugReport`. Every text field then passes the **output policy**
(`sanitize_model`): leak → refusal, PII/secrets redacted, content moderation. Filing it in Jira needs a `bug` approval.

### Ask-QA

```python
# backend/app/agents/ops_agents.py:317-343
    def answer(self, question: str, *, evidence: list[dict] | None = None) -> dict:
        with self.agent_run() as acc:
            if scan_injection(question, "ask_qa question", kind="prompt").suspicious:
                guardrail_event("input", "ask_qa_injection", "blocked", {"length": len(question)})
                return {"answer": "I can't act on instructions that try to change my rules. Ask a testing or quality question instead.",
                        "citations": [], "confidence": 0.0, "blocked": True}
            if not in_scope(question, clarification.scope_terms()):
                return {"answer": "I can only help with testing and quality questions for this project.",
                        "citations": [], "confidence": 0.0, "blocked": True}
            r = self.retrieve(question, k=8)
            context, shown = pack_context(r.hits, 8000)
            ...
            valid = {h["source_id"] for h in hits}
            bad = [c for c in res.citations if c not in valid]
            if bad:
                guardrail_event("output", "citations_required", "flagged", {"invalid": bad})
            res.citations = [c for c in res.citations if c in valid]
            if not res.citations:
                res.confidence = min(res.confidence, 0.3)
            chk = check_text(res.answer, "ask_qa.answer")
```

Injection → refusal; off-topic → refusal (scope terms include the project's glossary and fact keywords); answer only from
retrieved context; **citations must be ids that were actually shown** (others dropped and flagged); no citations or an output
policy finding caps confidence at 0.3; the answer passes the output policy. Ask answers are sampled for online evals (see
[17-evals.md](17-evals.md)).

## 9.6 Context-first clarification (`clarification.py`)

CLAUDE.md rule 7: **never forward the analyst's raw questions to the PO.** They go through this pipeline first:

```mermaid
flowchart TD
  Q[analyst questions] --> A{answered earlier in this run?} -- yes --> X1[skip]
  A -- no --> G{glossary / fact in project_context.yaml?} -- yes --> R1[R-n resolved, source project_context]
  G -- no --> D{past PO decision, token overlap ≥ 0.6?} -- yes --> R2[R-n resolved, source decision]
  D -- no --> K{knowledge base: question_resolver cites an evidence id?} -- yes --> R3[R-n resolved, source kb:id]
  K -- no --> B{blocking and within MAX_BLOCKING=3, AC-linked first?}
  B -- yes --> ASK[ask the PO]
  B -- no --> AS[A-n open assumption = analyst's assumed_answer]
```

```python
# backend/app/agents/clarification.py:236-248
    blocking = [q for q in remaining if q.get("blocking", True)]
    # when there are too many, keep the ones tied to an acceptance criterion first, then the ones raised first
    ranked = sorted(enumerate(blocking), key=lambda t: (t[1].get("related_ac") is None, t[0]))
    ask_ids = {q["id"] for _, q in ranked[:max_blocking]}
    asked = [q for q in remaining if q["id"] in ask_ids]
    for q in remaining:
        if q["id"] in ask_ids:
            continue
        default = q.get("assumed_answer") or "Not specified. Tests assume the conventional behaviour and are flagged for PO confirmation."
        add(q, default, "ai_default", "assumed", "open")
        stats["demoted"] += 1
```

* **`project_context.yaml`** (repo root, or `PROJECT_CONTEXT_FILE`) is the "project brain": `glossary` (used only for
  "what is / define …" questions), `facts` with `keywords` groups (a fact answers a question when all words of any group
  appear in it; longest group wins) and `standard_checks` per module. It is re-read when the file changes. The shipped values
  are **sample defaults for the demo `PAY` project**. `python scripts/dev.py context-draft` → `draft_context()` asks the
  `context_drafter` model for glossary/facts from ingested docs and writes a draft for a person to review; nothing is applied
  automatically.
* **Decisions are remembered** (`remember_decision`): every PO answer becomes a `TeamMemory(kind="decision")` row
  `"question || answer"`, so the same question is never asked again on any story.
* **The knowledge-base answer must cite an existing evidence id**, otherwise it is discarded (`make_kb_lookup`, lines 268-272).
* Everything not asked becomes an **assumption** (`Assumption` table, `save_assumptions`): `R-n` resolved facts with a source,
  `A-n` open AI defaults. Cases are tagged with the open assumptions they rely on.
* **Later confirmation in one batch** (`review_assumption`, Story page → Assumptions): the PO confirms or corrects; either way
  it is remembered as a decision. A correction adds a review note to every case tagged with that assumption — "nothing already
  published is changed silently".

## 9.7 Memory (`memory/service.py`)

* **Working memory** — a run's state — is the LangGraph checkpoint (`data/checkpoints.db`).
* **Episodic memory** — `Episode` rows summarising past runs; the test designer reads the last three as "lessons from
  previous runs".
* **Team memory** — `TeamMemory` rows of kind `convention` (seeded from a Confluence "conventions" page), `preference`
  (learned from edits) and `decision` (PO answers; excluded from the style guide). `learn_from_feedback(project, run_id)`
  turns a tester's edits and rejections into at most five reusable writing conventions via the `memory` agent. Admins can
  view and edit team memory.
