"""Typed input/output contracts for every agent (PDF section 5: 'typed I/O schema')."""
from __future__ import annotations

import re
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, field_validator

# Live models don't always use the exact enum spelling ("Boundary Value Analysis", "High", 85).
# These normalisers map common variants onto the schema's values instead of failing validation.
_ALIASES = {
    "technique": {"usability": ["usability"], "accessibility": ["accessib", "a11y"], "compatibility": ["compatib", "cross browser"],
                  "reliability": ["reliab", "resilien", "recovery"], "boundary": ["boundary", "bva"], "equivalence": ["equivalence", "partition", "ep"],
                  "decision_table": ["decision"], "state_transition": ["state"], "past_bug": ["bug", "regression"],
                  "negative": ["negative", "error"], "security": ["security", "auth", "permission"],
                  "exploratory": ["explor"], "happy_path": ["happy", "positive", "functional"]},
    "category": {"product_bug": ["product", "bug", "defect"], "flaky": ["flak", "intermittent"],
                 "script_locator": ["locator", "script", "selector", "test code"], "environment": ["env", "infra", "network"],
                 "test_data": ["data"]},
    "strategy": {"test_id": ["testid", "test_id", "data-test"], "role": ["role", "aria"], "text": ["text"],
                 "css": ["css", "id"], "xpath": ["xpath"]},
    "ctype": {"usability": ["usability"], "accessibility": ["accessib", "a11y"], "compatibility": ["compatib", "cross browser"],
              "reliability": ["reliab", "resilien", "recovery"], "input": ["input"], "rule": ["rule", "business"], "state": ["state"], "risk": ["risk", "bug"],
              "integration": ["integrat", "notif"], "security": ["secur", "auth"], "ui": ["ui", "display"]},
}


def _norm(v: Any, kind: str, default: str) -> str:
    t = re.sub(r"[^a-z_ ]", "", str(v).lower()).strip()
    for canon, keys in _ALIASES[kind].items():
        if t == canon or any(k in t for k in keys):
            return canon
    return default


def _level(v: Any, allowed: tuple, default: str) -> str:
    t = str(v).strip().lower()
    for a in allowed:
        if t == a.lower() or t.startswith(a.lower()):
            return a
    return default


def _prio(v: Any, levels: tuple = ("P1", "P2", "P3")) -> str:
    t = str(v).upper()
    m = re.search(r"P\s*([1-4])", t)
    if m and f"P{m.group(1)}" in levels:
        return f"P{m.group(1)}"
    for word, p in (("CRIT", "P1"), ("HIGH", "P1"), ("MED", "P2"), ("LOW", "P3")):
        if word in t:
            return p if p in levels else levels[-1]
    return "P2"


def _unit(v: Any) -> float:
    try:
        f = float(str(v).strip().rstrip("%"))
    except ValueError:
        return 0.5
    return max(0.0, min(1.0, f / 100 if f > 1 else f))


# ------------------------------------------------------------------ Requirements Analyst
class ACAssessment(BaseModel):
    ac_id: str
    text: str
    testable: bool
    score: float = Field(ge=0, le=1, description="1 = clear and measurable")
    issue: str = ""

    _s = field_validator("score", mode="before")(lambda cls, v: _unit(v))


def _bool(v: Any) -> bool:
    if isinstance(v, str):
        return v.strip().lower() not in ("false", "no", "0", "non-blocking", "nonblocking", "")
    return bool(v)


class Question(BaseModel):
    id: str
    question: str
    why: str = ""
    related_ac: Optional[str] = None
    blocking: bool = Field(default=True, description="True only if different answers would change the test cases materially")
    assumed_answer: str = Field(default="", description="The answer to assume if the PO never answers (the conventional behaviour)")

    _b = field_validator("blocking", mode="before")(lambda cls, v: _bool(v))
    _r = field_validator("related_ac", mode="before")(lambda cls, v: None if v in ("", "none", "None", "null") else v)


class QuestionResolution(BaseModel):
    question_id: str
    answered: bool = False
    answer: str = ""
    source: str = Field(default="", description="id of the evidence item that contains the answer")

    _a = field_validator("answered", mode="before")(lambda cls, v: _bool(v))


class ResolutionBatch(BaseModel):
    resolutions: list[QuestionResolution] = []


