"""REST API used by the web app, the IDE plugin / QAForge MCP server and CI webhooks."""
from __future__ import annotations

import base64
from datetime import timedelta
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import case, func, select

from app.agents.ops_agents import AskQA, BugReporter
from app.db.base import utcnow
from app.agents.registry import list_specs
from app.core.config import settings
from app.core.observability import audit
from app.db.models import (AgentRun, Assumption, AgentSetting, Approval, AuditEvent, Defect, EvalResult, Failure, GuardrailEvent,
                           KnowledgeChunk, LLMCall, QuarantinedTest, Requirement, Script, Span, TeamMemory, TestCase,
                           TestCondition, TestDataSet, TestResult, TestRun, WorkflowRun)
from app.db.session import session_scope
from app.llm.gateway import gateway, load_config
from app.llm.providers import get_provider
from app.mcp_client.gateway import mcp_gateway
from app.rag.graph import graph_for_requirement
from app.services import ops
from app.workflows import engine

router = APIRouter(prefix="/api")


def _row(o: Any, exclude: tuple = ()) -> dict:
    d = {c.name: getattr(o, c.name) for c in o.__table__.columns if c.name not in exclude}
    for k, v in d.items():
        if hasattr(v, "isoformat"):
            d[k] = v.isoformat()
    return d


# ------------------------------------------------------------------------------- config
@router.get("/config")
def config() -> dict:
    cfg = load_config()
    return {"demo_mode": settings.demo_mode, "project": settings.default_project,
            "allow_external_fallback": settings.allow_external_fallback, "atlassian_mode": settings.atlassian_mode,
            "providers": {p: get_provider(p).configured for p in ("genailab", "azure", "groq", "gemini")},
            "tiers": cfg["tiers"], "embeddings": cfg["embeddings"]}


# ------------------------------------------------------------------------------ stories
@router.get("/stories")
def stories(project: Optional[str] = None) -> list[dict]:
    project = project or settings.default_project
    with session_scope() as s:
        reqs = s.scalars(select(Requirement).where(Requirement.project == project).order_by(Requirement.external_id)).all()
        runs = s.scalars(select(WorkflowRun).where(WorkflowRun.workflow == "story_to_tests")
                         .order_by(WorkflowRun.started_at.desc())).all()
        latest = {}
        for r in runs:
            latest.setdefault(r.subject, r)
        out = []
        for r in reqs:
            lr = latest.get(r.external_id)
            out.append({**_row(r, ("description",)), "latest_run": _row(lr) if lr else None})
        return out


@router.get("/stories/{key}")
def story(key: str) -> dict:
    with session_scope() as s:
        r = s.scalar(select(Requirement).where(Requirement.external_id == key))
        if not r:
            raise HTTPException(404, "Story not found")
        runs = s.scalars(select(WorkflowRun).where(WorkflowRun.subject == key).order_by(WorkflowRun.started_at.desc())).all()
        issue = mcp_gateway.call("api", "jira.get_issue", {"key": key})
        asm = s.scalars(select(Assumption).where(Assumption.story_key == key).order_by(Assumption.created_at, Assumption.key)).all()
        return {"requirement": _row(r), "issue": issue, "runs": [_row(x) for x in runs],
                "assumptions": [_row(a) for a in asm]}


class AssumptionReview(BaseModel):
    statement: Optional[str] = None     # omit to confirm as is; send a different text to correct it
    user: str = "po"


@router.post("/assumptions/{asm_id}/review")
def review_assumption(asm_id: str, body: AssumptionReview, request: Request) -> dict:
    from app.agents import clarification
    from app.governance.roles import resolve_user
    try:
        return clarification.review_assumption(asm_id, body.statement, resolve_user(request, body.user))
    except KeyError:
        raise HTTPException(404, "Assumption not found")


@router.post("/stories/{key}/assumptions/confirm-all")
def confirm_all_assumptions(key: str, body: AssumptionReview, request: Request) -> dict:
    """Confirm every still-open assumption of a story in one click."""
    from app.agents import clarification
    from app.governance.roles import resolve_user
    user = resolve_user(request, body.user)
    with session_scope() as s:
        ids = [a.id for a in s.scalars(select(Assumption).where(Assumption.story_key == key, Assumption.status == "open"))]
    for i in ids:
        clarification.review_assumption(i, None, user)
    return {"ok": True, "confirmed": len(ids)}


