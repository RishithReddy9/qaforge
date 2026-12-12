"""In-app notices (no email or chat)."""
from __future__ import annotations

import logging
from datetime import timedelta

from sqlalchemy import or_, select

from app.db.base import utcnow
from app.db.models import Notice, NoticeRead
from app.db.session import session_scope

log = logging.getLogger("qaforge.notices")


def notify(project: str, kind: str, text: str, href: str = "", user: str = "") -> None:
    """Store a notice for one user, or for everyone in the workspace. The same text is not repeated within a day.
    Never raises: a notice must not break the work that sends it."""
    try:
        text = (text or "")[:1000]
        with session_scope() as s:
            if s.scalar(select(Notice.id).where(Notice.project == project, Notice.text == text, Notice.username == (user or ""),
                                                Notice.ts >= utcnow() - timedelta(days=1)).limit(1)):
                return
            s.add(Notice(project=project, kind=kind[:40], text=text, href=href[:300], username=user or ""))
    except Exception as e:  # noqa: BLE001
        log.warning("notice not stored: %s", e)


def for_user(project: str, user: str, limit: int = 30) -> list[dict]:
    with session_scope() as s:
        read = set(s.scalars(select(NoticeRead.notice_id).where(NoticeRead.username == user)))
        rows = s.scalars(select(Notice).where(Notice.project == project, or_(Notice.username == "", Notice.username == user))
                         .order_by(Notice.ts.desc()).limit(limit))
        return [{"id": n.id, "ts": n.ts.isoformat() + "Z", "kind": n.kind, "text": n.text, "href": n.href, "read": n.id in read}
                for n in rows]
