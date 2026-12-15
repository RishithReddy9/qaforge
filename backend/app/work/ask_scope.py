"""Resolve Ask-QA story visibility from current assignments, never from indexed text."""
from __future__ import annotations

from sqlalchemy import and_, or_, select

from app.db.models import Assignment, Defect, Requirement, TestCase
from app.db.session import session_scope
from app.governance.roles import role_of


def story_sources(project: str, viewer: str) -> dict[str, set[str]] | None:
    """None grants workspace-wide retrieval to a verified lead or admin."""
    if viewer and role_of(viewer) in ("lead", "admin"):
        return None

    visible = (
        select(Requirement.id, Requirement.external_id)
        .outerjoin(Assignment, and_(Assignment.project == Requirement.project,
                                    Assignment.story_key == Requirement.external_id))
        .where(Requirement.project == project,
               or_(Assignment.assignee.is_(None), Assignment.assignee == "", Assignment.assignee == viewer))
        .cte("ask_visible_stories")
    )
    with session_scope() as s:
        stories = set(s.scalars(select(visible.c.external_id)))
        cases = s.execute(
            select(TestCase.external_id, TestCase.case_key)
            .join(visible, TestCase.requirement_id == visible.c.id)
            .where(TestCase.project == project, TestCase.status == "published")
        )
        case_ids = {external_id or case_key for external_id, case_key in cases}
        bugs = set(s.scalars(
            select(Defect.external_id)
            .join(visible, Defect.requirement_key == visible.c.external_id)
            .where(Defect.project == project, Defect.external_id.is_not(None))
        ))
    return {"story": stories, "test_case": case_ids, "bug": bugs}
