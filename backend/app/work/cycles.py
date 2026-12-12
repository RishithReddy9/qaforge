"""A minimal test cycle: name, release, cases with assignees, results, and a lead's sign-off."""
from __future__ import annotations

from sqlalchemy import select

from app.core.observability import audit
from app.db.base import utcnow
from app.db.models import CycleCase, TestCase, TestCycle
from app.db.session import session_scope
from app.testing import library
from app.work.notices import notify


class CycleError(Exception):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


def _cycle(s, project: str, cycle_id: str) -> TestCycle:
    c = s.get(TestCycle, cycle_id)
    if c is None or c.project != project:
        raise CycleError("Test cycle not found", 404)
    return c


def _row(c: TestCycle, cases: list[CycleCase]) -> dict:
    return {"id": c.id, "name": c.name, "release": c.release, "status": "signed off" if c.signed_at else "open",
            "total": len(cases), "passed": sum(x.result == "passed" for x in cases), "failed": sum(x.result == "failed" for x in cases)}


def _cases(s, cycle_id: str) -> list[CycleCase]:
    return list(s.scalars(select(CycleCase).where(CycleCase.cycle_id == cycle_id)))


def listing(project: str) -> list[dict]:
    with session_scope() as s:
        return [_row(c, _cases(s, c.id)) for c in
                s.scalars(select(TestCycle).where(TestCycle.project == project).order_by(TestCycle.created_at.desc()))]


def create(project: str, name: str, release: str, cases: list[dict], user: str) -> dict:
    wanted = {c["case_id"]: (c.get("assignee") or "") for c in cases}
    if not name.strip() or not wanted:
        raise CycleError("Give the cycle a name and at least one test case.")
    with session_scope() as s:
        for case_id in wanted:
            tc = s.get(TestCase, case_id)
            if tc is None or tc.project != project or tc.status != "published":
                raise CycleError("A chosen test case is not in this workspace's library.", 404)
        c = TestCycle(project=project, name=name.strip()[:120], release=release.strip()[:80], created_by=user)
        s.add(c)
        s.flush()
        for case_id, who in wanted.items():
            s.add(CycleCase(cycle_id=c.id, case_id=case_id, assignee=who))
        cycle_id = c.id
    audit(user, "test_cycle_created", cycle_id, {"project": project, "cases": len(wanted)})
    for who in {w for w in wanted.values() if w}:
        notify(project, "cycle", f"You have tests to run in {name.strip()}.", "/cycles", who)
    return {"id": cycle_id}


def get(project: str, cycle_id: str) -> dict:
    with session_scope() as s:
        c = _cycle(s, project, cycle_id)
        cases = _cases(s, cycle_id)
        titles = {x.case_id: (s.get(TestCase, x.case_id).title if s.get(TestCase, x.case_id) else x.case_id) for x in cases}
        head = _row(c, cases)
        blocked = sum(x.result == "blocked" for x in cases)
        left = sum(not x.result for x in cases)
        return {**head, "cases": [{"case_id": x.case_id, "title": titles[x.case_id], "assignee": x.assignee,
                                   "result": x.result, "note": x.note} for x in cases],
                "signoff": {"by": c.signed_by, "ts": c.signed_at.isoformat() + "Z", "note": c.signoff_note} if c.signed_at else None,
                "evidence": {"summary": f"{head['passed']} of {head['total']} passed, {head['failed']} failed, "
                                        f"{blocked} blocked, {left} not run."}}


def record(project: str, cycle_id: str, case_id: str, result: str, note: str, user: str) -> dict:
    with session_scope() as s:
        if _cycle(s, project, cycle_id).signed_at:
            raise CycleError("This cycle is signed off; results cannot change.", 409)
        if s.get(CycleCase, (cycle_id, case_id)) is None:
            raise CycleError("That test case is not in this cycle.", 404)
    library.record(project, [case_id], result, note, user)          # validates, and keeps the library's history
    with session_scope() as s:
        row = s.get(CycleCase, (cycle_id, case_id))
        row.result, row.note = result, note.strip()[:2000]
    return {"ok": True, "bug_draft_offered": result == "failed"}


def failed_note(project: str, cycle_id: str, case_id: str) -> str:
    with session_scope() as s:
        _cycle(s, project, cycle_id)
        row = s.get(CycleCase, (cycle_id, case_id))
        if row is None or row.result != "failed":
            raise CycleError("Record a failed result first.", 409)
        return row.note


def sign_off(project: str, cycle_id: str, note: str, user: str) -> dict:
    with session_scope() as s:
        c = _cycle(s, project, cycle_id)
        if c.signed_at:
            raise CycleError("Already signed off.", 409)
        c.signed_by, c.signed_at, c.signoff_note = user, utcnow(), note.strip()[:2000]
    audit(user, "test_cycle_signed_off", cycle_id, {"project": project, "note": note[:200]})
    return get(project, cycle_id)
