"""Domain model (PDF section 12) plus platform tables for runs, approvals, audit, traces and memory."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, LargeBinary, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, new_id, utcnow


def _id(prefix: str):
    return mapped_column(String(40), primary_key=True, default=lambda: new_id(prefix))


# ------------------------------------------------------------------------------------- domain
class Project(Base):
    __tablename__ = "projects"
    key: Mapped[str] = mapped_column(String(20), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")


class Requirement(Base):
    __tablename__ = "requirements"
    id: Mapped[str] = _id("req_")
    project: Mapped[str] = mapped_column(String(20), index=True)
    external_id: Mapped[str] = mapped_column(String(40), index=True, unique=True)
    title: Mapped[str] = mapped_column(String(300))
    description: Mapped[str] = mapped_column(Text, default="")
    acceptance_criteria: Mapped[list] = mapped_column(JSON, default=list)
    module: Mapped[str] = mapped_column(String(80), default="")
    status: Mapped[str] = mapped_column(String(40), default="To Do")
    ambiguity_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    testability: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    clarifications: Mapped[list] = mapped_column(JSON, default=list)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class Assumption(Base):
    """Something the AI assumed or looked up instead of asking the PO. Confirmed/corrected later in one batch."""
    __tablename__ = "assumptions"
    id: Mapped[str] = _id("asm_")
    project: Mapped[str] = mapped_column(String(20), index=True)
    story_key: Mapped[str] = mapped_column(String(40), index=True)
    run_id: Mapped[str] = mapped_column(String(40), index=True, default="")
    key: Mapped[str] = mapped_column(String(10))                 # A-1, A-2 … (per story run)
    question: Mapped[str] = mapped_column(Text, default="")
    statement: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(200), default="")  # project_context:F-CVV-1 | decision:mem_x | KB id | ai_default
    kind: Mapped[str] = mapped_column(String(20), default="assumed")   # context | decision | knowledge_base | assumed
    status: Mapped[str] = mapped_column(String(20), default="open")    # resolved | open | confirmed | corrected
    related_ac: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class TestCondition(Base):
    __test__ = False
    __tablename__ = "test_conditions"
    id: Mapped[str] = _id("cond_")
    run_id: Mapped[str] = mapped_column(String(40), index=True)
    requirement_id: Mapped[str] = mapped_column(String(40), index=True)
    code: Mapped[str] = mapped_column(String(10))
    name: Mapped[str] = mapped_column(String(300))
    type: Mapped[str] = mapped_column(String(30))
    source: Mapped[str] = mapped_column(String(200))
    risk: Mapped[str] = mapped_column(String(10), default="medium")
    rationale: Mapped[str] = mapped_column(Text, default="")


class TestCase(Base):
    __test__ = False
    __tablename__ = "test_cases"
    id: Mapped[str] = _id("tc_")
    project: Mapped[str] = mapped_column(String(20), index=True)
    requirement_id: Mapped[Optional[str]] = mapped_column(String(40), index=True, nullable=True)
    run_id: Mapped[Optional[str]] = mapped_column(String(40), index=True, nullable=True)
    case_key: Mapped[str] = mapped_column(String(60), index=True)       # e.g. TC-PAY412-07
    external_id: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)  # library id (C1234) once published
    module: Mapped[str] = mapped_column(String(80), default="")
    title: Mapped[str] = mapped_column(String(300))
    preconditions: Mapped[list] = mapped_column(JSON, default=list)
    steps: Mapped[list] = mapped_column(JSON, default=list)
    expected: Mapped[str] = mapped_column(Text, default="")
    priority: Mapped[str] = mapped_column(String(5), default="P2")
    technique: Mapped[str] = mapped_column(String(40), default="")
    covers: Mapped[list] = mapped_column(JSON, default=list)
    data_ref: Mapped[Optional[str]] = mapped_column(String(60), nullable=True)
    sources: Mapped[list] = mapped_column(JSON, default=list)
    confidence: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    assumptions: Mapped[list] = mapped_column(JSON, default=list)
    source: Mapped[str] = mapped_column(String(10), default="ai")        # ai | human
    status: Mapped[str] = mapped_column(String(20), default="draft")     # draft|approved|edited|rejected|published
    review_note: Mapped[str] = mapped_column(Text, default="")
    approved_by: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    agent_run_id: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class TestDataSet(Base):
    __test__ = False
    __tablename__ = "test_datasets"
    id: Mapped[str] = _id("ds_")
    run_id: Mapped[str] = mapped_column(String(40), index=True)
    ref: Mapped[str] = mapped_column(String(60))
    description: Mapped[str] = mapped_column(Text, default="")
    records: Mapped[list] = mapped_column(JSON, default=list)
    synthetic: Mapped[bool] = mapped_column(Boolean, default=True)


class Script(Base):
    __tablename__ = "scripts"
    id: Mapped[str] = _id("scr_")
    run_id: Mapped[Optional[str]] = mapped_column(String(40), index=True, nullable=True)
    test_case_keys: Mapped[list] = mapped_column(JSON, default=list)
    path: Mapped[str] = mapped_column(String(300))
    framework: Mapped[str] = mapped_column(String(40), default="playwright-python")
    content: Mapped[str] = mapped_column(Text)
    branch: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft|validated|proposed|merged|rejected
    validation: Mapped[dict] = mapped_column(JSON, default=dict)
    last_healed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class TestRun(Base):
    __test__ = False
    __tablename__ = "test_runs"
    id: Mapped[str] = _id("trun_")
    project: Mapped[str] = mapped_column(String(20), index=True)
    external_id: Mapped[str] = mapped_column(String(40), unique=True)     # CI run id
    pipeline: Mapped[str] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(20))
    commit: Mapped[str] = mapped_column(String(60), default="")
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class TestResult(Base):
    __test__ = False
    __tablename__ = "test_results"
    id: Mapped[str] = _id("tres_")
    test_run_id: Mapped[str] = mapped_column(ForeignKey("test_runs.id"), index=True)
    test_name: Mapped[str] = mapped_column(String(200))
    case_key: Mapped[Optional[str]] = mapped_column(String(60), nullable=True)
    status: Mapped[str] = mapped_column(String(20))
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str] = mapped_column(Text, default="")


class Failure(Base):
    __tablename__ = "failures"
    id: Mapped[str] = _id("fail_")
    project: Mapped[str] = mapped_column(String(20), index=True)
    ci_run_id: Mapped[str] = mapped_column(String(40), index=True)
    test_name: Mapped[str] = mapped_column(String(200))
    workflow_run_id: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    category: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    confidence: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    explanation: Mapped[str] = mapped_column(Text, default="")
    evidence: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(30), default="new")  # new|triaged|needs_human|actioned
    action: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Defect(Base):
    __tablename__ = "defects"
    id: Mapped[str] = _id("def_")
    project: Mapped[str] = mapped_column(String(20), index=True)
    external_id: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    title: Mapped[str] = mapped_column(String(300))
    severity: Mapped[str] = mapped_column(String(10), default="P2")
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft|filed|rejected
    body: Mapped[dict] = mapped_column(JSON, default=dict)
    duplicate_of: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    failure_id: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    requirement_key: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    source: Mapped[str] = mapped_column(String(10), default="ai")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class QuarantinedTest(Base):
    __tablename__ = "quarantined_tests"
    test_name: Mapped[str] = mapped_column(String(200), primary_key=True)
    reason: Mapped[str] = mapped_column(Text, default="")
    flakiness_score: Mapped[float] = mapped_column(Float, default=0.0)
    since: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


# ---------------------------------------------------------------------------- platform / ops
class WorkflowRun(Base):
    __tablename__ = "workflow_runs"
    id: Mapped[str] = _id("run_")
    workflow: Mapped[str] = mapped_column(String(60), index=True)
    project: Mapped[str] = mapped_column(String(20), index=True)
    subject: Mapped[str] = mapped_column(String(120), index=True)
    status: Mapped[str] = mapped_column(String(30), default="running")
    current_step: Mapped[str] = mapped_column(String(80), default="")
    created_by: Mapped[str] = mapped_column(String(80), default="system")
    trigger: Mapped[str] = mapped_column(String(40), default="manual")
    result: Mapped[dict] = mapped_column(JSON, default=dict)
    error: Mapped[str] = mapped_column(Text, default="")
    tokens: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    steps: Mapped[int] = mapped_column(Integer, default=0)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    ended_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class AgentRun(Base):
    __tablename__ = "agent_runs"
    id: Mapped[str] = _id("arun_")
    run_id: Mapped[Optional[str]] = mapped_column(String(40), index=True, nullable=True)
    agent: Mapped[str] = mapped_column(String(60), index=True)
    spec_version: Mapped[str] = mapped_column(String(20), default="")
    model_tier: Mapped[str] = mapped_column(String(20), default="")
    status: Mapped[str] = mapped_column(String(20), default="running")
    tokens_in: Mapped[int] = mapped_column(Integer, default=0)
    tokens_out: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    output: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    error: Mapped[str] = mapped_column(Text, default="")
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    ended_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class LLMCall(Base):
    __tablename__ = "llm_calls"
    id: Mapped[str] = _id("llm_")
    run_id: Mapped[Optional[str]] = mapped_column(String(40), index=True, nullable=True)
    agent: Mapped[str] = mapped_column(String(60), default="")
    tier: Mapped[str] = mapped_column(String(20))
    provider: Mapped[str] = mapped_column(String(20))
    model: Mapped[str] = mapped_column(String(120))
    fallback_used: Mapped[bool] = mapped_column(Boolean, default=False)
    fallback_reason: Mapped[str] = mapped_column(Text, default="")
    attempts: Mapped[list] = mapped_column(JSON, default=list)
    external: Mapped[bool] = mapped_column(Boolean, default=False)
    sensitive: Mapped[bool] = mapped_column(Boolean, default=False)
    tokens_in: Mapped[int] = mapped_column(Integer, default=0)
    tokens_out: Mapped[int] = mapped_column(Integer, default=0)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    cache_hit: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(20), default="ok")
    error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class LLMCacheEntry(Base):
    __tablename__ = "llm_cache"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    model: Mapped[str] = mapped_column(String(120))
    response: Mapped[str] = mapped_column(Text)
    tokens_in: Mapped[int] = mapped_column(Integer, default=0)
    tokens_out: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Approval(Base):
    __tablename__ = "approvals"
    id: Mapped[str] = _id("apr_")
    run_id: Mapped[str] = mapped_column(String(40), index=True)
    gate: Mapped[str] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(String(300))
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    decision: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    decided_by: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    decided_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class AuditEvent(Base):
    __tablename__ = "audit_events"
    id: Mapped[str] = _id("aud_")
    ts: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    run_id: Mapped[Optional[str]] = mapped_column(String(40), index=True, nullable=True)
    actor: Mapped[str] = mapped_column(String(80))
    action: Mapped[str] = mapped_column(String(80))
    target: Mapped[str] = mapped_column(String(200), default="")
    details: Mapped[dict] = mapped_column(JSON, default=dict)


class GuardrailEvent(Base):
    __tablename__ = "guardrail_events"
    id: Mapped[str] = _id("gr_")
    ts: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    run_id: Mapped[Optional[str]] = mapped_column(String(40), index=True, nullable=True)
    layer: Mapped[str] = mapped_column(String(20))   # input|retrieval|action|output
    rule: Mapped[str] = mapped_column(String(60))
    outcome: Mapped[str] = mapped_column(String(20))  # redacted|blocked|flagged|passed|repaired
    details: Mapped[dict] = mapped_column(JSON, default=dict)


class Span(Base):
    __tablename__ = "spans"
    id: Mapped[str] = _id("sp_")
    run_id: Mapped[Optional[str]] = mapped_column(String(40), index=True, nullable=True)
    parent_id: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(20))  # workflow|agent|llm|tool|retrieval|guardrail|gate
    status: Mapped[str] = mapped_column(String(10), default="ok")
    attributes: Mapped[dict] = mapped_column(JSON, default=dict)
    start: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)


class Feedback(Base):
    __tablename__ = "feedback"
    id: Mapped[str] = _id("fb_")
    run_id: Mapped[Optional[str]] = mapped_column(String(40), index=True, nullable=True)
    target_type: Mapped[str] = mapped_column(String(30))
    target_id: Mapped[str] = mapped_column(String(60))
    decision: Mapped[str] = mapped_column(String(20))
    reason: Mapped[str] = mapped_column(Text, default="")
    edit_diff: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    user: Mapped[str] = mapped_column(String(80), default="tester")
    ts: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class TeamMemory(Base):
    __tablename__ = "team_memory"
    id: Mapped[str] = _id("mem_")
    project: Mapped[str] = mapped_column(String(20), index=True)
    kind: Mapped[str] = mapped_column(String(30))   # convention|glossary|preference|fix_pattern
    content: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(120), default="")
    weight: Mapped[float] = mapped_column(Float, default=1.0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Episode(Base):
    __tablename__ = "episodes"
    id: Mapped[str] = _id("ep_")
    project: Mapped[str] = mapped_column(String(20), index=True)
    workflow: Mapped[str] = mapped_column(String(60))
    subject: Mapped[str] = mapped_column(String(120))
    summary: Mapped[str] = mapped_column(Text)
    outcome: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class KnowledgeChunk(Base):
    __tablename__ = "knowledge_chunks"
    id: Mapped[str] = _id("kc_")
    project: Mapped[str] = mapped_column(String(20), index=True)
    source_type: Mapped[str] = mapped_column(String(30), index=True)  # story|bug|test_case|doc|api|code|run
    source_id: Mapped[str] = mapped_column(String(120), index=True)
    title: Mapped[str] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text)
    meta: Mapped[dict] = mapped_column(JSON, default=dict)
    acl: Mapped[str] = mapped_column(String(60), default="project")   # project | restricted:<role>
    embedding: Mapped[Optional[bytes]] = mapped_column(LargeBinary, nullable=True)
    embed_model: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    dim: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    content_hash: Mapped[str] = mapped_column(String(64))
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class TraceLink(Base):
    """Lightweight traceability / knowledge graph: requirement → test → run → defect → code module."""
    __tablename__ = "trace_links"
    id: Mapped[str] = _id("tl_")
    project: Mapped[str] = mapped_column(String(20), index=True)
    src_type: Mapped[str] = mapped_column(String(30))
    src_id: Mapped[str] = mapped_column(String(120), index=True)
    rel: Mapped[str] = mapped_column(String(40))
    dst_type: Mapped[str] = mapped_column(String(30))
    dst_id: Mapped[str] = mapped_column(String(120), index=True)


class AgentSetting(Base):
    __tablename__ = "agent_settings"
    agent: Mapped[str] = mapped_column(String(60), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)        # kill switch
    autonomy: Mapped[str] = mapped_column(String(5), default="")       # unused (the autonomy setting was removed)
    max_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)


class Job(Base):
    __tablename__ = "jobs"
    id: Mapped[str] = _id("job_")
    kind: Mapped[str] = mapped_column(String(60))
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="queued")
    error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class EvalResult(Base):
    __tablename__ = "eval_results"
    id: Mapped[str] = _id("ev_")
    ts: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    suite: Mapped[str] = mapped_column(String(60))
    metric: Mapped[str] = mapped_column(String(60))
    value: Mapped[float] = mapped_column(Float)
    threshold: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    passed: Mapped[bool] = mapped_column(Boolean, default=True)
    details: Mapped[Any] = mapped_column(JSON, default=dict)


# ------------------------------------------------------------------------------------------ governance
class RegistryItem(Base):
    """Every prompt, agent spec, model config, policy, eval gate and golden set, with its current and last-approved hash."""
    __tablename__ = "gov_registry"
    id: Mapped[str] = _id("reg_")
    kind: Mapped[str] = mapped_column(String(30), index=True)
    name: Mapped[str] = mapped_column(String(120), index=True)
    content: Mapped[str] = mapped_column(Text, default="")
    content_hash: Mapped[str] = mapped_column(String(64))
    approved_hash: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    approved_by: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    approved_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class ChangeRecord(Base):
    """Change control: one row per detected change to a registered artifact, approved or rejected by a person."""
    __tablename__ = "gov_changes"
    id: Mapped[str] = _id("chg_")
    ts: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    kind: Mapped[str] = mapped_column(String(30))
    name: Mapped[str] = mapped_column(String(120))
    old_hash: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    new_hash: Mapped[str] = mapped_column(String(64))
    old_content: Mapped[str] = mapped_column(Text, default="")
    new_content: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="pending")   # pending|approved|rejected|reverted|baseline
    decided_by: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    decided_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    note: Mapped[str] = mapped_column(Text, default="")
    eval_ok: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)


class ChangeEvidence(Base):
    """The eval results a person had in front of them when they approved or rejected a change. Written once."""
    __tablename__ = "gov_change_evidence"
    id: Mapped[str] = _id("cev_")
    change_id: Mapped[str] = mapped_column(String(40), index=True)
    ts: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    evidence: Mapped[dict] = mapped_column(JSON, default=dict)


class ReleaseSignoff(Base):
    """A person's decision on a release, with a frozen copy of the evidence. Append-only: nothing updates these rows."""
    __tablename__ = "release_signoffs"
    id: Mapped[str] = _id("rel_")
    ts: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    release: Mapped[str] = mapped_column(String(80), index=True)
    environment: Mapped[str] = mapped_column(String(30))
    decision: Mapped[str] = mapped_column(String(20))                # approved | rejected
    signed_by: Mapped[str] = mapped_column(String(80))
    note: Mapped[str] = mapped_column(Text, default="")
    ready: Mapped[bool] = mapped_column(Boolean, default=False)
    evidence: Mapped[dict] = mapped_column(JSON, default=dict)
    record_hash: Mapped[str] = mapped_column(String(64))             # also written to the hash-chained audit log