@router.get("/admin/project-context")
def project_context() -> dict:
    from app.agents import clarification
    return {"file": str(clarification.CONTEXT_FILE), "context": clarification.load_project_context(),
            "decisions": clarification.decisions(settings.default_project), "max_blocking": clarification.MAX_BLOCKING}


class GenerateReq(BaseModel):
    automate: bool = False
    user: str = "tester"


@router.post("/stories/{key}/generate")
def generate(key: str, body: GenerateReq, request: Request) -> dict:
    from app.governance.roles import resolve_user
    user = resolve_user(request, body.user)
    with session_scope() as s:
        r = s.scalar(select(Requirement).where(Requirement.external_id == key))
        if not r:
            raise HTTPException(404, "Story not found (run ingestion first)")
        project = r.project
    run_id = engine.start("story_to_tests", project, key, {"story_key": key, "automate": body.automate}, user=user)
    return {"run_id": run_id}


@router.get("/coverage/{key}")
def coverage(key: str) -> dict:
    with session_scope() as s:
        r = s.scalar(select(Requirement).where(Requirement.external_id == key))
        if not r:
            raise HTTPException(404)
        run = s.scalar(select(WorkflowRun).where(WorkflowRun.subject == key, WorkflowRun.workflow == "story_to_tests")
                       .order_by(WorkflowRun.started_at.desc()))
        conds = s.scalars(select(TestCondition).where(TestCondition.run_id == run.id)).all() if run else []
        cases = s.scalars(select(TestCase).where(TestCase.run_id == run.id)).all() if run else []
        existing_cov: dict[str, str] = {}
        if run:
            crit = s.scalars(select(AgentRun).where(AgentRun.run_id == run.id, AgentRun.agent == "critic")
                             .order_by(AgentRun.started_at.desc())).first()
            for line in ((crit.output or {}).get("covered_by_existing", []) if crit else []):
                parts = line.split(" covered by existing ")
                if len(parts) == 2:
                    existing_cov[parts[0]] = parts[1].split(" ")[0] + " (existing)"
        rows = []
        for item in [*(a["id"] for a in r.acceptance_criteria), *(c.code for c in conds)]:
            covering = [c.case_key for c in cases if item in (c.covers or []) and c.status != "rejected"]
            if not covering and item in existing_cov:
                covering = [existing_cov[item]]
            rows.append({"item": item, "cases": covering, "covered": bool(covering)})
        return {"story": key, "matrix": rows, "graph": graph_for_requirement(key),
                "coverage_pct": round(100 * sum(x["covered"] for x in rows) / len(rows)) if rows else 0}


# --------------------------------------------------------------------------------- runs
@router.get("/runs")
def runs(workflow: Optional[str] = None, limit: int = 50) -> list[dict]:
    with session_scope() as s:
        q = select(WorkflowRun).order_by(WorkflowRun.started_at.desc()).limit(limit)
        if workflow:
            q = q.where(WorkflowRun.workflow == workflow)
        return [_row(r) for r in s.scalars(q)]


@router.get("/runs/{run_id}")
def run(run_id: str) -> dict:
    with session_scope() as s:
        wr = s.get(WorkflowRun, run_id)
        if not wr:
            raise HTTPException(404)
        return {
            "run": _row(wr),
            "approvals": [_row(a) for a in s.scalars(select(Approval).where(Approval.run_id == run_id).order_by(Approval.created_at))],
            "conditions": [_row(c) for c in s.scalars(select(TestCondition).where(TestCondition.run_id == run_id))],
            "cases": [_row(c) for c in s.scalars(select(TestCase).where(TestCase.run_id == run_id).order_by(TestCase.case_key))],
            "datasets": [_row(d) for d in s.scalars(select(TestDataSet).where(TestDataSet.run_id == run_id))],
            "scripts": [_row(x) for x in s.scalars(select(Script).where(Script.run_id == run_id))],
            "agent_runs": [_row(a, ("output",)) | {"output": a.output} for a in
                           s.scalars(select(AgentRun).where(AgentRun.run_id == run_id).order_by(AgentRun.started_at))],
            "failures": [_row(f) for f in s.scalars(select(Failure).where(Failure.workflow_run_id == run_id))],
            "defects": [_row(d) for d in s.scalars(select(Defect).join(Failure, Failure.id == Defect.failure_id)
                                                     .where(Failure.workflow_run_id == run_id))],
            "llm": {"calls": s.scalar(select(func.count()).select_from(LLMCall).where(LLMCall.run_id == run_id)) or 0,
                    "fallbacks": s.scalar(select(func.count()).select_from(LLMCall).where(LLMCall.run_id == run_id,
                                                                                       LLMCall.fallback_used.is_(True))) or 0},
        }


