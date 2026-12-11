"""The test case library (QAForge is the system of record for test cases and their results).

A case enters the library when a person approves it at the review gate. Its current result is the newest of:
  * what a person recorded (pass / fail / blocked), and
  * the CI result of an automated test linked to it with @pytest.mark.case("<id>").
A case is "automated" only when such a test is in the repository's branch AND has passed in CI. Before that it is
"awaiting_approval" (a generated script is waiting for review), "awaiting_merge" (approved, not yet in the repository)
or "awaiting_ci" (merged, never passed). Otherwise it is "manual".
A result older than RESULT_MAX_AGE_DAYS counts as not run: last quarter's pass says nothing about this release."""
from __future__ import annotations

import os
import re
from datetime import timedelta
from typing import Optional

from sqlalchemy import delete, literal_column, select

from app.core.observability import audit
from app.db.base import utcnow
from app.db.models import Approval, CaseAutomation, CaseReview, Requirement, Script, TestCase, TestExecution, TestResult, TestRun, WorkflowRun
from app.db.session import session_scope

RESULTS = ("passed", "failed", "blocked")
# two results can carry the same timestamp (Windows clock resolution): the one saved later is the newer one
_NEWEST_EXECUTION = (TestExecution.executed_at.desc(), literal_column("test_executions.rowid").desc())
_MARK = re.compile(r"@pytest\.mark\.case\(\s*['\"]([\w.-]+)['\"]\s*\)[^\n]*\n(?:\s*@[^\n]*\n)*\s*(?:async\s+)?def\s+(test_\w+)")


class LibraryError(Exception):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


def max_age_days() -> int:
    try:
        return max(1, int(os.getenv("RESULT_MAX_AGE_DAYS", "30")))
    except ValueError:
        return 30


def _brief(c: TestCase) -> dict:
    return {"id": c.external_id or c.case_key, "title": c.title, "module": c.module, "priority": c.priority,
            "steps": c.steps or [], "expected": c.expected, "source": c.source}


def search(project: str, module: str = "", limit: int = 200) -> list[dict]:
    """Cases already in the library (the designer checks these so it does not write duplicates)."""
    with session_scope() as s:
        q = select(TestCase).where(TestCase.project == project, TestCase.status == "published").order_by(TestCase.external_id)
        rows = [c for c in s.scalars(q) if not module or (c.module or "").startswith(module)]
        return [_brief(c) for c in rows[:limit]]


def publish(project: str, run_id: str, case_keys: list[str], approval_id: str) -> list[dict]:
    """Put approved cases of a run into the library. Refused without that run's approved review."""
    with session_scope() as s:
        a = s.get(Approval, approval_id)
        if a is None or a.run_id != run_id or a.gate != "review" or a.status != "approved":
            raise LibraryError("these cases have not been approved by a person", 403)
        numbers = [int(m.group(1)) for x in s.scalars(select(TestCase.external_id)) if x and (m := re.fullmatch(r"C(\d+)", x))]
        n = max(numbers, default=9000)
        created = []
        rows = s.scalars(select(TestCase).where(TestCase.run_id == run_id, TestCase.project == project).order_by(TestCase.case_key))
        for c in rows:
            if c.case_key in case_keys and c.status in ("approved", "edited"):
                n += 1
                c.external_id, c.status = f"C{n}", "published"
                created.append({"id": c.external_id, "key": c.case_key, "title": c.title})
    audit("orchestrator", "test_cases_published", run_id, {"project": project, "count": len(created), "approval": approval_id})
    return created


def _marked(files: dict[str, str]) -> set[tuple[str, str, str]]:
    return {(m.group(1), m.group(2), path) for path, content in files.items() for m in _MARK.finditer(content)}


def _add(s, project: str, found: set[tuple[str, str, str]]) -> int:
    by_ref: dict[str, str] = {}
    for c in s.scalars(select(TestCase).where(TestCase.project == project, TestCase.status == "published")):
        by_ref[c.case_key] = c.id
        if c.external_id:
            by_ref[c.external_id] = c.id
    seen = {(x.case_id, x.test_name) for x in s.scalars(select(CaseAutomation).where(CaseAutomation.project == project))}
    added = 0
    for ref, test_name, path in sorted(found):
        case_id = by_ref.get(ref)
        if case_id and (case_id, test_name) not in seen:
            seen.add((case_id, test_name))
            s.add(CaseAutomation(project=project, case_id=case_id, test_name=test_name, path=path))
            added += 1
    return added