class AuditSeal(Base):
    """Head hash of the audit-event hash chain at a point in time (tamper evidence)."""
    __tablename__ = "gov_audit_seals"
    id: Mapped[str] = _id("seal_")
    ts: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    count: Mapped[int] = mapped_column(Integer)
    head_hash: Mapped[str] = mapped_column(String(64))
    sealed_by: Mapped[str] = mapped_column(String(80), default="system")


# ------------------------------------------------------------------------------------ onboarding
class AppProfile(Base):
    """One row per version of an application's profile. draft -> confirmed (by a human) -> superseded."""
    __tablename__ = "app_profiles"
    id: Mapped[str] = _id("prof_")
    app_key: Mapped[str] = mapped_column(String(40), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(20), default="draft")     # draft | confirmed | superseded
    profile: Mapped[dict] = mapped_column(JSON, default=dict)
    scan: Mapped[dict] = mapped_column(JSON, default=dict)
    note: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[str] = mapped_column(String(80), default="system")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    confirmed_by: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    confirmed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


# ---------------------------------------------------------------------------- release gate
class GateRun(Base):
    __tablename__ = "gate_runs"
    id: Mapped[str] = _id("gate_")
    project: Mapped[str] = mapped_column(String(20), index=True)
    pr: Mapped[str] = mapped_column(String(40), default="")
    base_ref: Mapped[str] = mapped_column(String(120), default="")
    head_ref: Mapped[str] = mapped_column(String(120), default="")
    base_sha: Mapped[str] = mapped_column(String(60), default="")
    head_sha: Mapped[str] = mapped_column(String(60), index=True, default="")
    requested_by: Mapped[str] = mapped_column(String(80), default="")
    score: Mapped[float] = mapped_column(Float, default=0.0)
    impact_penalty: Mapped[float] = mapped_column(Float, default=0.0)
    impact_level: Mapped[str] = mapped_column(String(20), default="")
    verdict: Mapped[str] = mapped_column(String(20), default="")            # PASS | BLOCK | OVERRIDDEN
    assessment: Mapped[dict] = mapped_column(JSON, default=dict)
    facts: Mapped[dict] = mapped_column(JSON, default=dict)
    summary: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class GateOverride(Base):
    __tablename__ = "gate_overrides"
    id: Mapped[str] = _id("govr_")
    run_id: Mapped[str] = mapped_column(String(40), index=True)
    project: Mapped[str] = mapped_column(String(20), index=True)
    head_sha: Mapped[str] = mapped_column(String(60), index=True)
    user: Mapped[str] = mapped_column(String(80))
    reason: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