@router.get("/runs/{run_id}/trace")
def trace(run_id: str) -> dict:
    with session_scope() as s:
        spans = [_row(x) for x in s.scalars(select(Span).where(Span.run_id == run_id).order_by(Span.start))]
        calls = [_row(x) for x in s.scalars(select(LLMCall).where(LLMCall.run_id == run_id).order_by(LLMCall.created_at))]
    return {"spans": spans, "llm_calls": calls}


# ---------------------------------------------------------------------------- approvals
def _decorate(a: Approval, wr, user: str) -> dict:
    from app.governance.roles import can_decide
    ok, why = can_decide(user, a.gate, wr.created_by if wr else "")
    return {"can_decide": ok, "cannot_decide_reason": why, "started_by": wr.created_by if wr else "",
            "request": (a.payload or {}).get("review_request")}


@router.get("/approvals")
def approvals(request: Request, status: str = "pending") -> list[dict]:
    from app.governance.roles import resolve_user
    user = resolve_user(request)
    with session_scope() as s:
        q = select(Approval).order_by(Approval.created_at.desc())
        if status != "all":
            q = q.where(Approval.status == status)
        out = []
        for a in s.scalars(q):
            wr = s.get(WorkflowRun, a.run_id)
            out.append({**_row(a), "workflow": wr.workflow if wr else "", "subject": wr.subject if wr else "",
                        **_decorate(a, wr, user)})
        return out


@router.get("/approvals/{approval_id}")
def approval(approval_id: str, request: Request) -> dict:
    from app.governance.roles import resolve_user
    user = resolve_user(request)
    with session_scope() as s:
        a = s.get(Approval, approval_id)
        if not a:
            raise HTTPException(404)
        out = {**_row(a), **_decorate(a, s.get(WorkflowRun, a.run_id), user)}
        if a.gate == "review":
            out["cases"] = [_row(c) for c in s.scalars(select(TestCase).where(TestCase.run_id == a.run_id)
                                                       .order_by(TestCase.case_key))]
            out["datasets"] = [_row(d) for d in s.scalars(select(TestDataSet).where(TestDataSet.run_id == a.run_id))]
        return out


class RequestIn(BaseModel):
    note: str = ""


@router.post("/approvals/{approval_id}/request-approval")
def request_approval(approval_id: str, body: RequestIn, request: Request) -> dict:
    """A person who may not decide this gate (for example a tester on a code gate) asks someone who may.
    The approval stays pending; leads see the request in the Review queue. Nothing is pushed or changed here."""
    from app.governance.roles import resolve_user
    user = resolve_user(request)
    with session_scope() as s:
        a = s.get(Approval, approval_id)
        if not a:
            raise HTTPException(404)
        if a.status != "pending":
            raise HTTPException(409, "This approval is already decided.")
        wr = s.get(WorkflowRun, a.run_id)
        d = _decorate(a, wr, user)
        if d["can_decide"]:
            raise HTTPException(409, "You can decide this yourself, no request is needed.")
        existing = (a.payload or {}).get("review_request")
        if existing and existing.get("by") == user:
            return {"ok": True, "request": existing, "already": True}
        req = {"by": user, "at": utcnow().isoformat() + "Z", "note": body.note.strip()[:500]}
        a.payload = {**(a.payload or {}), "review_request": req}      # new dict so the JSON column is saved
        gate, run_id = a.gate, a.run_id
    audit(user, "approval_requested", approval_id, {"gate": gate, "note": req["note"]}, run_id=run_id)
    return {"ok": True, "request": req}


class Decision(BaseModel):
    status: str = "approved"            # approved | rejected | answered
    approve: bool = True
    answers: list[dict] = []            # clarify gate: [{id, answer}]
    proceed_with_assumptions: bool = False
    decisions: list[dict] = []          # review gate: [{case_key, decision: approve|edit|reject, edits, reason}]
    default: str = "approve"
    more: list[str] = []
    automate: bool = False
    category: Optional[str] = None      # low-confidence triage gate
    edits: dict = {}                    # bug gate edits
    comment: str = ""
    user: str = "tester"


