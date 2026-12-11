"""REST API used by the web app."""
from __future__ import annotations

import base64
from datetime import timedelta
from typing import Any, Literal, Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import case, func, select

from app.agents.ops_agents import AskQA, BugReporter
from app.db.base import utcnow
from app.agents.registry import list_specs
from app.core.config import settings
from app.core.observability import audit
from app.db.models import (AgentRun, Assumption, AgentSetting, Approval, AuditEvent, CaseCodeRef, Defect, EvalResult, Failure,
                           GuardrailEvent, KnowledgeChunk, LLMCall, QuarantinedTest, Requirement, Script, Span, TeamMemory, TestCase,
                           TestCondition, TestDataSet, TestResult, TestRun, WorkflowRun)
from app.db.session import session_scope
from app.llm.gateway import gateway, load_config
from app.llm.providers import get_provider
from app.mcp_client.gateway import mcp_gateway
from app.rag.graph import graph_for_requirement
from app.services import app_settings, assignments, health, my_work, ops, po_replies, story_code
from app.workflows import engine
from app.workspaces import context as wsx

router = APIRouter(prefix="/api")


def _requirement(s, key: str) -> Requirement:
    """A story, only if it belongs to a workspace the caller may see."""
    r = s.scalar(select(Requirement).where(Requirement.external_id == key))
    if not r:
        raise HTTPException(404, "Story not found")
    wsx.check(r.project, "Story not found")
    return r


def _run_in_scope(s, run_id: str) -> WorkflowRun:
    wr = s.get(WorkflowRun, run_id)
    if not wr:
        raise HTTPException(404, "Run not found")
    wsx.check(wr.project, "Run not found")
    return wr


def _approval_in_scope(s, approval_id: str) -> tuple[Approval, WorkflowRun]:
    a = s.get(Approval, approval_id)
    if not a:
        raise HTTPException(404, "Approval not found")
    return a, _run_in_scope(s, a.run_id)


def _row(o: Any, exclude: tuple = ()) -> dict:
    d = {c.name: getattr(o, c.name) for c in o.__table__.columns if c.name not in exclude}
    for k, v in d.items():
        if hasattr(v, "isoformat"):
            d[k] = v.isoformat()
    return d


# ------------------------------------------------------------------------------- config
@router.get("/config")
def config() -> dict:
    from app.connections import store as connections
    from app.guardrails.input_guards import names_are_redacted
    cfg = load_config()
    acc = wsx.access()
    return {"project": (acc.active if acc else "") or "",
            "allow_external_fallback": settings.allow_external_fallback, "names_redacted": names_are_redacted(),
            "jira_connected": connections.jira_connected(), "github_connected": connections.github_connected(),
            "providers": {p: get_provider(p).configured for p in ("genailab", "azure", "groq", "gemini")},
            "tiers": cfg["tiers"], "embeddings": cfg["embeddings"]}


# ------------------------------------------------------------------------------ stories
@router.get("/stories")
def stories() -> list[dict]:
    project = wsx.current()
    with session_scope() as s:
        reqs = s.scalars(select(Requirement).where(Requirement.project == project).order_by(Requirement.external_id)).all()
        runs = s.scalars(select(WorkflowRun).where(WorkflowRun.workflow == "story_to_tests", WorkflowRun.project == project)
                         .order_by(WorkflowRun.started_at.desc())).all()
        latest = {}
        for r in runs:
            latest.setdefault(r.subject, r)
        assigned = assignments.for_project(project)
        out = []
        for r in reqs:
            lr = latest.get(r.external_id)
            out.append({**_row(r, ("description",)), "latest_run": _row(lr) if lr else None,
                        "assignment": assignments.public(assigned.get(r.external_id))})
        return out


@router.get("/my-work")
def my_work_list(request: Request) -> list[dict]:
    from app.governance.roles import resolve_user
    return my_work.items(wsx.current(), resolve_user(request))


@router.get("/people")
def people() -> list[dict]:
    return assignments.people(wsx.current())


class AssignmentIn(BaseModel):
    assignee: Optional[str] = Field(default=None, max_length=80)      # null: follow Jira
    due: Optional[str] = Field(default=None, max_length=10)


@router.put("/stories/{key}/assignment")
def assign_story(key: str, body: AssignmentIn, request: Request) -> dict:
    from app.governance.roles import require_role
    user = require_role(request, "assigners")
    try:
        return assignments.change(wsx.current(), key, body.assignee, body.due, user)
    except assignments.AssignmentError as e:
        raise HTTPException(e.status, str(e))


