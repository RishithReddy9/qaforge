"""My work, notices, assignments, story progress, workspace settings, health details and test cycles."""
from __future__ import annotations

import hashlib
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select, text

from app.core.observability import audit
from app.db.models import Approval, Assignment, ConfirmedReply, NoticeRead, Requirement, StoryCode, WorkflowRun
from app.db.session import session_scope
from app.governance.roles import require_role, resolve_user
from app.testing.library import LibraryError
from app.work import cycles, notices, pulls, service, settings as work_settings, story_code
from app.workspaces import context as wsx

router = APIRouter(prefix="/api")
LEADS = "release_approvers"          # lead and admin


def _story(key: str) -> str:
    """The current workspace, after checking the story belongs to it."""
    project = wsx.current()
    with session_scope() as s:
        if not s.scalar(select(Requirement.id).where(Requirement.external_id == key, Requirement.project == project)):
            raise HTTPException(404, "Story not found")
    return project


def _wrap(fn, *a):
    try:
        return fn(*a)
    except (cycles.CycleError, LibraryError) as e:
        raise HTTPException(e.status, str(e))


# ------------------------------------------------------------------------------------------------ my work
@router.get("/work/mine")
def mine(request: Request) -> dict:
    user, project = resolve_user(request), wsx.current()
    return {"items": service.mine(project, user), "notices": notices.for_user(project, user), "problems": service.problems(project)}


@router.post("/work/notices/{notice_id}/read")
def read_notice(notice_id: str, request: Request) -> dict:
    with session_scope() as s:
        s.merge(NoticeRead(notice_id=notice_id[:40], username=resolve_user(request)))
    return {"ok": True}


@router.get("/work/assignments")
def assignments() -> list[dict]:
    with session_scope() as s:
        return [{"story_key": a.story_key, "assignee": a.assignee, "due_date": a.due_date}
                for a in s.scalars(select(Assignment).where(Assignment.project == wsx.current()))]


class AssignIn(BaseModel):
    assignee: str = Field(default="", max_length=80)
    due_date: str = Field(default="", max_length=20)


@router.put("/work/assignments/{story_key}")
def assign(story_key: str, body: AssignIn, request: Request) -> dict:
    user = require_role(request, LEADS)
    project = _story(story_key)
    service.assign(project, story_key, body.assignee, body.due_date)
    audit(user, "story_assigned", story_key, body.model_dump())
    return {"ok": True}


@router.get("/work/stories/{key}/status")
def status(key: str) -> dict:
    return service.story_status(_story(key), key)


# ------------------------------------------------------------------------------- product owner replies in Jira
def _replies(project: str, key: str) -> list[dict]:
    from app.mcp_client.gateway import mcp_gateway
    try:
        issue = mcp_gateway.call("api", "jira.get_issue", {"key": key})
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"Could not read Jira: {str(e)[:200]}")
    with session_scope() as s:
        used = set(s.scalars(select(ConfirmedReply.reply_id).where(ConfirmedReply.project == project, ConfirmedReply.story_key == key)))
    out = []
    for c in issue.get("comments") or []:
        body, author = str(c.get("body", "")), str(c.get("author", ""))
        rid = hashlib.sha256(f"{author}\n{body}".encode()).hexdigest()[:16]
        if body.strip() and "qaforge" not in body.lower()[:200] and rid not in used:
            out.append({"id": rid, "author": author, "text": body[:4000], "ts": str(c.get("created", ""))})
    return out


@router.get("/work/stories/{key}/po-replies")
def po_replies(key: str) -> list[dict]:
    project = _story(key)
    with session_scope() as s:
        waiting = s.scalar(select(Approval.id).join(WorkflowRun, WorkflowRun.id == Approval.run_id).where(
            Approval.status == "pending", Approval.gate == "clarify", WorkflowRun.project == project, WorkflowRun.subject == key))
    return _replies(project, key) if waiting else []