@router.post("/approvals/{approval_id}/decide")
def decide(approval_id: str, d: Decision, request: Request) -> dict:
    from app.governance.roles import authorize_gate_or_403, resolve_user
    user = resolve_user(request, d.user)
    with session_scope() as s:
        a = s.get(Approval, approval_id)
        if not a:
            raise HTTPException(404)
        run_id, gate_name = a.run_id, a.gate
        wr = s.get(WorkflowRun, run_id)
        started_by = wr.created_by if wr else ""
    authorize_gate_or_403(user, gate_name, started_by, approval_id)
    try:
        engine.resume(run_id, approval_id, {**d.model_dump(), "user": user}, user=user)
    except ValueError as e:
        raise HTTPException(409, str(e))
    return {"ok": True, "run_id": run_id}


# ------------------------------------------------------------------------------- CI / triage
@router.post("/ci/sync")
def ci_sync(project: Optional[str] = None) -> dict:
    return ops.sync_ci(project or settings.default_project)


@router.get("/ci/runs")
def ci_runs() -> list[dict]:
    with session_scope() as s:
        out = []
        for tr in s.scalars(select(TestRun).order_by(TestRun.started_at.desc())):
            results = s.scalars(select(TestResult).where(TestResult.test_run_id == tr.id)).all()
            fails = {f.test_name: _row(f) for f in s.scalars(select(Failure).where(Failure.ci_run_id == tr.external_id))}
            out.append({**_row(tr), "results": [{**_row(r), "failure": fails.get(r.test_name)} for r in results]})
        q = {q.test_name: _row(q) for q in s.scalars(select(QuarantinedTest))}
    return [{**r, "quarantined": q} for r in out]


class TriageReq(BaseModel):
    ci_run_id: str
    test: Optional[str] = None
    user: str = "tester"


@router.post("/ci/triage")
def triage_endpoint(body: TriageReq, request: Request) -> dict:
    from app.governance.roles import resolve_user
    return triage(body, resolve_user(request, body.user))


def triage(body: TriageReq, user: str = "") -> dict:
    project = settings.default_project
    tests = [body.test] if body.test else [
        t["test"] for t in mcp_gateway.call("api", "ci.get_run", {"run_id": body.ci_run_id}).get("results", [])
        if t["status"] == "failed"]
    ids = [engine.start("failure_triage", project, t, {"ci_run_id": body.ci_run_id, "test": t}, user=user or body.user)
           for t in tests]
    return {"run_ids": ids}


@router.post("/webhooks/ci")
def ci_webhook(body: dict) -> dict:
    """CI calls this when a pipeline finishes: sync results and triage every failure automatically."""
    project = settings.default_project
    ops.sync_ci(project)
    run_id = body.get("run_id")
    if body.get("status") == "failed" and run_id:
        return triage(TriageReq(ci_run_id=run_id, user="ci-webhook"))
    return {"ok": True}


@router.post("/webhooks/jira")
def jira_webhook(body: dict) -> dict:
    """Jira calls this on issue updates: re-index the issue; start test design when a story is Ready for QA."""
    from app.rag.ingest import ingest_issue
    key = body.get("issue_key") or body.get("key")
    if not key:
        raise HTTPException(400, "issue_key required")
    res = ingest_issue(settings.default_project, key)
    started = None
    if body.get("status") == "Ready for QA":
        started = engine.start("story_to_tests", settings.default_project, key, {"story_key": key}, user="jira-webhook",
                               trigger="webhook")
    return {"reindexed": res, "run_id": started}


# ------------------------------------------------------------------- impact / insights / ask
class ImpactReq(BaseModel):
    base: str = "HEAD~1"
    head: str = "HEAD"


@router.post("/impact")
def impact(body: ImpactReq) -> dict:
    return ops.run_impact(settings.default_project, body.base, body.head)


@router.get("/insights")
def insights() -> dict:
    return ops.compute_metrics(settings.default_project)


@router.post("/insights/report")
def insights_report() -> dict:
    return ops.insights_report(settings.default_project)


class AskReq(BaseModel):
    question: str


@router.post("/ask")
def ask(body: AskReq) -> dict:
    from app.core.observability import RunContext, run_context
    with run_context(RunContext(run_id="ask", project=settings.default_project, workflow="ask_qa")):
        return AskQA(settings.default_project).answer(body.question)


class VoiceReq(BaseModel):
    filename: str = "note.webm"
    data_base64: str = ""
    transcript: str = ""


