"""Asking the product owner on Jira and reading the reply back (W5).

A person posts the questions while they stay open. Replies are matched by question number ("Q1: yes"), without a model,
and only fill in the form: nothing is used until the tester submits it."""
from __future__ import annotations

import re
import uuid

from app.core.observability import audit
from app.db.base import utcnow
from app.db.models import Approval
from app.db.session import session_scope
from app.governance import approvals
from app.mcp_client.gateway import mcp_gateway
from app.services import actions

_REPLY = re.compile(r"^\s*(?:[*\-]\s*)?(Q\d+|A-\d+)\s*[:.)\-]\s*(\S.*)$", re.I | re.M)


class ReplyError(Exception):
    def __init__(self, message: str, status: int = 409):
        super().__init__(message)
        self.status = status


def _waiting(approval_id: str) -> tuple[str, dict]:
    with session_scope() as s:
        a = s.get(Approval, approval_id)
        if a is None or a.gate != "clarify" or a.status != "pending":
            raise ReplyError("These questions are not waiting any more.")
        return a.run_id, dict(a.payload or {})


def ask(approval_id: str, user: str) -> dict:
    """Post the comment the person was shown. Their click is the approval, for this content, once."""
    run_id, payload = _waiting(approval_id)
    body = payload.get("jira_comment")
    if not body:
        raise ReplyError("There is nothing to post for these questions.")
    if payload.get("asked"):
        raise ReplyError("The questions are already on the Jira story.")
    yes = f"{approval_id}_ask_{uuid.uuid4().hex[:6]}"
    tool, args = "jira.add_comment", {"key": payload["story_key"], "body": body}
    with session_scope() as s:
        s.add(Approval(id=yes, run_id=run_id, gate="clarify", title=f"Post questions about {payload['story_key']} to Jira",
                       payload={"tools": [tool], "story_key": payload["story_key"]}, status="approved", decided_by=user, decided_at=utcnow()))
    approvals.bind(yes, tool, args)
    _, error = actions.attempt("orchestrator", tool, args, approval_id=yes)
    if error:
        raise ReplyError(f"Jira did not take the comment: {error}", 502)
    asked = {"by": user, "at": utcnow().isoformat() + "Z"}
    with session_scope() as s:
        a = s.get(Approval, approval_id)
        a.payload = {**a.payload, "asked": asked}
    audit(user, "questions_posted_to_jira", payload["story_key"], {"approval": yes}, run_id=run_id)
    return asked


def read(approval_id: str) -> dict:
    """Comments written after ours: the answers that name a question, and everything else for the tester to read."""
    _, payload = _waiting(approval_id)
    if not payload.get("asked"):
        return {"answers": {}, "other": []}
    issue = mcp_gateway.call("api", "jira.get_issue", {"key": payload["story_key"]})
    comments = issue.get("comments") or []
    marker = payload["jira_comment"].splitlines()[0]
    ours = [i for i, c in enumerate(comments) if marker in c.get("body", "")]
    if not ours:
        return {"answers": {}, "other": []}
    ids = {x["id"].upper(): x["id"] for x in [*payload.get("questions", []), *payload.get("assumptions", [])]}
    answers: dict[str, dict] = {}
    other: list[dict] = []
    for c in comments[ours[-1] + 1:]:
        body = c.get("body", "")
        if body.startswith("[qaforge-bot]") or marker in body:
            continue
        found = [(ids[m.group(1).upper()], m.group(2).strip()) for m in _REPLY.finditer(body) if m.group(1).upper() in ids]
        for key, text in found:
            answers[key] = {"answer": text[:1000], "by": c.get("author", "")}       # a later reply replaces an earlier one
        if not found:
            other.append({"author": c.get("author", ""), "body": body[:2000]})
    return {"answers": answers, "other": other[-10:]}