# ---------------------------------------------------------------------------------------- sign-in (app/auth)
class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = _id("usr_")
    username: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    display_name: Mapped[str] = mapped_column(String(120), default="")
    email: Mapped[str] = mapped_column(String(200), default="")
    password_hash: Mapped[str] = mapped_column(String(300), default="")
    role: Mapped[str] = mapped_column(String(20), default="tester")           # a policy.yaml assignment, if any, wins
    disabled: Mapped[bool] = mapped_column(Boolean, default=False)
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=False)
    mfa_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    mfa_secret_enc: Mapped[str] = mapped_column(Text, default="")             # encrypted TOTP secret
    mfa_pending_enc: Mapped[str] = mapped_column(Text, default="")            # secret shown during enrolment, not active yet
    mfa_last_step: Mapped[int] = mapped_column(Integer, default=0)            # blocks replay of a used code
    recovery_hashes: Mapped[list] = mapped_column(JSON, default=list)
    failed_count: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    last_login_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    password_changed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_by: Mapped[str] = mapped_column(String(80), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class AuthSession(Base):
    __tablename__ = "auth_sessions"
    id: Mapped[str] = _id("ses_")
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)   # only the hash is stored
    username: Mapped[str] = mapped_column(String(80), index=True)
    stage: Mapped[str] = mapped_column(String(20), default="active")             # mfa_required | mfa_enroll | active
    amr: Mapped[str] = mapped_column(String(40), default="pwd")                  # how the user proved who they are
    ip: Mapped[str] = mapped_column(String(64), default="")
    user_agent: Mapped[str] = mapped_column(String(300), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_seen: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime)