@router.post("/voice-bug")
def voice_bug(body: VoiceReq) -> dict:
    """Voice bug report: Whisper (GenAI Lab) transcribes the note, then the Bug Reporter drafts a bug."""
    text = body.transcript or gateway.transcribe(body.filename, base64.b64decode(body.data_base64 or b""))
    ev = {"test": "voice-report", "ci_run_id": "manual", "error": text, "log_tail": "", "history": [], "changed_files": [],
          "commits": [], "diff": ""}
    rep = BugReporter(settings.default_project).draft(ev, {"category": "product_bug", "explanation": "Reported by tester"})
    return {"transcript": text, "draft": rep.model_dump()}


# ------------------------------------------------------------------------------- defects
@router.get("/defects")
def defects() -> list[dict]:
    with session_scope() as s:
        return [_row(d) for d in s.scalars(select(Defect).order_by(Defect.created_at.desc()))]


@router.post("/defects/{key}/fixed")
def defect_fixed(key: str) -> dict:
    return ops.retest_on_fix(settings.default_project, key)


@router.post("/ingest")
def ingest() -> dict:
    from app.rag.ingest import ingest_all
    return ingest_all(settings.default_project)


# ------------------------------------------------------------------------------- admin
@router.get("/admin/agents")
def admin_agents() -> list[dict]:
    with session_scope() as s:
        settings_map = {a.agent: a for a in s.scalars(select(AgentSetting))}
        stats = {r[0]: r for r in s.execute(select(AgentRun.agent, func.count(), func.sum(AgentRun.tokens_in + AgentRun.tokens_out),
                                                   func.sum(case((AgentRun.status == "error", 1), else_=0)),
                                                   func.avg(AgentRun.latency_ms)).group_by(AgentRun.agent))}
    out = []
    for sp in list_specs():
        st = settings_map.get(sp.agent)
        row = stats.get(sp.agent)
        out.append({**sp.__dict__, "enabled": st.enabled if st else True,
                    "autonomy_effective": (st.autonomy if st and st.autonomy else sp.autonomy),
                    "runs": row[1] if row else 0, "tokens": int(row[2] or 0) if row else 0,
                    "errors": int(row[3] or 0) if row else 0, "avg_latency_ms": int(row[4] or 0) if row else 0})
    return out


class AgentPatch(BaseModel):
    enabled: Optional[bool] = None
    autonomy: Optional[str] = None
    daily_token_budget: Optional[int] = Field(default=None, ge=0, le=100_000_000)      # 0 removes the budget


@router.patch("/admin/agents/{name}")
def patch_agent(name: str, body: AgentPatch, request: Request) -> dict:
    from app.core.observability import audit
    from app.governance.policy import LEVELS, level_ok, max_autonomy_for
    from app.governance.roles import require_role
    user = require_role(request, "admin_actions")
    if body.autonomy is not None:
        if body.autonomy not in LEVELS:
            raise HTTPException(422, f"autonomy must be one of {', '.join(LEVELS)}")
        if not level_ok(body.autonomy, max_autonomy_for(name)):
            raise HTTPException(422, f"policy allows at most {max_autonomy_for(name)} for {name}")
    with session_scope() as s:
        st = s.get(AgentSetting, name) or AgentSetting(agent=name)
        if body.enabled is not None:
            st.enabled = body.enabled
        if body.autonomy is not None:
            st.autonomy = body.autonomy
        if body.daily_token_budget is not None:
            st.max_tokens = body.daily_token_budget or None
        s.merge(st)
    audit(user, "agent_settings_changed", name, body.model_dump(exclude_none=True))
    return {"ok": True}


@router.get("/admin/llm")
def admin_llm(limit: int = 100) -> dict:
    with session_scope() as s:
        calls = [_row(c) for c in s.scalars(select(LLMCall).order_by(LLMCall.created_at.desc()).limit(limit))]
        by = s.execute(select(LLMCall.provider, LLMCall.model, func.count(), func.sum(case((LLMCall.fallback_used.is_(True), 1), else_=0)),
                              func.sum(LLMCall.tokens_in), func.sum(LLMCall.tokens_out), func.sum(LLMCall.cost_usd),
                              func.avg(LLMCall.latency_ms), func.sum(case((LLMCall.cache_hit.is_(True), 1), else_=0)),
                              func.sum(case((LLMCall.status == "error", 1), else_=0)))
                       .group_by(LLMCall.provider, LLMCall.model)).all()
    return {"calls": calls, "by_model": [
        {"provider": r[0], "model": r[1], "calls": r[2], "fallbacks": int(r[3] or 0), "tokens_in": int(r[4] or 0),
         "tokens_out": int(r[5] or 0), "cost_usd": round(r[6] or 0, 4), "avg_latency_ms": int(r[7] or 0),
         "cache_hits": int(r[8] or 0), "errors": int(r[9] or 0)} for r in by]}


