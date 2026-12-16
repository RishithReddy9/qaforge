"""What is waiting for whom: assignments, story progress, changed stories, and problems worth showing."""
from __future__ import annotations

import hashlib
import json
import logging
from datetime import timedelta

from sqlalchemy import func, select

from app.db.base import utcnow
from app.db.models import (Approval, Assignment, CaseAutomation, CycleCase, GateRun, LLMCall, Notice, Requirement, StorySnapshot, SyncRun,
                           TestCase, TestCycle, User, WorkflowRun)
from app.db.session import session_scope
from app.governance.roles import can_decide, role_of
from app.work.notices import notify

log = logging.getLogger("qaforge.work")
_failed_jobs: dict[str, str] = {}      # background job -> last error (cleared when it works again)
_ok_jobs: dict[str, str] = {}          # background job -> time of last success


def job_ok(name: str) -> None:
    _failed_jobs.pop(name, None)
    _ok_jobs[name] = utcnow().isoformat() + "Z"


def job_failed(name: str, error: str) -> None:
    _failed_jobs[name] = error[:200]


def jobs() -> list[dict]:
    return ([{"name": n, "ok": True, "detail": f"last ran {t}"} for n, t in _ok_jobs.items() if n not in _failed_jobs]
            + [{"name": n, "ok": False, "detail": e} for n, e in _failed_jobs.items()])


# ------------------------------------------------------------------------------------------------ stories
def _hash(r: Requirement) -> str:
    return hashlib.sha256(json.dumps([r.title, r.description, r.acceptance_criteria], sort_keys=True).encode()).hexdigest()


def _changed(s, r: Requirement) -> bool:
    """True when the story text differs from what its newest test cases were designed from."""
    run_id = s.scalar(select(TestCase.run_id).where(TestCase.requirement_id == r.id, TestCase.status != "cancelled")
                      .order_by(TestCase.created_at.desc()).limit(1))
    if run_id is None:
        return False
    snap = s.get(StorySnapshot, (r.project, r.external_id))
    if snap is None or snap.run_id != run_id:
        s.merge(StorySnapshot(project=r.project, story_key=r.external_id, run_id=run_id, content_hash=_hash(r)))
        return False
    return snap.content_hash != _hash(r)


def story_status(project: str, key: str) -> dict:
    with session_scope() as s:
        r = s.scalar(select(Requirement).where(Requirement.external_id == key, Requirement.project == project))
        if r is None:
            raise KeyError(key)
        waiting = set(s.scalars(select(Approval.gate).join(WorkflowRun, WorkflowRun.id == Approval.run_id)
                                .where(Approval.status == "pending", WorkflowRun.project == project, WorkflowRun.subject == key)))
        cases = list(s.scalars(select(TestCase).where(TestCase.requirement_id == r.id, TestCase.status != "cancelled")))
        published = [c for c in cases if c.status == "published"]
        automated = set(s.scalars(select(CaseAutomation.case_id).where(CaseAutomation.project == project)))
        if "clarify" in waiting:
            step = "questions"
        elif not cases:
            step = "cases"
        elif "review" in waiting or not published:
            step = "review"
        elif any(c.id not in automated for c in published):
            step = "automate"
        else:
            step = "results"
        a = s.get(Assignment, (project, key))
        return {"step": step, "changed": _changed(s, r), "assignee": a.assignee if a else "", "due_date": a.due_date if a else ""}


def assign(project: str, key: str, assignee: str, due_date: str) -> None:
    with session_scope() as s:
        s.merge(Assignment(project=project, story_key=key, assignee=assignee.strip(), due_date=due_date.strip()[:20]))
    if assignee.strip():
        notify(project, "assigned", f"{key} is assigned to you.", f"/stories/{key}", assignee.strip())


def snapshot_stories(project: str) -> None:
    """Background: flag changed stories, and give unassigned stories their Jira assignee (matched by email)."""
    with session_scope() as s:
        stories = list(s.scalars(select(Requirement).where(Requirement.project == project)))
        changed = [r.external_id for r in stories if _changed(s, r)]
        assigned = set(s.scalars(select(Assignment.story_key).where(Assignment.project == project)))
        emails = {(u.email or "").lower(): u.username for u in s.scalars(select(User)) if u.email}
        todo = [r.external_id for r in stories if r.external_id not in assigned and (r.status or "").lower() != "done"][:10]
    for key in changed:
        notify(project, "story_changed", f"{key} changed in Jira. Check its test cases.", f"/stories/{key}")
    if not emails:
        return
    from app.mcp_client.gateway import mcp_gateway
    from app.workspaces import context as wsx
    for key in todo:
        with wsx.use(project):
            issue = mcp_gateway.call("api", "jira.get_issue", {"key": key})
        who = emails.get(str(issue.get("assignee_email", "")).lower())
        if who:
            assign(project, key, who, str(issue.get("duedate") or issue.get("due_date") or ""))


def announce_waiting(project: str) -> None:
    """One notice per approval that is waiting (to the story's assignee when there is one, else everyone)."""
    with session_scope() as s:
        told = set(s.scalars(select(Notice.href).where(Notice.project == project, Notice.kind == "waiting")))
        owners = {a.story_key: a.assignee for a in s.scalars(select(Assignment).where(Assignment.project == project))}
        new = [(a.id, a.title, wr.subject) for a, wr in s.execute(
            select(Approval, WorkflowRun).join(WorkflowRun, WorkflowRun.id == Approval.run_id)
            .where(Approval.status == "pending", WorkflowRun.project == project)).all() if f"/review?id={a.id}" not in told]
    for approval_id, title, subject in new:
        notify(project, "waiting", f"Waiting for approval: {title}", f"/review?id={approval_id}", owners.get(subject, ""))