# ------------------------------------------------------------------------------------------------ workspaces
class Workspace(Base):
    """One team's slice of QAForge: a Jira project and everything that belongs with it, saved together.
    `key` IS the Jira project key, and is what the `project` column of every other table holds."""
    __tablename__ = "workspaces"
    key: Mapped[str] = mapped_column(String(20), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    confluence_space: Mapped[str] = mapped_column(String(60), default="")
    testrail_project: Mapped[str] = mapped_column(String(200), default="")     # unused (TestRail was removed); columns are never dropped
    github_repo: Mapped[str] = mapped_column(String(200), default="")
    github_workflow: Mapped[str] = mapped_column(String(120), default="")
    github_branch: Mapped[str] = mapped_column(String(120), default="")
    source_path: Mapped[str] = mapped_column(String(500), default="")
    created_by: Mapped[str] = mapped_column(String(80), default="system")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class WorkspaceMember(Base):
    __tablename__ = "workspace_members"
    workspace_key: Mapped[str] = mapped_column(String(20), primary_key=True)
    username: Mapped[str] = mapped_column(String(80), primary_key=True)
    added_by: Mapped[str] = mapped_column(String(80), default="")
    added_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class SyncRun(Base):
    """One automatic or manual sync of a workspace. The newest successful `started_at` is the incremental cursor."""
    __tablename__ = "sync_runs"
    id: Mapped[str] = _id("sync_")
    workspace_key: Mapped[str] = mapped_column(String(20), index=True)
    trigger: Mapped[str] = mapped_column(String(20), default="schedule")      # startup | schedule | manual
    requested_by: Mapped[str] = mapped_column(String(80), default="system")
    status: Mapped[str] = mapped_column(String(20), default="running")        # running | ok | failed
    full: Mapped[bool] = mapped_column(Boolean, default=False)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    counts: Mapped[dict] = mapped_column(JSON, default=dict)
    errors: Mapped[list] = mapped_column(JSON, default=list)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    ended_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class CaseCodeRef(Base):
    """The code a generated test case was designed against (checked against what the designer was actually shown)."""
    __tablename__ = "case_code_refs"
    id: Mapped[str] = _id("ref_")
    workspace_key: Mapped[str] = mapped_column(String(20), index=True)
    run_id: Mapped[str] = mapped_column(String(40), index=True)
    case_key: Mapped[str] = mapped_column(String(60), index=True)
    path: Mapped[str] = mapped_column(String(400))
    start_line: Mapped[int] = mapped_column(Integer, default=0)
    end_line: Mapped[int] = mapped_column(Integer, default=0)
    symbol: Mapped[str] = mapped_column(String(200), default="")


# ------------------------------------------------------------------------------------------------ code coverage
class CoverageReport(Base):
    """Line coverage MEASURED by CI (Cobertura or lcov). One row per run (scope=run), per module and per file."""
    __tablename__ = "coverage_reports"
    id: Mapped[str] = _id("cov_")
    workspace_key: Mapped[str] = mapped_column(String(20), index=True)
    ci_run_id: Mapped[str] = mapped_column(String(60), index=True)
    commit: Mapped[str] = mapped_column(String(60), default="")
    format: Mapped[str] = mapped_column(String(12), default="cobertura")
    scope: Mapped[str] = mapped_column(String(10), index=True)                 # run | module | file
    name: Mapped[str] = mapped_column(String(400), default="")
    lines_covered: Mapped[int] = mapped_column(Integer, default=0)
    lines_total: Mapped[int] = mapped_column(Integer, default=0)
    demo: Mapped[bool] = mapped_column(Boolean, default=False)                 # from the built-in CI simulator
    run_started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


# ---------------------------------------------------------------------------------- test case library and results
class TestExecution(Base):
    """A person's result for a test case. Append-only: the newest row is the current result, older ones are history."""
    __test__ = False
    __tablename__ = "test_executions"
    id: Mapped[str] = _id("exec_")
    project: Mapped[str] = mapped_column(String(20), index=True)
    case_id: Mapped[str] = mapped_column(String(40), index=True)              # test_cases.id
    status: Mapped[str] = mapped_column(String(10))                           # passed | failed | blocked
    notes: Mapped[str] = mapped_column(Text, default="")
    executed_by: Mapped[str] = mapped_column(String(80))
    executed_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class CaseAutomation(Base):
    """An automated test that proves a case, found from @pytest.mark.case("<id>") in the repository's tests."""
    __tablename__ = "case_automation"
    project: Mapped[str] = mapped_column(String(20), primary_key=True)
    case_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    test_name: Mapped[str] = mapped_column(String(200), primary_key=True)
    path: Mapped[str] = mapped_column(String(400), default="")


class Notice(Base):
    """Something people should know that needs no approval: a flaky test, an environment problem, bad test data."""
    __tablename__ = "notices"
    id: Mapped[str] = _id("ntc_")
    project: Mapped[str] = mapped_column(String(20), index=True)
    kind: Mapped[str] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text, default="")
    run_id: Mapped[str] = mapped_column(String(60), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class WorkspaceSettings(Base):
    """Per-workspace settings added after the workspaces table existed (columns are never added to a table)."""
    __tablename__ = "workspace_settings"
    workspace_key: Mapped[str] = mapped_column(String(20), primary_key=True)
    app_url: Mapped[str] = mapped_column(String(500), default="")          # where the application under test runs
    critical_modules: Mapped[list] = mapped_column(JSON, default=list)     # names or globs from qaforge_map.yaml


class ApprovalContent(Base):
    """What an approval allows: this tool, with exactly this content, once."""
    __tablename__ = "approval_content"
    approval_id: Mapped[str] = mapped_column(String(120), primary_key=True)
    tool: Mapped[str] = mapped_column(String(80), primary_key=True)
    content_hash: Mapped[str] = mapped_column(String(64))
    used_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class Assignment(Base):
    """Who is testing a story and by when. `jira_*` follows Jira; `chosen_*`, when not NULL, is a lead's choice."""
    __tablename__ = "assignments"
    project: Mapped[str] = mapped_column(String(20), primary_key=True)
    story_key: Mapped[str] = mapped_column(String(40), primary_key=True)
    jira_name: Mapped[str] = mapped_column(String(200), default="")
    jira_user: Mapped[str] = mapped_column(String(80), default="")
    jira_due: Mapped[str] = mapped_column(String(10), default="")
    done: Mapped[bool] = mapped_column(Boolean, default=False)
    chosen_user: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    chosen_due: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    chosen_by: Mapped[str] = mapped_column(String(80), default="")
    since: Mapped[datetime] = mapped_column(DateTime, default=utcnow)       # when the current assignee got it


class CaseReview(Base):
    """A test case somebody should look at again, because its story changed after it was written."""
    __tablename__ = "case_reviews"
    case_id: Mapped[str] = mapped_column(String(60), primary_key=True)
    project: Mapped[str] = mapped_column(String(20), index=True)
    reason: Mapped[str] = mapped_column(String(200), default="")
    flagged_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class TestCycle(Base):
    """A set of test cases run for a release, closed by a lead's sign-off."""
    __test__ = False
    __tablename__ = "test_cycles"
    id: Mapped[str] = _id("cyc_")
    project: Mapped[str] = mapped_column(String(20), index=True)
    name: Mapped[str] = mapped_column(String(120))
    release: Mapped[str] = mapped_column(String(60), default="")
    created_by: Mapped[str] = mapped_column(String(80), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    signed_by: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    signed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    sign_note: Mapped[str] = mapped_column(Text, default="")


class CycleCase(Base):
    __tablename__ = "test_cycle_cases"
    cycle_id: Mapped[str] = mapped_column(String(60), primary_key=True)
    case_id: Mapped[str] = mapped_column(String(60), primary_key=True)
    assignee: Mapped[str] = mapped_column(String(80), default="")
    status: Mapped[str] = mapped_column(String(20), default="")          # '' until someone records a result
    notes: Mapped[str] = mapped_column(Text, default="")
    by: Mapped[str] = mapped_column(String(80), default="")
    at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class AppSetting(Base):
    """A day-to-day setting an admin changed on the web. It wins over .env."""
    __tablename__ = "app_settings"
    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    value: Mapped[str] = mapped_column(String(200))
    updated_by: Mapped[str] = mapped_column(String(80), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class StoryCode(Base):
    """The pull request or branch the tester says implements a story. kind 'none' = there is no new code."""
    __tablename__ = "story_code"
    project: Mapped[str] = mapped_column(String(20), primary_key=True)
    story_key: Mapped[str] = mapped_column(String(40), primary_key=True)
    kind: Mapped[str] = mapped_column(String(10))
    ref: Mapped[str] = mapped_column(String(200), default="")
    number: Mapped[int] = mapped_column(Integer, default=0)
    title: Mapped[str] = mapped_column(String(300), default="")
    commit: Mapped[str] = mapped_column(String(64), default="")          # what was picked
    latest_commit: Mapped[str] = mapped_column(String(64), default="")   # what the last sync saw
    chosen_by: Mapped[str] = mapped_column(String(80), default="")
    chosen_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class PullRequestCheck(Base):
    """The latest automatic test-evidence check of a pull request."""
    __tablename__ = "pull_request_checks"
    project: Mapped[str] = mapped_column(String(20), primary_key=True)
    number: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(300), default="")
    ref: Mapped[str] = mapped_column(String(200), default="")
    head_sha: Mapped[str] = mapped_column(String(64), default="")
    run_id: Mapped[str] = mapped_column(String(60), default="")
    headline: Mapped[str] = mapped_column(String(80), default="")
    had_ci: Mapped[bool] = mapped_column(Boolean, default=False)
    open: Mapped[bool] = mapped_column(Boolean, default=True)
    checked_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class LLMCallScope(Base):
    """Which workspace a model call belongs to (calls made outside a workflow run have no other way to say)."""
    __tablename__ = "llm_call_scope"
    call_id: Mapped[str] = mapped_column(String(60), primary_key=True)
    project: Mapped[str] = mapped_column(String(20), index=True)


class WorkspaceDataPolicy(Base):
    __tablename__ = "workspace_data_policy"
    workspace_key: Mapped[str] = mapped_column(String(20), primary_key=True)
    internal_only: Mapped[bool] = mapped_column(Boolean, default=False)     # never send this workspace's text outside