@router.get("/admin/audit")
def admin_audit(limit: int = 200) -> list[dict]:
    with session_scope() as s:
        return [_row(a) for a in s.scalars(select(AuditEvent).order_by(AuditEvent.ts.desc()).limit(limit))]


@router.get("/admin/guardrails")
def admin_guardrails(limit: int = 200) -> dict:
    with session_scope() as s:
        events = [_row(g) for g in s.scalars(select(GuardrailEvent).order_by(GuardrailEvent.ts.desc()).limit(limit))]
        counts = s.execute(select(GuardrailEvent.layer, GuardrailEvent.rule, GuardrailEvent.outcome, func.count())
                           .group_by(GuardrailEvent.layer, GuardrailEvent.rule, GuardrailEvent.outcome)).all()
    return {"events": events, "counts": [{"layer": c[0], "rule": c[1], "outcome": c[2], "count": c[3]} for c in counts]}


@router.get("/admin/memory")
def admin_memory() -> list[dict]:
    with session_scope() as s:
        return [_row(m) for m in s.scalars(select(TeamMemory).order_by(TeamMemory.created_at.desc()))]


class MemoryPatch(BaseModel):
    content: Optional[str] = None
    active: Optional[bool] = None


@router.patch("/admin/memory/{mem_id}")
def patch_memory(mem_id: str, body: MemoryPatch, request: Request) -> dict:
    from app.governance.roles import require_role
    require_role(request, "admin_actions")
    with session_scope() as s:
        m = s.get(TeamMemory, mem_id)
        if not m:
            raise HTTPException(404)
        if body.content is not None:
            m.content = body.content
        if body.active is not None:
            m.active = body.active
    return {"ok": True}


@router.get("/admin/evals")
def admin_evals() -> list[dict]:
    with session_scope() as s:
        return [_row(e) for e in s.scalars(select(EvalResult).order_by(EvalResult.ts.desc()).limit(200))]


@router.get("/admin/evals/trend")
def admin_evals_trend(points: int = 30, days: int = 180) -> dict:
    """Per-metric history from eval_results, oldest first, for the trend column on the Evals page."""
    points = max(2, min(points, 100))
    since = utcnow() - timedelta(days=max(1, min(days, 730)))
    with session_scope() as s:
        rows = list(s.scalars(select(EvalResult).where(EvalResult.ts >= since).order_by(EvalResult.ts.asc()).limit(50000)))
    by: dict[str, list[EvalResult]] = {}
    for r in rows:
        by.setdefault(r.metric, []).append(r)
    out = []
    for metric, rs in sorted(by.items()):
        rs = rs[-points:]
        low = metric.endswith("_max")                      # lower is better for *_max metrics
        last, prev = rs[-1], (rs[-2] if len(rs) > 1 else None)
        delta = round(last.value - prev.value, 4) if prev else None
        worse = delta is not None and (delta > 0 if low else delta < 0)
        out.append({"metric": metric, "suite": metric.split(".")[0], "lower_is_better": low, "threshold": last.threshold,
                    "latest": last.value, "previous": prev.value if prev else None, "delta": delta,
                    "trend": "new" if prev is None else "same" if abs(delta or 0) < 0.005 else "worse" if worse else "better",
                    "regressed": bool(worse and abs(delta or 0) >= 0.05), "passed": bool(last.passed), "runs": len(rs), "ts": last.ts.isoformat(),
                    "series": [{"ts": r.ts.isoformat(), "value": r.value, "passed": bool(r.passed)} for r in rs]})
    return {"metrics": out}


@router.get("/admin/knowledge")
def admin_knowledge() -> dict:
    with session_scope() as s:
        rows = s.execute(select(KnowledgeChunk.source_type, KnowledgeChunk.embed_model, func.count())
                         .group_by(KnowledgeChunk.source_type, KnowledgeChunk.embed_model)).all()
    return {"chunks": [{"type": r[0], "embed_model": r[1], "count": r[2]} for r in rows]}


@router.get("/admin/notifications")
def notifications() -> list[dict]:
    return mcp_gateway.call("api", "slack.list_messages", {}).get("messages", [])


@router.get("/admin/mcp")
def admin_mcp() -> dict:
    return mcp_gateway.list_tools()