class ContextFact(BaseModel):
    id: str
    keywords: list[list[str]] = []
    statement: str


class ContextDraft(BaseModel):
    glossary: dict[str, str] = {}
    facts: list[ContextFact] = []


class Mismatch(BaseModel):
    description: str
    story_says: str
    code_says: str
    code_ref: str
    severity: Literal["low", "medium", "high"] = "medium"

    _sev = field_validator("severity", mode="before")(lambda cls, v: _level(v, ("low", "medium", "high"), "medium"))


class AnalysisReport(BaseModel):
    ambiguity_score: float = Field(ge=0, le=1, description="0 = perfectly clear, 1 = very ambiguous")
    summary: str
    acceptance_criteria: list[ACAssessment]
    questions: list[Question] = []
    mismatches: list[Mismatch] = []
    suggested_acceptance_criteria: list[str] = []
    injection_warnings: list[str] = []

    _a = field_validator("ambiguity_score", mode="before")(lambda cls, v: _unit(v))


# --------------------------------------------------------------- Test Designer (A: conditions)
class Condition(BaseModel):
    id: str = Field(description="C1, C2, ...")
    name: str
    type: Literal["input", "rule", "state", "risk", "integration", "security", "ui",
                  "usability", "accessibility", "compatibility", "reliability"]
    source: str = Field(description="AC id, PO answer, bug id or code ref this comes from")
    risk: Literal["low", "medium", "high"]
    rationale: str = ""

    _t = field_validator("type", mode="before")(lambda cls, v: _norm(v, "ctype", "rule"))
    _r = field_validator("risk", mode="before")(lambda cls, v: _level(v, ("low", "medium", "high"), "medium"))


class ConditionSet(BaseModel):
    conditions: list[Condition]


# --------------------------------------------------------------- Test Designer (B: cases)
class TestCaseDraft(BaseModel):
    id: str = Field(description="TC-<STORY>-NN")
    title: str
    covers: list[str] = Field(description="AC ids and condition ids covered")
    technique: Literal["equivalence", "boundary", "decision_table", "state_transition", "past_bug",
                       "negative", "security", "exploratory", "happy_path",
                       "usability", "accessibility", "compatibility", "reliability"]        # these four + security = non-functional
    priority: Literal["P1", "P2", "P3"]
    preconditions: list[str]
    steps: list[str]
    expected: str
    data_ref: Optional[str] = None
    sources: list[str] = Field(description="Ids of the story/AC/answers/bugs/code used")
    confidence: float = Field(ge=0, le=1)
    assumptions: list[str] = []
    code_refs: list[str] = Field(default=[], description="'path:start-end' of the CODE SNIPPETS this case exercises; only refs you were shown")

    _cr = field_validator("code_refs", mode="before")(lambda cls, v: [] if v is None else [v] if isinstance(v, str) else v)
    _t = field_validator("technique", mode="before")(lambda cls, v: _norm(v, "technique", "happy_path"))
    _p = field_validator("priority", mode="before")(lambda cls, v: _prio(v))
    _c = field_validator("confidence", mode="before")(lambda cls, v: _unit(v))
    _l = field_validator("covers", "sources", "preconditions", "steps", mode="before")(
        lambda cls, v: [v] if isinstance(v, str) else v)


class TestCaseSet(BaseModel):
    cases: list[TestCaseDraft]


# -------------------------------------------------------------------------- Test Data
class DataSet(BaseModel):
    ref: str = Field(description="DS-<STORY>-NN")
    description: str
    for_cases: list[str] = []
    records: list[dict]


class TestDataBundle(BaseModel):
    datasets: list[DataSet]
    notes: str = ""


# ------------------------------------------------------------------------------- Critic
class CritiqueReport(BaseModel):
    verdict: Literal["pass", "revise"]
    coverage_gaps: list[str] = Field(default=[], description="AC / condition ids with no or too few cases")
    duplicates: list[str] = Field(default=[], description="'TC-x duplicates TC-y' statements")
    ungrounded: list[str] = []
    quality_issues: list[str] = []
    feedback: str = Field(default="", description="Concrete instructions for the designer")
    score: float = Field(ge=0, le=1, default=0.8)
    covered_by_existing: list[str] = Field(default=[], description="Conditions already covered by existing suite cases")

    _v = field_validator("verdict", mode="before")(lambda cls, v: "revise" if "revis" in str(v).lower() or "fail" in str(v).lower() else "pass")
    _sc = field_validator("score", mode="before")(lambda cls, v: _unit(v))