@router.get("/stories/{key}")
def story(key: str) -> dict:
    with session_scope() as s:
        r = _requirement(s, key)
        runs = s.scalars(select(WorkflowRun).where(WorkflowRun.subject == key, WorkflowRun.project == r.project)
                         .order_by(WorkflowRun.started_at.desc())).all()
        with wsx.use(r.project):
            issue = mcp_gateway.call("api", "jira.get_issue", {"key": key})
        asm = s.scalars(select(Assumption).where(Assumption.story_key == key, Assumption.project == r.project)
                        .order_by(Assumption.created_at, Assumption.key)).all()
        return {"requirement": _row(r), "issue": issue, "runs": [_row(x) for x in runs],
                "assumptions": [_row(a) for a in asm],
                "assignment": assignments.public(assignments.for_project(r.project).get(key))}


class AssumptionReview(BaseModel):
    statement: Optional[str] = None     # omit to confirm as is; send a different text to correct it
    user: str = "po"


@router.post("/assumptions/{asm_id}/review")
def review_assumption(asm_id: str, body: AssumptionReview, request: Request) -> dict:
    from app.agents import clarification
    from app.governance.roles import resolve_user
    with session_scope() as s:
        asm = s.get(Assumption, asm_id)
        if asm is not None:
            wsx.check(asm.project, "Assumption not found")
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
        project = _requirement(s, key).project
        ids = [a.id for a in s.scalars(select(Assumption).where(Assumption.story_key == key, Assumption.project == project,
                                                               Assumption.status == "open"))]
    for i in ids:
        clarification.review_assumption(i, None, user)
    return {"ok": True, "confirmed": len(ids)}


@router.get("/admin/project-context")
def project_context() -> dict:
    from app.agents import clarification
    path = clarification.context_file()
    return {"file": str(path) if path and path.is_file() else "", "context": clarification.load_project_context(),
            "decisions": clarification.decisions(wsx.current()), "max_blocking": clarification.MAX_BLOCKING}


class GenerateReq(BaseModel):
    user: str = "tester"


@router.post("/stories/{key}/generate")
def generate(key: str, body: GenerateReq, request: Request) -> dict:
    from app.governance.roles import resolve_user
    user = resolve_user(request, body.user)
    with session_scope() as s:
        project = _requirement(s, key).project
    run_id = engine.start("story_to_tests", project, key, {"story_key": key}, user=user)
    return {"run_id": run_id}


class AutomateReq(BaseModel):
    user: str = "tester"
    case_ids: Optional[list[str]] = Field(default=None, min_length=1, max_length=50)


@router.post("/stories/{key}/automate")
def automate_story(key: str, body: AutomateReq, request: Request) -> dict:
    """Write automation for the chosen cases of the story (or the next batch of manual ones). The scripts are reviewed
    before anything is committed."""
    from app.governance.roles import resolve_user
    from app.testing.library import LibraryError
    from app.workflows import automation
    user = resolve_user(request, body.user)
    with session_scope() as s:
        project = _requirement(s, key).project
    try:
        run_id, n = automation.begin(project, key, user, case_ids=body.case_ids)
    except LibraryError as e:
        raise HTTPException(e.status, str(e))
    return {"run_id": run_id, "cases": n}


def _story_code_view(project: str, key: str) -> dict:
    changes, error = story_code.find(project, key)
    pick = story_code.chosen(project, key)
    using = pick and pick["kind"] != "none"
    return {"changes": changes, "error": error, "chosen": pick,
            "status": f"Using {story_code.label(pick)}" if using else story_code.NOT_AVAILABLE}


@router.get("/stories/{key}/code")
def story_changes(key: str) -> dict:
    """The pull requests and branches that name this story, and which one the tester picked."""
    with session_scope() as s:
        project = _requirement(s, key).project
    return _story_code_view(project, key)


class StoryCodeIn(BaseModel):
    commit: str = Field(default="", max_length=64)          # '' = there is no new code


@router.put("/stories/{key}/code")
def choose_story_code(key: str, body: StoryCodeIn, request: Request) -> dict:
    from app.governance.roles import resolve_user
    user = resolve_user(request)
    with session_scope() as s:
        project = _requirement(s, key).project
    try:
        story_code.choose(project, key, body.commit, user)
    except story_code.StoryCodeError as e:
        raise HTTPException(e.status, str(e))
    return _story_code_view(project, key)


@router.get("/stories/{key}/automation")
def automation_suggestion(key: str) -> dict:
    """The story's manual cases, each with whether it is worth automating and why."""
    from app.testing import automation_choice
    from app.workflows import automation
    with session_scope() as s:
        project = _requirement(s, key).project
    return {"batch": automation.BATCH, "cases": automation_choice.suggest(automation.candidates(project, key), automation.BATCH)}


