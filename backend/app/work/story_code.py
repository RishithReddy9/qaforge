"""Which pull request or branch holds a story's new code (confirmed by a tester)."""
from __future__ import annotations

from typing import Optional

from app.db.models import StoryCode
from app.db.session import session_scope


def chosen(project: str, story_key: str) -> Optional[dict]:
    with session_scope() as s:
        row = s.get(StoryCode, (project, story_key))
        return {"ref": row.ref, "sha": row.sha, "number": row.number} if row else None