# ----------------------------------------------------------------- Automation Engineer
class GeneratedFile(BaseModel):
    path: str
    content: str


class ScriptBundle(BaseModel):
    files: list[GeneratedFile]
    covers_cases: list[str]
    notes: str = ""


# ------------------------------------------------------------------------ Failure Triage
class TriageResult(BaseModel):
    category: Literal["product_bug", "flaky", "script_locator", "environment", "test_data"]
    confidence: float = Field(ge=0, le=1)
    explanation: str
    evidence: list[str] = Field(description="Which evidence items support the label")
    suggested_action: str

    _c = field_validator("category", mode="before")(lambda cls, v: _norm(v, "category", "product_bug"))
    _cf = field_validator("confidence", mode="before")(lambda cls, v: _unit(v))


# --------------------------------------------------------------------------- Bug Reporter
class BugReport(BaseModel):
    title: str
    severity: Literal["P1", "P2", "P3", "P4"]
    summary: str
    steps_to_reproduce: list[str]
    expected: str
    actual: str
    environment: str = ""
    evidence: list[str] = []
    suspected_area: str = ""
    duplicate_of: Optional[str] = None
    duplicate_reason: str = ""
    related_requirement: Optional[str] = None

    _s = field_validator("severity", mode="before")(lambda cls, v: _prio(v, ("P1", "P2", "P3", "P4")))


# ------------------------------------------------------------------------ Self-Healing
class HealProposal(BaseModel):
    file: str
    old_locator: str
    new_locator: str
    strategy: Literal["test_id", "role", "text", "css", "xpath"]
    confidence: float = Field(ge=0, le=1)
    rationale: str

    _s = field_validator("strategy", mode="before")(lambda cls, v: _norm(v, "strategy", "css"))
    _c = field_validator("confidence", mode="before")(lambda cls, v: _unit(v))


# ---------------------------------------------------------------------- Impact Analyzer
class ImpactedTest(BaseModel):
    test: str
    reason: str
    risk: Literal["low", "medium", "high"]

    _r = field_validator("risk", mode="before")(lambda cls, v: _level(v, ("low", "medium", "high"), "medium"))


class ImpactResult(BaseModel):
    changed_modules: list[str]
    selected_tests: list[ImpactedTest]
    summary: str


# ---------------------------------------------------------------------------- Insights
class InsightsReport(BaseModel):
    headline: str
    highlights: list[str]
    risks: list[str]
    recommendation: str


# ---------------------------------------------------------------------------- Ask-QA
class QAAnswer(BaseModel):
    answer: str
    citations: list[str]
    confidence: float = Field(ge=0, le=1, default=0.7)

    _c = field_validator("confidence", mode="before")(lambda cls, v: _unit(v))


# ----------------------------------------------------------- Orchestrator planning
class PlanStep(BaseModel):
    step: str
    agent: str
    parallel_group: Optional[str] = None


class RunPlan(BaseModel):
    goal: str
    steps: list[PlanStep]


# ------------------------------------------------------------------------ eval judge
class JudgeScore(BaseModel):
    coverage: float = Field(ge=0, le=5)
    correctness: float = Field(ge=0, le=5)
    clarity: float = Field(ge=0, le=5)
    grounding: float = Field(ge=0, le=5)
    comments: str = ""


class GroundingVerdict(BaseModel):
    case_id: str
    verdict: Literal["supported", "partly_supported", "unsupported"]
    invented: list[str] = Field(default_factory=list, description="requirements, values or behaviours in the case that the story does not state")
    reason: str = ""


class GroundingVerdicts(BaseModel):
    verdicts: list[GroundingVerdict]


# ------------------------------------------------------------------------- memory
class MemoryLessons(BaseModel):
    lessons: list[str]



# ------------------------------------------------------------------------------ onboarding
class ModuleNote(BaseModel):
    name: str
    description: str = ""
    risk: str = "medium"


class AppProfileDraft(BaseModel):
    description: str = ""
    modules: list[ModuleNote] = []
    conventions: list[str] = []
    risks: list[str] = []
    open_questions: list[str] = []