@router.get("/coverage/{key}")
def coverage(key: str) -> dict:
    with session_scope() as s:
        r = _requirement(s, key)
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
    project = wsx.current()
    with session_scope() as s:
        q = select(WorkflowRun).where(WorkflowRun.project == project).order_by(WorkflowRun.started_at.desc()).limit(max(1, min(limit, 200)))
        if workflow:
            q = q.where(WorkflowRun.workflow == workflow)
        return [_row(r) for r in s.scalars(q)]


@router.get("/runs/{run_id}")
def run(run_id: str) -> dict:
    with session_scope() as s:
        wr = _run_in_scope(s, run_id)
        return {
            "run": _row(wr),
            "approvals": [_row(a) for a in s.scalars(select(Approval).where(Approval.run_id == run_id).order_by(Approval.created_at))],
            "conditions": [_row(c) for c in s.scalars(select(TestCondition).where(TestCondition.run_id == run_id))],
            "cases": _cases(s, run_id),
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


def _cases(s, run_id: str) -> list[dict]:
    """A run's test cases, each with the code it was designed against."""
    refs: dict[str, list[dict]] = {}
    for r in s.scalars(select(CaseCodeRef).where(CaseCodeRef.run_id == run_id).order_by(CaseCodeRef.path, CaseCodeRef.start_line)):
        refs.setdefault(r.case_key, []).append({"path": r.path, "start_line": r.start_line, "end_line": r.end_line, "symbol": r.symbol})
    return [{**_row(c), "code_refs": refs.get(c.case_key, [])}
            for c in s.scalars(select(TestCase).where(TestCase.run_id == run_id).order_by(TestCase.case_key))]


@router.get("/runs/{run_id}/trace")
def trace(run_id: str) -> dict:
    with session_scope() as s:
        _run_in_scope(s, run_id)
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
    project = wsx.current()
    with session_scope() as s:
        q = select(Approval).order_by(Approval.created_at.desc())
        if status != "all":
            q = q.where(Approval.status == status)
        out = []
        for a in s.scalars(q):
            wr = s.get(WorkflowRun, a.run_id)
            if not wr or wr.project != project:
                continue
            out.append({**_row(a), "workflow": wr.workflow if wr else "", "subject": wr.subject if wr else "",
                        **_decorate(a, wr, user)})
        return out


@router.get("/approvals/{approval_id}")
def approval(approval_id: str, request: Request) -> dict:
    from app.governance.roles import resolve_user
    user = resolve_user(request)
    with session_scope() as s:
        a, wr = _approval_in_scope(s, approval_id)
        out = {**_row(a), **_decorate(a, wr, user)}
        if a.gate == "review":
            out["cases"] = _cases(s, a.run_id)
            out["datasets"] = [_row(d) for d in s.scalars(select(TestDataSet).where(TestDataSet.run_id == a.run_id))]
        return out


@router.post("/approvals/{approval_id}/ask-po")
def ask_po(approval_id: str, request: Request) -> dict:
    """Post the questions on the Jira story and keep them open for the reply."""
    from app.governance.roles import authorize_gate_or_403, resolve_user
    user = resolve_user(request)
    with session_scope() as s:
        a, wr = _approval_in_scope(s, approval_id)
        gate_name, started_by = a.gate, wr.created_by
    authorize_gate_or_403(user, gate_name, started_by, approval_id)
    try:
        return po_replies.ask(approval_id, user)
    except po_replies.ReplyError as e:
        raise HTTPException(e.status, str(e))


@router.get("/approvals/{approval_id}/replies")
def replies(approval_id: str) -> dict:
    with session_scope() as s:
        _approval_in_scope(s, approval_id)
    try:
        return po_replies.read(approval_id)
    except po_replies.ReplyError as e:
        raise HTTPException(e.status, str(e))


class RequestIn(BaseModel):
    note: str = ""


@router.post("/approvals/{approval_id}/request-approval")
def request_approval(approval_id: str, body: RequestIn, request: Request) -> dict:
    """A person who may not decide this gate (for example a tester on a code gate) asks someone who may.
    The approval stays pending; leads see the request in the Review queue. Nothing is pushed or changed here."""
    from app.governance.roles import resolve_user
    user = resolve_user(request)
    with session_scope() as s:
        a, wr = _approval_in_scope(s, approval_id)
        if a.status != "pending":
            raise HTTPException(409, "This approval is already decided.")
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
    status: Optional[Literal["approved", "rejected", "answered"]] = None      # answered: clarify gate only
    approve: Optional[bool] = None
    answers: list[dict] = []            # clarify gate: [{id, answer}]
    proceed_with_assumptions: bool = False
    decisions: list[dict] = []          # review gate: [{case_key, decision: approve|edit|reject, edits, reason}]
    more: list[str] = []
    post_comment: bool = False          # clarify / review gate: also post the comment shown on the Jira story
    category: Optional[str] = None      # low-confidence triage gate
    edits: dict = {}                    # bug gate edits
    title: Optional[str] = None         # publish_pr gate: the reviewer's edited pull request title and description
    body: Optional[str] = None
    comment: str = ""
    user: str = "tester"

    @model_validator(mode="after")
    def _say_which(self):
        """Nothing is approved by default. A "no" in either field is a no."""
        if self.approve is False or self.status == "rejected":
            self.status, self.approve = "rejected", False
        elif self.status is None and self.approve is not True:
            raise ValueError("Say whether you approve or reject this.")
        else:
            self.status, self.approve = self.status or "approved", True
        return self


@router.post("/approvals/{approval_id}/decide")
def decide(approval_id: str, d: Decision, request: Request) -> dict:
    from app.governance.roles import authorize_gate_or_403, resolve_user
    user = resolve_user(request, d.user)
    with session_scope() as s:
        a, wr = _approval_in_scope(s, approval_id)
        run_id, gate_name, started_by = a.run_id, a.gate, wr.created_by
    authorize_gate_or_403(user, gate_name, started_by, approval_id)
    if d.status == "answered" and gate_name != "clarify":
        raise HTTPException(422, "Only the clarify gate can be 'answered'; approve or reject this one.")
    if gate_name == "review" and d.status != "rejected" and not d.more:
        if not any(x.get("decision") in ("approve", "edit", "reject") and x.get("case_key") for x in d.decisions):
            raise HTTPException(422, "Approve, edit or reject at least one test case.")
    try:
        engine.resume(run_id, approval_id, {**d.model_dump(), "user": user}, user=user)
    except ValueError as e:
        raise HTTPException(409, str(e))
    return {"ok": True, "run_id": run_id}


# ------------------------------------------------------------------------------- CI / triage
@router.post("/ci/sync")
def ci_sync() -> dict:
    return ops.sync_ci(wsx.current())


@router.get("/ci/runs")
def ci_runs() -> list[dict]:
    project = wsx.current()
    with session_scope() as s:
        out = []
        for tr in s.scalars(select(TestRun).where(TestRun.project == project).order_by(TestRun.started_at.desc())):
            results = s.scalars(select(TestResult).where(TestResult.test_run_id == tr.id)).all()
            fails = {f.test_name: _row(f) for f in s.scalars(select(Failure).where(Failure.ci_run_id == tr.external_id,
                                                                                  Failure.project == project))}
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
    return triage(body, resolve_user(request, body.user), wsx.current())


def triage(body: TriageReq, user: str, project: str) -> dict:
    if body.test:
        tests = [body.test]
    else:
        with wsx.use(project):
            tests = [t["test"] for t in mcp_gateway.call("api", "ci.get_run", {"run_id": body.ci_run_id}).get("results", [])
                     if t["status"] == "failed"]
    ids = [engine.start("failure_triage", project, t, {"ci_run_id": body.ci_run_id, "test": t}, user=user or body.user)
           for t in tests]
    return {"run_ids": ids}


# ------------------------------------------------------------------- impact / insights / ask
class ImpactReq(BaseModel):
    base: str = "HEAD~1"
    head: str = "HEAD"


@router.post("/impact")
def impact(body: ImpactReq) -> dict:
    return ops.run_impact(wsx.current(), body.base, body.head)


@router.get("/notices")
def notices_list() -> list[dict]:
    from app.services import notices
    return notices.recent(wsx.current())


@router.get("/insights")
def insights() -> dict:
    return ops.compute_metrics(wsx.current())


@router.post("/insights/report")
def insights_report() -> dict:
    return ops.insights_report(wsx.current())


class AskReq(BaseModel):
    question: str


@router.post("/ask")
def ask(body: AskReq) -> dict:
    from app.core.observability import RunContext, run_context
    project = wsx.current()
    with run_context(RunContext(run_id="ask", project=project, workflow="ask_qa")):
        return AskQA(project).answer(body.question)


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
    project = wsx.current()
    with wsx.use(project):
        rep = BugReporter(project).draft(ev, {"category": "product_bug", "explanation": "Reported by tester"})
    return {"transcript": text, "draft": rep.model_dump()}


# ------------------------------------------------------------------------------- defects
@router.get("/defects")
def defects() -> list[dict]:
    project = wsx.current()
    with session_scope() as s:
        return [_row(d) for d in s.scalars(select(Defect).where(Defect.project == project).order_by(Defect.created_at.desc()))]


@router.post("/defects/{key}/fixed")
def defect_fixed(key: str, request: Request) -> dict:
    from app.governance.roles import require_role
    require_role(request, "release_approvers")                # re-runs CI jobs
    project = wsx.current()
    with session_scope() as s:
        if not s.scalar(select(Defect.id).where(Defect.external_id == key, Defect.project == project)):
            raise HTTPException(404, "Defect not found in this workspace")
    return ops.retest_on_fix(project, key)


# ------------------------------------------------------------------------------- admin
@router.get("/problems")
def problems() -> list[dict]:
    """What has gone wrong that someone in this workspace should know about."""
    return health.problems(wsx.current())


@router.get("/admin/health")
def admin_health(request: Request) -> dict:
    from app.governance.roles import require_role
    require_role(request, "admin_actions")
    return health.report()


@router.get("/admin/settings")
def read_settings(request: Request) -> list[dict]:
    from app.governance.roles import require_role
    require_role(request, "admin_actions")
    return app_settings.listing()


class SettingsIn(BaseModel):
    values: dict[str, Any]


@router.put("/admin/settings")
def save_settings(body: SettingsIn, request: Request) -> list[dict]:
    from app.governance.roles import require_role
    user = require_role(request, "admin_actions")
    try:
        return app_settings.save(body.values, user)
    except app_settings.SettingsError as e:
        raise HTTPException(422, str(e))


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
                    "runs": row[1] if row else 0, "tokens": int(row[2] or 0) if row else 0,
                    "errors": int(row[3] or 0) if row else 0, "avg_latency_ms": int(row[4] or 0) if row else 0})
    return out


