"""The new code of a story (N10): the pull request or branch that implements it.

The tester picks which one. Its changed files are read from GitHub (or, without GitHub, with read-only git commands) for
that story only: the shared copy of the repository is never switched to it, and none of it is run. Everything read is
untrusted text. Without a pick, QAForge says the new code is not available and reports no story/code mismatches."""
from __future__ import annotations

import logging

from sqlalchemy import select

from app.core.observability import audit
from app.db.base import utcnow
from app.db.models import CaseReview, Requirement, StoryCode, TestCase
from app.db.session import session_scope
from app.mcp_client.gateway import mcp_gateway
from app.rag import chunking
from app.workspaces import context as wsx

log = logging.getLogger("qaforge.story_code")
NOT_AVAILABLE = "New code not available"


class StoryCodeError(Exception):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


def find(project: str, story_key: str, actor: str = "api") -> tuple[list[dict], str]:
    """(pull requests and branches that name the story, why the search failed or '')."""
    try:
        with wsx.use(project):
            res = mcp_gateway.call(actor, "code.find_story_changes", {"story_key": story_key})
    except Exception as e:  # noqa: BLE001
        return [], str(e)[:300]
    return res.get("changes", []), res.get("error", "")


def label(change: dict) -> str:
    what = f"pull request #{change['number']}, " if change.get("number") else ""
    return f"{what}branch {change['ref']} at {change['commit'][:7]}"


def chosen(project: str, story_key: str) -> dict | None:
    """The tester's pick: a change, {"kind": "none"}, or None when nobody has said."""
    with session_scope() as s:
        r = s.get(StoryCode, (project, story_key))
        if r is None:
            return None
        return {"kind": r.kind, "ref": r.ref, "number": r.number, "title": r.title, "commit": r.latest_commit or r.commit,
                "chosen_commit": r.commit, "chosen_by": r.chosen_by}


def choose(project: str, story_key: str, commit: str, user: str) -> dict:
    """`commit` is one of the changes found for the story, or '' for "there is no new code"."""
    with session_scope() as s:
        if not s.scalar(select(Requirement.id).where(Requirement.external_id == story_key, Requirement.project == project)):
            raise StoryCodeError("story not found in this workspace", 404)
    change = None
    if commit:
        found, error = find(project, story_key)
        change = next((c for c in found if c["commit"] == commit), None)
        if change is None:
            raise StoryCodeError(error or "that change is not one of this story's pull requests or branches", 404)
    with session_scope() as s:
        s.merge(StoryCode(project=project, story_key=story_key, kind=change["kind"] if change else "none",
                          ref=(change or {}).get("ref", ""), number=(change or {}).get("number", 0),
                          title=(change or {}).get("title", "")[:300], commit=commit, latest_commit=commit,
                          chosen_by=user, chosen_at=utcnow()))
    audit(user, "story_code_chosen", story_key, {"project": project, "change": label(change) if change else "none"})
    return chosen(project, story_key)


def read(project: str, story_key: str, actor: str = "requirements_analyst") -> dict | None:
    """The chosen change with its files, or None when there is none or it cannot be read."""
    pick = chosen(project, story_key)
    if not pick or pick["kind"] == "none":
        return None
    try:
        with wsx.use(project):
            res = mcp_gateway.call(actor, "code.read_change", {"commit": pick["commit"]})
    except Exception as e:  # noqa: BLE001
        log.warning("could not read the change of %s: %s", story_key, e)
        return None
    if res.get("error") or not res.get("files"):
        log.warning("could not read the change of %s: %s", story_key, res.get("error") or "no files")
        return None
    return {**pick, "label": label(pick), "files": res["files"]}


def hits(change: dict, query: str, limit: int = 8) -> list[dict]:
    """The changed files cut the same way as indexed code, the parts closest to the story first."""
    words = {w for w in query.lower().split() if len(w) > 3}
    chunks = [c for f in change["files"] if f.get("content") for c in chunking.code_chunks(f["path"], f["content"])]
    chunks.sort(key=lambda c: -len(words & set((c.title + " " + c.body).lower().split())))
    return [{"chunk_id": f"change:{change['commit'][:10]}:{c.source_id}", "source_type": "code", "source_id": c.source_id,
             "title": f"[new in {change['ref']}] {c.title}", "body": c.body, "score": 1.0, "meta": c.meta} for c in chunks[:limit]]


def check_for_updates(project: str) -> list[str]:
    """After a sync: a chosen pull request or branch that has new commits flags the story's test cases."""
    with session_scope() as s:
        watched = [(r.story_key, r.ref, r.number, r.latest_commit or r.commit) for r in
                   s.scalars(select(StoryCode).where(StoryCode.project == project, StoryCode.kind != "none"))]
    changed = []
    for key, ref, number, seen in watched:
        found, _ = find(project, key, actor="ingestion")
        now = next((c for c in found if (number and c.get("number") == number) or (not number and c["ref"] == ref)), None)
        if not now or now["commit"] == seen:
            continue
        with session_scope() as s:
            s.get(StoryCode, (project, key)).latest_commit = now["commit"]
            req = s.scalar(select(Requirement.id).where(Requirement.external_id == key, Requirement.project == project))
            for case_id in s.scalars(select(TestCase.id).where(TestCase.project == project, TestCase.requirement_id == req,
                                                               TestCase.status == "published")):
                s.merge(CaseReview(case_id=case_id, project=project, flagged_at=utcnow(),
                                   reason=f"The code changed: {label(now)}"[:200]))
        changed.append(key)
    return changed
