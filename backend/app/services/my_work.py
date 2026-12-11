"""The home page (U3): what is waiting for this person, oldest first, one action each. Nothing here is stored: it is
worked out from approvals, assignments and test results every time."""
from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import func, select

from app.db.models import Approval, CaseReview, Requirement, TestCase, WorkflowRun
from app.db.session import session_scope
from app.governance.roles import can_decide, enforced, role_of
from app.services import assignments, pr_checks
from app.testing import cycles, library

# what an approval asks the person to do, in plain words
ASKS = {
    "clarify": ("Answer the questions", "Answer"),
    "review": ("Review the new test cases", "Review"),
    "bug": ("Check a bug report before it is filed", "Check"),
    "low_confidence": ("Say why a test failed", "Decide"),
    "automation": ("Approve new test code", "Review"),
    "heal": ("Approve a test fix", "Review"),
    "publish_pr": ("Approve a pull request", "Review"),
    "quarantine": ("Decide whether to skip an unreliable test", "Decide"),
}


def _item(kind: str, title: str, detail: str, action: str, href: str, since: datetime | None, due: str = "") -> dict:
    return {"kind": kind, "title": title, "detail": detail, "action": action, "href": href,
            "since": since.isoformat() + "Z" if since else "", "due": due, "overdue": bool(due) and due < date.today().isoformat()}


def items(project: str, user: str) -> list[dict]:
    assigned = assignments.for_project(project)
    lead = not enforced() or role_of(user) in ("lead", "admin")
    out: list[dict] = []
    busy: set[str] = set()                      # stories that already have something under way
    with session_scope() as s:
        titles = {r.external_id: r.title for r in s.scalars(select(Requirement).where(Requirement.project == project))}
        ready = {r.external_id: r.updated_at for r in s.scalars(select(Requirement).where(
            Requirement.project == project, Requirement.status == "Ready for QA"))}
        runs = {r.id: r for r in s.scalars(select(WorkflowRun).where(WorkflowRun.project == project))}
        waiting = [(a.run_id, a.gate, a.title, a.created_at, a.payload or {}) for a in s.scalars(
            select(Approval).where(Approval.status == "pending").order_by(Approval.created_at)) if a.run_id in runs]
        for r in runs.values():
            if r.status in ("running", "waiting_approval"):
                busy.add(r.subject)
        started = {r.id: (r.subject, r.created_by) for r in runs.values()}

    restricted = {"automation", "heal", "publish_pr", "quarantine"}
    for run_id, gate, title, created, payload in waiting:
        subject, starter = started[run_id]
        story = payload.get("story_key") or subject
        who = assigned.get(story, {}).get("assignee", "")
        mine = who == user or starter == user
        allowed = can_decide(user, gate, starter)[0]
        ask, action = ASKS.get(gate, ("Approve", "Open"))
        if gate == "clarify" and payload.get("asked"):
            ask, action = "Check for the product owner's reply", "Open"
        name = f"{story} · {titles[story]}" if story in titles else subject
        if allowed and (mine or not who or gate in restricted):
            out.append(_item("approval", ask, name, action, f"/runs/{run_id}", created, assigned.get(story, {}).get("due", "")))
        elif not allowed and mine and not payload.get("review_request"):
            out.append(_item("ask_lead", "Ask a lead to approve", f"{ask}: {name}", "Ask", f"/runs/{run_id}", created))

    cases = library.cases(project)
    with session_scope() as s:
        flagged_at = dict(s.execute(select(Requirement.external_id, func.min(CaseReview.flagged_at))
                                    .join(TestCase, TestCase.requirement_id == Requirement.id)
                                    .join(CaseReview, CaseReview.case_id == TestCase.id)
                                    .where(CaseReview.project == project).group_by(Requirement.external_id)).all())
    flagged: dict[str, int] = {}
    for c in cases:
        if c["needs_review"] and c["story"]:
            flagged[c["story"]["key"]] = flagged.get(c["story"]["key"], 0) + 1
    for key, n in flagged.items():
        who = assigned.get(key, {}).get("assignee", "")
        if who == user or (not who and lead):
            out.append(_item("recheck", f"Check {n} test case{'s' if n > 1 else ''}: the story changed", f"{key} · {titles.get(key, '')}",
                             "Check", f"/tests?story={key}", flagged_at.get(key), assigned.get(key, {}).get("due", "")))
    for key, a in assigned.items():
        if a["done"] or key not in titles:
            continue
        if a["assignee"] != user:
            continue
        name = f"{key} · {titles[key]}"
        mine = [c for c in cases if (c["story"] or {}).get("key") == key]
        if key in busy:
            continue
        if not mine:
            out.append(_item("write_tests", "Create test cases", name, "Start", f"/stories/{key}", a["since"], a["due"]))
        elif todo := [c for c in mine if c["result"] == "not_run" and c["automation"] != "automated"]:
            out.append(_item("run_tests", f"Run {len(todo)} test case{'s' if len(todo) > 1 else ''}", name, "Record results",
                             f"/tests?story={key}", a["since"], a["due"]))

    for c in cycles.all_cycles(project):
        if c["signed_at"]:
            continue
        since = datetime.fromisoformat(c["created_at"].rstrip("Z"))
        label = f"{c['name']}{' · release ' + c['release'] if c['release'] else ''}"
        if todo := [x for x in c["cases"] if x["assignee"] == user and x["result"] == "not_run"]:
            out.append(_item("cycle", f"Run {len(todo)} test case{'s' if len(todo) > 1 else ''} for {c['name']}", label, "Record results",
                             f"/tests?cycle={c['id']}#cycles", since))
        if lead and c["total"] and not c["counts"]["not_run"]:
            out.append(_item("sign_off", f"Sign off {c['name']}", label, "Review", f"/tests?cycle={c['id']}#cycles", since))

    for change in pr_checks.waiting(project):
        story = pr_checks.story_of(change, titles)
        who = assigned.get(story, {}).get("assignee", "")
        if who == user or (not who and lead):
            out.append(_item("pull_request", f"Pull request #{change['number']}: {change['headline'].lower()}", change["title"], "See the evidence",
                             f"/release-gate?check={change['run_id']}", change["checked_at"]))

    if lead:
        for key, since in ready.items():
            if not assigned.get(key, {}).get("assignee") and not assigned.get(key, {}).get("done"):
                out.append(_item("assign", "Choose who tests this", f"{key} · {titles[key]}", "Assign", f"/stories/{key}",
                                 since, assigned.get(key, {}).get("due", "")))
    return sorted(out, key=lambda i: i["since"] or "9999")