@router.post("/work/stories/{key}/po-replies/{reply_id}/confirm")
def confirm_reply(key: str, reply_id: str, request: Request) -> dict:
    project, user = _story(key), resolve_user(request)
    reply = next((r for r in _replies(project, key) if r["id"] == reply_id), None)
    if reply is None:
        raise HTTPException(404, "That reply is no longer there.")
    with session_scope() as s:
        s.merge(ConfirmedReply(project=project, story_key=key, reply_id=reply_id, confirmed_by=user))
        r = s.scalar(select(Requirement).where(Requirement.external_id == key, Requirement.project == project))
        r.clarifications = [*(r.clarifications or []), {"question": "Product owner's reply in Jira", "answer": reply["text"],
                                                        "source": f"jira:{reply['author']}", "confirmed_by": user}]
    audit(user, "po_reply_confirmed", key, {"reply": reply_id, "author": reply["author"]})
    return {"ok": True}


# ------------------------------------------------------------------------------------------------ automation, code
@router.get("/work/stories/{key}/automation-suggestion")
def automation_suggestion(key: str) -> list[dict]:
    from app.workflows import automation
    return _wrap(automation.suggest, _story(key), key)


@router.get("/work/stories/{key}/automation-targets")
def automation_targets(key: str) -> list[dict]:
    from app.agents.ops_agents import AutomationEngineer

    return AutomationEngineer(_story(key)).targets()


@router.get("/work/stories/{key}/code")
def code(key: str) -> dict:
    project = _story(key)
    chosen = story_code.chosen(project, key)
    try:
        found = pulls.candidates(project, key)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"Could not read GitHub: {str(e)[:200]}")
    return {"status": "confirmed" if chosen else "candidates" if found else "none", "candidates": found, "chosen": chosen}


class CodeIn(BaseModel):
    ref: str = Field(min_length=1, max_length=200)


@router.post("/work/stories/{key}/code")
def choose_code(key: str, body: CodeIn, request: Request) -> dict:
    project, user = _story(key), resolve_user(request)
    found = code(key)["candidates"]
    pick = next((c for c in found if c["ref"] == body.ref), None)
    if pick is None:
        raise HTTPException(422, "Pick one of the pull requests or branches found for this story.")
    try:
        pulls.fetch(project, pick["ref"], pick["number"])
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"Could not fetch that code: {str(e)[:200]}")
    with session_scope() as s:
        s.merge(StoryCode(project=project, story_key=key, ref=pick["ref"], sha=pick["sha"], number=pick["number"], confirmed_by=user))
    audit(user, "story_code_confirmed", key, {"ref": pick["ref"], "sha": pick["sha"][:12]})
    return code(key)


# ------------------------------------------------------------------------------------------------ settings, health
@router.get("/workspace-settings")
def get_settings() -> dict:
    return work_settings.get(wsx.current())


class SettingsIn(BaseModel):
    keep_data_internal: bool = False
    critical_modules: list[str] = []
    online_eval_percent: int | None = Field(default=None, ge=0, le=100)


@router.put("/workspace-settings")
def put_settings(body: SettingsIn, request: Request) -> dict:
    user = require_role(request, "admin_actions" if body.online_eval_percent is not None else LEADS)
    project = wsx.current()
    out = work_settings.save(project, body.keep_data_internal, body.critical_modules, body.online_eval_percent)
    audit(user, "workspace_settings_changed", project, out)
    return out


