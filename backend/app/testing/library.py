"""The test case library (QAForge is the system of record for test cases and their results).

A case enters the library when a person approves it at the review gate. Its current result is the newest of:
  * what a person recorded (pass / fail / blocked), and
  * the CI result of an automated test linked to it with @pytest.mark.case("<id>").
A case is "automated" only when such a test is in the repository (merged) AND has passed in CI at least once,
"awaiting_approval" while a generated script is waiting for review, and "manual" otherwise.
A result older than RESULT_MAX_AGE_DAYS counts as not run: last quarter's pass says nothing about this release."""
from __future__ import annotations

import os
import re
from datetime import timedelta
from typing import Optional

from sqlalchemy import delete, literal_column, select

from app.core.observability import audit
from app.db.base import utcnow
from app.db.models import Approval, CIRunDetail, CaseAutomation, Requirement, Script, TestCase, TestExecution, TestResult, TestRun, WorkflowRun
from app.db.session import session_scope

RESULTS = ("passed", "failed", "blocked")
# two results can carry the same timestamp (Windows clock resolution): the one saved later is the newer one
_NEWEST_EXECUTION = (TestExecution.executed_at.desc(), literal_column("test_executions.rowid").desc())
_MARK = re.compile(r"@pytest\.mark\.case\(\s*['\"]([\w.-]+)['\"]\s*\)[^\n]*\n(?:\s*@[^\n]*\n)*\s*(?:async\s+)?def\s+(test_\w+)")
_JS_MARK = re.compile(r"\[case:([\w.-]+)\]", re.I)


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
    found = {(m.group(1), m.group(2), path) for path, content in files.items() if path.endswith(".py") for m in _MARK.finditer(content)}
    found.update((match[1], match[0], path) for path, content in files.items()
                 if path.endswith((".js", ".jsx", ".ts", ".tsx")) for match in _JS_MARK.finditer(content))
    return found


def case_markers(files: dict[str, str]) -> set[str]:
    return {ref for ref, _, _ in _marked(files)}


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
    """Rebuild the case-to-automated-test links from the repository's test sources ({path: content}). Only merged code
    counts: a script still waiting on its branch is not in these files."""
    with session_scope() as s:
        s.execute(delete(CaseAutomation).where(CaseAutomation.project == project))
        s.flush()
        return _add(s, project, _marked(files))


def _case_ci_results(s, project: str, linked: dict[str, list[CaseAutomation]], refs: dict[str, str]) -> tuple[dict, set[str]]:
    """Match tagged CI evidence to merged test markers and keep workflow and matrix identities separate."""
    from app.workspaces.context import repo_setting

    branch = repo_setting("github_branch", key=project)
    by_name: dict = {}
    for case_id, rows in linked.items():
        for row in rows:
            by_name.setdefault(row.test_name, []).append((case_id, row.path))
    out: dict = {}
    passed: set[str] = set()
    if not by_name:
        return out, passed
    q = (select(TestResult, TestRun, CIRunDetail).join(TestRun, TestRun.id == TestResult.test_run_id)
         .outerjoin(CIRunDetail, CIRunDetail.test_run_id == TestRun.id)
         .where(TestRun.project == project, TestResult.status.in_(["passed", "failed"]))
         .order_by(TestRun.started_at.desc(), literal_column("test_runs.rowid").desc()))
    for result, run, detail in s.execute(q):
        meta = detail.metadata_json if detail else {}
        if meta.get("branch") and meta["branch"] != branch:
            continue
        evidence = detail.tests.get(result.test_name, {}) if detail else {}
        normalized = (evidence.get("name") or result.test_name).split("[", 1)[0].strip()
        case_ids = {refs[ref] for ref in evidence.get("case_refs", []) if ref in refs and refs[ref] in linked}
        if not evidence.get("case_refs"):
            matching = by_name.get(normalized, [])
            file = evidence.get("file")
            if file:
                matching = [(case_id, path) for case_id, path in matching if path == file or path.endswith(f"/{file}")]
            if len(matching) == 1:
                case_ids.add(matching[0][0])
        for case_id in case_ids:
            if result.status == "passed":
                passed.add(case_id)
            identity = (meta.get("workflow_id") or run.pipeline, result.test_name)
            current = out.setdefault(case_id, {})
            current.setdefault(identity, {"status": result.status, "at": run.started_at, "run": run.external_id, "error": result.error})
    return out, passed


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
        links: dict[str, list[CaseAutomation]] = {}
        for link in s.scalars(select(CaseAutomation).where(CaseAutomation.project == project)):
            links.setdefault(link.case_id, []).append(link)
        refs = {ref: c.id for c in rows for ref in (c.case_key, c.external_id) if ref}
        ci, passed = _case_ci_results(s, project, links, refs)
        waiting = _awaiting(s, project)
        stories = {r.id: {"key": r.external_id, "title": r.title}
                   for r in s.scalars(select(Requirement).where(Requirement.project == project))}
        manual: dict[str, TestExecution] = {}
        for e in s.scalars(select(TestExecution).where(TestExecution.project == project).order_by(*_NEWEST_EXECUTION)):
            manual.setdefault(e.case_id, e)
        out = []
        for c in rows:
            automated = sorted({link.test_name for link in links.get(c.id, [])})
            runs = list(ci.get(c.id, {}).values())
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
                        "automation": "automated" if c.id in passed else "awaiting_approval" if c.external_id in waiting else "manual",
                        "automation_run": waiting.get(c.external_id, ""),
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


def history(project: str, case_id: str, limit: int = 20) -> list[dict]:
    with session_scope() as s:
        c = s.get(TestCase, case_id)
        if c is None or c.project != project:
            raise LibraryError("test case not found in this workspace", 404)
        return [{"status": e.status, "notes": e.notes, "by": e.executed_by, "at": e.executed_at.isoformat() + "Z"}
                for e in s.scalars(select(TestExecution).where(TestExecution.case_id == case_id)
                                   .order_by(*_NEWEST_EXECUTION).limit(limit))]
