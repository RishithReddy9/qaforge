"""A test cycle (W6): a named set of test cases for a release, who runs each, what happened, and a lead's sign-off.

A result recorded in a cycle is also recorded in the library. An automated case with no result of its own takes the CI
result, if CI ran it after the cycle started. Signing off freezes the cycle."""
from __future__ import annotations

from sqlalchemy import select

from app.core.observability import audit
from app.db.base import utcnow
from app.db.models import CycleCase, TestCycle
from app.db.session import session_scope
from app.services import assignments
from app.testing import library
from app.testing.library import LibraryError

OUTCOMES = ("passed", "failed", "blocked", "not_run")


def _rows(project: str, cycle: TestCycle, rows: list[CycleCase], cases: dict[str, dict]) -> list[dict]:
    out = []
    for r in rows:
        c = cases.get(r.case_id, {})
        status, by, at, notes = r.status, r.by, r.at.isoformat() + "Z" if r.at else "", r.notes
        last = c.get("last")
        if not status and cycle.signed_at is None and last and last["source"] == "ci" and last["at"] >= cycle.created_at.isoformat():
            status, by, at, notes = last["status"], "CI", last["at"], last["notes"]
        out.append({"case_id": r.case_id, "id": c.get("id", ""), "title": c.get("title", "(removed from the library)"),
                    "priority": c.get("priority", ""), "automation": c.get("automation", "manual"), "steps": c.get("steps", []),
                    "expected": c.get("expected", ""), "assignee": r.assignee, "result": status or "not_run", "by": by, "at": at, "notes": notes})
    return sorted(out, key=lambda x: (x["priority"], x["id"]))


def _view(project: str, cycle: TestCycle, rows: list[dict]) -> dict:
    return {"id": cycle.id, "name": cycle.name, "release": cycle.release, "created_by": cycle.created_by,
            "created_at": cycle.created_at.isoformat() + "Z", "signed_by": cycle.signed_by or "",
            "signed_at": cycle.signed_at.isoformat() + "Z" if cycle.signed_at else "", "sign_note": cycle.sign_note,
            "counts": {k: sum(r["result"] == k for r in rows) for k in OUTCOMES}, "total": len(rows), "cases": rows}


def all_cycles(project: str) -> list[dict]:
    cases = {c["case_id"]: c for c in library.cases(project)}
    with session_scope() as s:
        found = list(s.scalars(select(TestCycle).where(TestCycle.project == project).order_by(TestCycle.created_at.desc())))
        members: dict[str, list[CycleCase]] = {}
        for r in s.scalars(select(CycleCase).where(CycleCase.cycle_id.in_([c.id for c in found]))):
            members.setdefault(r.cycle_id, []).append(r)
        return [_view(project, c, _rows(project, c, members.get(c.id, []), cases)) for c in found]


def get(project: str, cycle_id: str) -> dict:
    found = next((c for c in all_cycles(project) if c["id"] == cycle_id), None)
    if found is None:
        raise LibraryError("test cycle not found in this workspace", 404)
    return found


def _check_people(project: str, assignee: str) -> None:
    if assignee and assignee not in {p["username"] for p in assignments.people(project)}:
        raise LibraryError(f"{assignee} is not a member of this workspace")


def create(project: str, name: str, release: str, case_ids: list[str], assignee: str, user: str) -> dict:
    name, release = name.strip(), release.strip()
    if not name:
        raise LibraryError("give the cycle a name")
    _check_people(project, assignee)
    ids = list(dict.fromkeys(case_ids))
    known = {c["case_id"] for c in library.cases(project)}
    if not ids or any(i not in known for i in ids):
        raise LibraryError("test case not found in this workspace", 404)
    with session_scope() as s:
        cycle = TestCycle(project=project, name=name[:120], release=release[:60], created_by=user)
        s.add(cycle)
        s.flush()
        for i in ids:
            s.add(CycleCase(cycle_id=cycle.id, case_id=i, assignee=assignee))
        cid = cycle.id
    audit(user, "test_cycle_created", cid, {"project": project, "name": name, "release": release, "cases": len(ids)})
    return get(project, cid)


def _open(s, project: str, cycle_id: str) -> TestCycle:
    cycle = s.get(TestCycle, cycle_id)
    if cycle is None or cycle.project != project:
        raise LibraryError("test cycle not found in this workspace", 404)
    if cycle.signed_at is not None:
        raise LibraryError("this cycle is signed off and can no longer be changed", 409)
    return cycle


def _members(s, cycle_id: str, case_ids: list[str]) -> list[CycleCase]:
    rows = [s.get(CycleCase, (cycle_id, i)) for i in case_ids]
    if not rows or any(r is None for r in rows):
        raise LibraryError("that test case is not in this cycle", 404)
    return rows


def assign(project: str, cycle_id: str, case_ids: list[str], assignee: str, user: str) -> dict:
    _check_people(project, assignee)
    with session_scope() as s:
        _open(s, project, cycle_id)
        for r in _members(s, cycle_id, case_ids):
            r.assignee = assignee
    audit(user, "test_cycle_assigned", cycle_id, {"cases": len(case_ids), "assignee": assignee})
    return get(project, cycle_id)


def record(project: str, cycle_id: str, case_ids: list[str], status: str, notes: str, user: str) -> dict:
    with session_scope() as s:
        _open(s, project, cycle_id)
        _members(s, cycle_id, case_ids)
    library.record(project, case_ids, status, notes, user)          # checks the status and the note
    with session_scope() as s:
        for r in _members(s, cycle_id, case_ids):
            r.status, r.notes, r.by, r.at = status, notes.strip()[:2000], user, utcnow()
    return get(project, cycle_id)


def sign_off(project: str, cycle_id: str, note: str, user: str) -> dict:
    """The lead's statement that testing for this release is finished. Anything not passed has to be explained."""
    note = note.strip()
    cycle = get(project, cycle_id)
    short = cycle["total"] - cycle["counts"]["passed"]
    if short and len(note) < 10:
        raise LibraryError(f"{short} test case{'s have' if short > 1 else ' has'} not passed: say why it is acceptable to sign off")
    with session_scope() as s:
        row = _open(s, project, cycle_id)
        for c in cycle["cases"]:                                    # freeze what was true when it was signed
            r = s.get(CycleCase, (cycle_id, c["case_id"]))
            if not r.status and c["result"] != "not_run":
                r.status, r.by, r.notes = c["result"], c["by"], c["notes"]
        row.signed_by, row.signed_at, row.sign_note = user, utcnow(), note[:2000]
    audit(user, "test_cycle_signed_off", cycle_id, {"project": project, "counts": cycle["counts"], "note": note[:200]})
    return get(project, cycle_id)