@router.get("/health/details")
def health_details(request: Request) -> dict:
    require_role(request, "admin_actions")
    import os

    from app.llm.providers import get_provider
    project = wsx.current()
    try:
        with session_scope() as s:
            s.execute(text("select 1"))
        db = "ok"
    except Exception as e:  # noqa: BLE001
        db = f"error: {str(e)[:200]}"
    live = [p for p in ("genailab", "azure", "groq", "gemini") if get_provider(p).configured]
    m = wsx.mapping(project)
    jira = all(os.getenv(k, "").strip() for k in ("ATLASSIAN_SITE_URL", "ATLASSIAN_EMAIL", "ATLASSIAN_API_TOKEN"))
    github = bool(os.getenv("GITHUB_ACTIONS_TOKEN", "").strip() and m.get("github_repo"))
    model_ok, model_detail = bool(live), ", ".join(live) or "no model key set"
    if live:
        # a key being set is not the same as it working: look at how the last day's calls went
        from datetime import timedelta

        from app.db.base import utcnow
        from app.db.models import LLMCall
        with session_scope() as s:
            recent = list(s.execute(select(LLMCall.fallback_used, LLMCall.status, LLMCall.fallback_reason)
                                    .where(LLMCall.created_at >= utcnow() - timedelta(hours=24), LLMCall.tier != "embedding")
                                    .limit(2000)))
        if not recent:
            model_detail += " (keys set; no model calls in the last 24 h to confirm they work)"
        else:
            fell = sum(bool(f) for f, _, _ in recent)
            failed = sum(st == "error" for _, st, _ in recent)
            if failed > len(recent) / 2:
                model_ok, model_detail = False, f"{failed} of {len(recent)} model calls failed in the last 24 h"
            elif fell > len(recent) / 2:
                reason = next((r for f, _, r in recent if f and r), "") or ""
                cause = "the primary model's key is rejected (401)" if "401" in reason or "Authentication" in reason else "the primary model is failing"
                model_ok, model_detail = False, f"{fell} of {len(recent)} calls in the last 24 h used a fallback model: {cause}"
    connections = [
        {"name": "AI model", "ok": model_ok, "detail": model_detail},
        {"name": "Jira and Confluence", "ok": jira, "detail": "settings present" if jira else "not set up"},
        {"name": "GitHub", "ok": github, "detail": m.get("github_repo") or "no repository or token"},
    ]
    return {"database": db, "connections": connections, "jobs": service.jobs(),
            "problems": [p["text"] for p in service.problems(project)]}


# ------------------------------------------------------------------------------------------------ test cycles
class CycleIn(BaseModel):
    name: str = Field(max_length=120)
    release: str = Field(default="", max_length=80)
    cases: list[dict] = []


class ResultIn(BaseModel):
    case_id: str
    result: Literal["passed", "failed", "blocked"]
    note: str = ""


class CaseRef(BaseModel):
    case_id: str


class NoteIn(BaseModel):
    note: str = ""


@router.get("/cycles")
def list_cycles() -> list[dict]:
    return cycles.listing(wsx.current())


@router.post("/cycles")
def create_cycle(body: CycleIn, request: Request) -> dict:
    if any(not isinstance(c.get("case_id"), str) for c in body.cases):
        raise HTTPException(422, "Every case needs a case_id.")
    return _wrap(cycles.create, wsx.current(), body.name, body.release, body.cases, resolve_user(request))


@router.get("/cycles/{cycle_id}")
def get_cycle(cycle_id: str) -> dict:
    return _wrap(cycles.get, wsx.current(), cycle_id)


@router.post("/cycles/{cycle_id}/results")
def cycle_result(cycle_id: str, body: ResultIn, request: Request) -> dict:
    return _wrap(cycles.record, wsx.current(), cycle_id, body.case_id, body.result, body.note, resolve_user(request))


@router.post("/cycles/{cycle_id}/bug-draft")
def bug_draft(cycle_id: str, body: CaseRef, request: Request) -> dict:
    """Draft a bug for a failed manual result. Filing it still needs approval."""
    project, user = wsx.current(), resolve_user(request)
    note = _wrap(cycles.failed_note, project, cycle_id, body.case_id)
    from app.workflows import manual_bug
    started = _wrap(manual_bug.start, project, body.case_id, note, user)
    return {"run_id": started if isinstance(started, str) else started.get("run_id", "")}


@router.post("/cycles/{cycle_id}/signoff")
def sign_cycle(cycle_id: str, body: NoteIn, request: Request) -> dict:
    user = require_role(request, LEADS)
    return _wrap(cycles.sign_off, wsx.current(), cycle_id, body.note, user)
