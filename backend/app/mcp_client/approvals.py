"""An approval is bound to a hash of exactly what the person saw and decided, and each tool it names can be used once."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime

from sqlalchemy import DateTime, String
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, utcnow
from app.db.session import session_scope


class ApprovalSeal(Base):
    __tablename__ = "approval_seals"
    approval_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    content_hash: Mapped[str] = mapped_column(String(64))
    ts: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ApprovalUse(Base):
    __tablename__ = "approval_uses"
    approval_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    tool: Mapped[str] = mapped_column(String(80), primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


def content_hash(payload: dict, decision: dict) -> str:
    body = json.dumps({"payload": payload or {}, "decision": decision or {}}, sort_keys=True, default=str, ensure_ascii=False)
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def seal(approval_id: str, payload: dict, decision: dict) -> None:
    with session_scope() as s:
        s.merge(ApprovalSeal(approval_id=approval_id, content_hash=content_hash(payload, decision)))


def problem(approval_id: str, tool: str, payload: dict, decision: dict) -> str:
    """Why this approval may not be used for this tool now ('' = it may)."""
    with session_scope() as s:
        sealed = s.get(ApprovalSeal, approval_id)
        if sealed is None or sealed.content_hash != content_hash(payload, decision):
            return "the approved content has changed since it was decided"
        if s.get(ApprovalUse, (approval_id, tool)) is not None:
            return "it has already been used"
    return ""


def consume(approval_id: str, tool: str) -> bool:
    try:
        with session_scope() as s:
            s.add(ApprovalUse(approval_id=approval_id, tool=tool))
        return True
    except IntegrityError:
        return False
