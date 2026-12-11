"""An approval covers one write: the content a person saw (with their edits), and only once.

When a person approves, the workflow records a hash of what will be sent. The MCP gateway refuses the write if the
content is different, and marks the approval used as it sends it."""
from __future__ import annotations

import hashlib
import json

from sqlalchemy import update

from app.db.base import utcnow
from app.db.models import ApprovalContent
from app.db.session import session_scope


def fingerprint(args: dict) -> str:
    return hashlib.sha256(json.dumps(args, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")).hexdigest()


def bind(approval_id: str, tool: str, args: dict) -> None:
    """Record what was approved. The first record stands: it cannot be replaced afterwards."""
    with session_scope() as s:
        if s.get(ApprovalContent, (approval_id, tool)) is None:
            s.add(ApprovalContent(approval_id=approval_id, tool=tool, content_hash=fingerprint(args)))


def problem(approval_id: str, tool: str, args: dict) -> str:
    """Why this call is not covered by the approval; '' when it is."""
    with session_scope() as s:
        row = s.get(ApprovalContent, (approval_id, tool))
        if row is None:
            return f"Approval {approval_id} does not cover any content for '{tool}'"
        if row.used_at is not None:
            return f"Approval {approval_id} has already been used for '{tool}'"
        if row.content_hash != fingerprint(args):
            return f"This is not what was approved: '{tool}' with different content needs a new approval"
    return ""


def use(approval_id: str, tool: str) -> bool:
    """Use the approval up. False if somebody else already did (checked and set in one statement)."""
    with session_scope() as s:
        done = s.execute(update(ApprovalContent).where(ApprovalContent.approval_id == approval_id, ApprovalContent.tool == tool,
                                                       ApprovalContent.used_at.is_(None)).values(used_at=utcnow()))
        return done.rowcount == 1