def link_automation(project: str, files: dict[str, str]) -> int:
    """Rebuild the case-to-automated-test links from the test sources in the repository ({path: content}). A script that
    has not been merged is not in them, so it links nothing."""
    with session_scope() as s:
        s.execute(delete(CaseAutomation).where(CaseAutomation.project == project))
        s.flush()
        return _add(s, project, _marked(files))


def _passed_once(s, project: str, names: set[str]) -> set[str]:
    """Which of these tests have ever passed in CI. A parametrised run ("test_x[chromium]") counts for "test_x"."""
    if not names:
        return set()
    q = (select(TestResult.test_name).join(TestRun, TestRun.id == TestResult.test_run_id)
         .where(TestRun.project == project, TestResult.status == "passed").distinct())
    return {n.split("[", 1)[0] for (n,) in s.execute(q)} & names


def _unmerged(s, project: str) -> set[str]:
    """Cases with an approved script that may still be waiting to be merged."""
    q = (select(Script.test_case_keys).join(WorkflowRun, WorkflowRun.id == Script.run_id)
         .where(WorkflowRun.project == project, Script.status == "proposed"))
    return {ref for (keys,) in s.execute(q) for ref in keys or []}


def _ci_results(s, project: str, names: set[str]) -> dict[str, dict]:
    """Newest finished CI result of each of these tests. A parametrised run ("test_x[chromium]") counts for "test_x"."""
    out: dict[str, dict] = {}
    if not names:
        return out
    q = (select(TestResult, TestRun).join(TestRun, TestRun.id == TestResult.test_run_id)
         .where(TestRun.project == project, TestResult.status.in_(["passed", "failed"]))
         .order_by(TestRun.started_at.desc(), literal_column("test_runs.rowid").desc()))
    for result, run in s.execute(q):
        name = result.test_name.split("[", 1)[0]
        if name not in names:
            continue
        have = out.get(name)
        if have is None:
            out[name] = {"status": result.status, "at": run.started_at, "run": run.external_id, "error": result.error}
        elif have["run"] == run.external_id and result.status == "failed":     # one failing variant fails the test
            have.update(status="failed", error=result.error)
    return out


def _awaiting(s, project: str) -> dict[str, str]:
    """Case id (as written in the library, e.g. C9001) -> the run whose generated script is waiting for a person."""
    q = (select(Script.test_case_keys, Script.run_id).join(WorkflowRun, WorkflowRun.id == Script.run_id)
         .where(WorkflowRun.project == project, WorkflowRun.status.in_(["running", "waiting_approval"]),
                Script.status.in_(["draft", "validated"])))
    return {ref: run_id for keys, run_id in s.execute(q) for ref in keys or []}


