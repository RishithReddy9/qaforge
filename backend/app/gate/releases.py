"""One release at a glance (RG4): its test cycles, what did not pass, who signed off, and the P1 bugs still open."""
from __future__ import annotations

from sqlalchemy import select

from app.db.models import Defect
from app.db.session import session_scope
from app.testing import cycles


def overview(project: str) -> list[dict]:
    by_release: dict[str, list[dict]] = {}
    for c in cycles.all_cycles(project):
        if c["release"]:
            by_release.setdefault(c["release"], []).append(c)
    with session_scope() as s:
        open_p1 = [{"key": d.external_id, "title": d.title} for d in s.scalars(select(Defect).where(
            Defect.project == project, Defect.severity == "P1", Defect.status == "filed")) if d.external_id]
    out = []
    for release, found in by_release.items():
        counts = {k: sum(c["counts"][k] for c in found) for k in cycles.OUTCOMES}
        not_passed = [{"cycle": c["name"], "id": x["id"], "title": x["title"], "result": x["result"], "notes": x["notes"]}
                      for c in found for x in c["cases"] if x["result"] != "passed"]
        unsigned = [c["name"] for c in found if not c["signed_at"]]
        warnings = []
        if counts["failed"] or counts["blocked"]:
            warnings.append(f"{counts['failed'] + counts['blocked']} test case(s) failed or blocked")
        if counts["not_run"]:
            warnings.append(f"{counts['not_run']} test case(s) not run")
        if unsigned:
            warnings.append(f"Not signed off: {', '.join(unsigned)}")
        if open_p1:
            warnings.append(f"{len(open_p1)} open P1 bug(s) in the project")
        out.append({"release": release, "total": sum(c["total"] for c in found), "counts": counts, "warnings": warnings,
                    "cycles": [{k: c[k] for k in ("id", "name", "total", "counts", "signed_by", "signed_at", "sign_note")} for c in found],
                    "not_passed": not_passed[:100], "open_p1": open_p1})
    return out