# ------------------------------------------------------------------------------------------------ problems
def problems(project: str) -> list[dict]:
    out: list[dict] = []
    day = utcnow() - timedelta(days=1)
    with session_scope() as s:
        failed = s.scalar(select(func.count()).select_from(WorkflowRun).where(
            WorkflowRun.project == project, WorkflowRun.status == "failed", WorkflowRun.started_at >= day)) or 0
        if failed:
            out.append({"text": f"{failed} task(s) failed in the last 24 hours.", "href": "/admin"})
        sync = s.scalar(select(SyncRun).where(SyncRun.workspace_key == project).order_by(SyncRun.started_at.desc()).limit(1))
        if sync and sync.status == "failed":
            out.append({"text": "The last sync with Jira and GitHub failed.", "href": "/admin"})
        recent = list(s.scalars(select(LLMCall.status).order_by(LLMCall.created_at.desc()).limit(5)))
        if len(recent) == 5 and all(x == "error" for x in recent):
            out.append({"text": "The AI model is not answering. The last 5 calls failed.", "href": "/admin"})
    out += [{"text": f"{n} is failing: {e}", "href": "/admin"} for n, e in _failed_jobs.items() if project in n]
    try:
        from app.agents.registry import list_specs
        from app.safety import agent_limits
        used = agent_limits.usage_by_agent()
        for sp in list_specs():
            enabled, budget = agent_limits.settings_for(sp.agent)
            if budget and used.get(sp.agent, 0) >= budget:
                out.append({"text": f"The daily AI budget for {sp.agent.replace('_', ' ')} is used up.", "href": "/safety"})
    except Exception as e:  # noqa: BLE001
        log.warning("budget check failed: %s", e)
    return out


# ------------------------------------------------------------------------------------------------ my work
ACTIONS = {"clarify": "Answer questions", "review": "Review test cases", "bug": "Check bug draft",
           "low_confidence": "Sort this failure", "heal": "Approve test fix", "automation": "Approve test scripts",
           "publish_pr": "Approve pull request", "quarantine": "Approve skipping a flaky test",
           "analysis_comment": "Approve Jira comment"}
NEXT = {"cases": "Create test cases", "automate": "Choose what to automate"}


def mine(project: str, user: str) -> list[dict]:
    items: list[dict] = []
    lead = role_of(user) in ("lead", "admin")
    with session_scope() as s:
        assignments = {a.story_key: (a.assignee, a.due_date) for a in s.scalars(select(Assignment).where(Assignment.project == project))}
        rows = s.execute(select(Approval, WorkflowRun).join(WorkflowRun, WorkflowRun.id == Approval.run_id)
                         .where(Approval.status == "pending", WorkflowRun.project == project)).all()
        waiting_subjects = set()
        for a, wr in rows:
            waiting_subjects.add(wr.subject)
            who, due = assignments.get(wr.subject, ("", ""))
            if not can_decide(user, a.gate, wr.created_by)[0] or (who and who != user and not lead):
                continue
            items.append({"id": a.id, "kind": "approval", "title": a.title, "detail": wr.subject, "href": f"/review?id={a.id}",
                          "action": ACTIONS.get(a.gate, "Approve"), "due_date": due, "assignee": who,
                          "created_at": a.created_at.isoformat() + "Z"})
        cycles = s.execute(select(TestCycle, func.count()).join(CycleCase, CycleCase.cycle_id == TestCycle.id)
                           .where(TestCycle.project == project, TestCycle.signed_at.is_(None), CycleCase.assignee == user,
                                  CycleCase.result == "").group_by(TestCycle.id)).all()
        for c, n in cycles:
            items.append({"id": c.id, "kind": "cycle", "title": c.name, "detail": f"{n} test(s) to run", "href": "/cycles",
                          "action": "Run tests", "due_date": "", "assignee": user, "created_at": c.created_at.isoformat() + "Z"})
        for g in s.scalars(select(GateRun).where(GateRun.project == project, GateRun.verdict == "WARN",
                                                 GateRun.created_at >= utcnow() - timedelta(days=7))):
            if g.pr and lead:
                items.append({"id": g.id, "kind": "evidence", "title": f"Pull request #{g.pr}", "detail": "Impact analyzer has warnings",
                              "href": "/release-gate", "action": "See impact", "due_date": "", "assignee": "",
                              "created_at": g.created_at.isoformat() + "Z"})
        stories = {r.external_id: (r.title, r.updated_at) for r in s.scalars(select(Requirement).where(Requirement.project == project))}
    for key, (who, due) in assignments.items():
        if who != user or key in waiting_subjects or key not in stories:
            continue
        st = story_status(project, key)
        action = "Check changed story" if st["changed"] else NEXT.get(st["step"])
        if action:
            items.append({"id": key, "kind": "story", "title": f"{key}: {stories[key][0]}", "detail": "", "href": f"/stories/{key}",
                          "action": action, "due_date": due, "assignee": who, "created_at": stories[key][1].isoformat() + "Z"})
    return sorted(items, key=lambda i: i["created_at"])