def cases(project: str) -> list[dict]:
    """Every case in the library with its current result."""
    cutoff = utcnow() - timedelta(days=max_age_days())
    with session_scope() as s:
        rows = list(s.scalars(select(TestCase).where(TestCase.project == project, TestCase.status == "published")
                              .order_by(TestCase.priority, TestCase.external_id)))
        links: dict[str, list[str]] = {}
        for link in s.scalars(select(CaseAutomation).where(CaseAutomation.project == project)):
            links.setdefault(link.case_id, []).append(link.test_name)
        linked = {n for v in links.values() for n in v}
        ci = _ci_results(s, project, linked)
        passed, unmerged = _passed_once(s, project, linked), _unmerged(s, project)
        waiting = _awaiting(s, project)
        stories = {r.id: {"key": r.external_id, "title": r.title}
                   for r in s.scalars(select(Requirement).where(Requirement.project == project))}
        flags = {f.case_id: f.reason for f in s.scalars(select(CaseReview).where(CaseReview.project == project))}
        manual: dict[str, TestExecution] = {}
        for e in s.scalars(select(TestExecution).where(TestExecution.project == project).order_by(*_NEWEST_EXECUTION)):
            manual.setdefault(e.case_id, e)
        out = []
        for c in rows:
            automated = sorted(links.get(c.id, []))
            runs = [ci[n] for n in automated if n in ci]
            candidates = []
            if runs:
                newest = max(r["at"] for r in runs)
                failed = [r for r in runs if r["status"] == "failed"]          # one failing test fails the case
                candidates.append({"status": "failed" if failed else "passed", "at": newest, "by": "CI", "source": "ci",
                                   "notes": (failed[0]["error"][:300] if failed else f"run {runs[0]['run']}")})
            m = manual.get(c.id)
            if m:
                candidates.append({"status": m.status, "at": m.executed_at, "by": m.executed_by, "source": "manual", "notes": m.notes})
            last = max(reversed(candidates), key=lambda x: x["at"], default=None)       # on a tie the person's result wins
            stale = bool(last and last["at"] < cutoff)
            out.append({"case_id": c.id, "id": c.external_id or c.case_key, "title": c.title, "module": c.module, "priority": c.priority,
                        "technique": c.technique, "preconditions": c.preconditions or [], "steps": c.steps or [], "expected": c.expected,
                        "origin": c.source, "story": stories.get(c.requirement_id), "automated_tests": automated,
                        "automation": ("automated" if any(n in passed for n in automated) else "awaiting_ci" if automated
                                       else "awaiting_approval" if c.external_id in waiting
                                       else "awaiting_merge" if c.external_id in unmerged else "manual"),
                        "automation_run": waiting.get(c.external_id, ""), "needs_review": flags.get(c.id, ""),
                        "result": "not_run" if not last or stale else last["status"], "stale": stale,
                        "last": None if not last else {**last, "at": last["at"].isoformat() + "Z"}})
    return out


def summary(project: str, rows: Optional[list[dict]] = None) -> dict:
    rows = cases(project) if rows is None else rows
    counts = {k: sum(r["result"] == k for r in rows) for k in (*RESULTS, "not_run")}
    p1 = [r for r in rows if r["priority"] == "P1"]
    return {"total": len(rows), **counts, "automated": sum(r["automation"] == "automated" for r in rows), "p1_total": len(p1),
            "p1_failed": [r["id"] for r in p1 if r["result"] in ("failed", "blocked")],
            "p1_not_run": [r["id"] for r in p1 if r["result"] == "not_run"], "max_age_days": max_age_days()}


def record(project: str, case_ids: list[str], status: str, notes: str, user: str) -> int:
    """A person records a result. Failed or blocked needs a note saying what happened."""
    notes = (notes or "").strip()[:2000]
    if status not in RESULTS:
        raise LibraryError(f"result must be one of: {', '.join(RESULTS)}")
    if status != "passed" and len(notes) < 5:
        raise LibraryError("say what happened: a failed or blocked result needs a note")
    ids = list(dict.fromkeys(case_ids))
    with session_scope() as s:
        rows = [s.get(TestCase, i) for i in ids]
        if not ids or any(c is None or c.project != project or c.status != "published" for c in rows):
            raise LibraryError("test case not found in this workspace", 404)
        for c in rows:
            s.add(TestExecution(project=project, case_id=c.id, status=status, notes=notes, executed_by=user))
        refs = [c.external_id or c.case_key for c in rows]
    audit(user, "test_result_recorded", ", ".join(refs)[:200], {"project": project, "status": status, "count": len(ids), "notes": notes[:200]})
    return len(ids)


def mark_reviewed(project: str, case_id: str, user: str) -> None:
    """A person looked at a flagged case and it is still right."""
    with session_scope() as s:
        c = s.get(TestCase, case_id)
        if c is None or c.project != project:
            raise LibraryError("test case not found in this workspace", 404)
        if (flag := s.get(CaseReview, case_id)) is not None:
            s.delete(flag)
        ref = c.external_id or c.case_key
    audit(user, "test_case_rechecked", ref, {"project": project})


def history(project: str, case_id: str, limit: int = 20) -> list[dict]:
    with session_scope() as s:
        c = s.get(TestCase, case_id)
        if c is None or c.project != project:
            raise LibraryError("test case not found in this workspace", 404)
        return [{"status": e.status, "notes": e.notes, "by": e.executed_by, "at": e.executed_at.isoformat() + "Z"}
                for e in s.scalars(select(TestExecution).where(TestExecution.case_id == case_id)
                                   .order_by(*_NEWEST_EXECUTION).limit(limit))]
