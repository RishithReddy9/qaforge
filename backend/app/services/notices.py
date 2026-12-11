"""Notices shown in the web app. There is no email or chat: this is where the team finds out."""
from __future__ import annotations

from sqlalchemy import select

from app.db.models import Notice
from app.db.session import session_scope


def add(project: str, kind: str, title: str, body: str = "", run_id: str = "") -> None:
    """One notice per run and kind, so a workflow step that runs again does not repeat itself."""
    with session_scope() as s:
        if run_id and s.scalar(select(Notice.id).where(Notice.run_id == run_id, Notice.kind == kind).limit(1)):
            return
        s.add(Notice(project=project, kind=kind, title=title[:200], body=body[:2000], run_id=run_id))


def recent(project: str, limit: int = 20) -> list[dict]:
    with session_scope() as s:
        rows = s.scalars(select(Notice).where(Notice.project == project).order_by(Notice.created_at.desc()).limit(limit))
        return [{"id": n.id, "kind": n.kind, "title": n.title, "body": n.body, "run_id": n.run_id,
                 "created_at": n.created_at.isoformat() + "Z"} for n in rows]
