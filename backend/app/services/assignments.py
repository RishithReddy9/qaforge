"""Who is testing a story, and by when (W1).

Both come from Jira: the assignee is matched to a QAForge user by email address, the due date is the issue's. A lead can
change either, and their choice stays when Jira is synced again. Jira Cloud only shows an email address when the person's
privacy settings allow it, so a story can have a Jira assignee that matches nobody here."""
from __future__ import annotations

from datetime import date
from typing import Optional

from sqlalchemy import func, select

from app.core.config import settings
from app.core.observability import audit
from app.db.base import utcnow
from app.db.models import Assignment, Requirement, User, WorkspaceMember
from app.db.session import session_scope


class AssignmentError(Exception):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


def people(project: str) -> list[dict]:
    """Everyone who can be given work in this workspace: its members, and admins."""
    from app.governance.roles import role_of
    with session_scope() as s:
        members = set(s.scalars(select(WorkspaceMember.username).where(WorkspaceMember.workspace_key == project)))
        users = [(u.username, u.display_name, u.disabled) for u in s.scalars(select(User).order_by(User.username))]
    out = [{"username": u, "name": n or u} for u, n, off in users if not off and (u in members or role_of(u) == "admin")]
    known = {u for u, _, _ in users}
    out += [{"username": u, "name": u} for u in sorted(members - known)]       # sign-in off or SSO: members without an account
    return out


def _match(project: str, email: str) -> str:
    """The username of the workspace member with this email address; '' when there is none."""
    email = (email or "").strip().lower()
    if not email:
        return ""
    with session_scope() as s:
        found = list(s.scalars(select(User.username).where(func.lower(User.email) == email, User.disabled.is_(False))))
    allowed = {p["username"] for p in people(project)} if settings.auth_enabled else set(found)
    return next((u for u in found if u in allowed), "")


def from_jira(project: str, issue: dict) -> None:
    """Record what Jira says about one story. Called by the sync."""
    who = issue.get("assignee") or {}
    user, name = _match(project, who.get("email", "")), (who.get("name") or who.get("email") or "")[:200]
    due, done = (issue.get("due") or "")[:10], bool(issue.get("done"))
    with session_scope() as s:
        a = s.get(Assignment, (project, issue["key"]))
        if a is None:
            a = Assignment(project=project, story_key=issue["key"])
            s.add(a)
        before = a.chosen_user if a.chosen_user is not None else a.jira_user
        a.jira_name, a.jira_user, a.jira_due, a.done = name, user, due, done
        if (a.chosen_user if a.chosen_user is not None else user) != (before or ""):
            a.since = utcnow()


def _view(a: Assignment) -> dict:
    return {"assignee": a.chosen_user if a.chosen_user is not None else (a.jira_user or ""),
            "due": a.chosen_due if a.chosen_due is not None else (a.jira_due or ""),
            "jira_name": a.jira_name or "", "changed_by": a.chosen_by or "", "done": bool(a.done), "since": a.since}


def for_project(project: str) -> dict[str, dict]:
    with session_scope() as s:
        return {a.story_key: _view(a) for a in s.scalars(select(Assignment).where(Assignment.project == project))}


def public(view: Optional[dict]) -> dict:
    v = view or {}
    return {k: v.get(k, "") for k in ("assignee", "due", "jira_name", "changed_by")}


def change(project: str, story_key: str, assignee: Optional[str], due: Optional[str], user: str) -> dict:
    """A lead's choice. None leaves that field following Jira; '' means nobody / no date."""
    if assignee and assignee not in {p["username"] for p in people(project)}:
        raise AssignmentError(f"{assignee} is not a member of this workspace")
    if due:
        try:
            date.fromisoformat(due)
        except ValueError:
            raise AssignmentError("the due date must look like 2026-12-31")
    with session_scope() as s:
        if not s.scalar(select(Requirement.id).where(Requirement.external_id == story_key, Requirement.project == project)):
            raise AssignmentError("story not found in this workspace", 404)
        a = s.get(Assignment, (project, story_key))
        if a is None:
            a = Assignment(project=project, story_key=story_key)
            s.add(a)
            s.flush()
        if (assignee is not None and assignee != _view(a)["assignee"]):
            a.since = utcnow()
        a.chosen_user, a.chosen_due, a.chosen_by = assignee, due, user
        s.flush()
        out = public(_view(a))
    audit(user, "story_assigned", story_key, {"project": project, "assignee": assignee, "due": due})
    return out