class AgentPatch(BaseModel):
    enabled: Optional[bool] = None
    daily_token_budget: Optional[int] = Field(default=None, ge=0, le=100_000_000)      # 0 removes the budget


@router.patch("/admin/agents/{name}")
def patch_agent(name: str, body: AgentPatch, request: Request) -> dict:
    from app.core.observability import audit
    from app.governance.roles import require_role
    user = require_role(request, "admin_actions")
    with session_scope() as s:
        st = s.get(AgentSetting, name) or AgentSetting(agent=name)
        if body.enabled is not None:
            st.enabled = body.enabled
        if body.daily_token_budget is not None:
            st.max_tokens = body.daily_token_budget or None
        s.merge(st)
    audit(user, "agent_settings_changed", name, body.model_dump(exclude_none=True))
    return {"ok": True}


@router.get("/admin/llm")
def admin_llm(request: Request, limit: int = 100) -> dict:
    from app.governance.roles import require_role
    require_role(request, "admin_actions")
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


@router.get("/admin/observability")
def observability_panel(request: Request, days: int = 7, all: bool = False) -> dict:
    """Operations → Observability: model and tool health from QAForge's own records, and the Azure export."""
    from app.reporting import metrics
    if all:
        from app.governance.roles import require_role
        require_role(request, "admin_actions")                # figures of every workspace
    days = max(1, min(days, 90))
    insights = next(x for x in metrics.azure(days) if x["name"] == "Application Insights")
    return {"area": metrics.observe(days, wsx.current(), everything=all), "azure": insights}


@router.post("/admin/observability/test")
def observability_test(request: Request) -> dict:
    from app.core import observability
    from app.governance.roles import require_role
    user = require_role(request, "admin_actions")
    out = observability.test_appinsights()
    audit(user, "observability_tested", "application_insights", {"ok": out["ok"]})
    return out


@router.get("/admin/audit")
def admin_audit(request: Request, limit: int = 200) -> list[dict]:
    from app.governance.roles import require_role
    require_role(request, "admin_actions")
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
    project = wsx.current()
    with session_scope() as s:
        return [_row(m) for m in s.scalars(select(TeamMemory).where(TeamMemory.project == project).order_by(TeamMemory.created_at.desc()))]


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
        wsx.check(m.project)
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
    project = wsx.current()
    with session_scope() as s:
        rows = s.execute(select(KnowledgeChunk.source_type, KnowledgeChunk.embed_model, func.count())
                         .where(KnowledgeChunk.project == project)
                         .group_by(KnowledgeChunk.source_type, KnowledgeChunk.embed_model)).all()
    return {"chunks": [{"type": r[0], "embed_model": r[1], "count": r[2]} for r in rows]}


@router.get("/admin/mcp")
def admin_mcp() -> dict:
    return mcp_gateway.list_tools()
