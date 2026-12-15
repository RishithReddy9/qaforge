"""Synchronous services: CI sync, auto-triage of new failures and retest-on-fix."""
from __future__ import annotations

from contextlib import nullcontext
from threading import Lock

from sqlalchemy import select

from app.core.observability import RunContext, audit, current_run_id, run_context, span
from app.db.base import new_id, utcnow
from app.db.models import AuditEvent, CIInventory, CIRunDetail, Defect, Failure, TestResult, TestRun, TraceLink
from app.db.session import session_scope
from app.mcp_client.gateway import mcp_gateway
from app.workspaces import context as wsx

_ci_locks: dict[str, Lock] = {}
_ci_lock_guard = Lock()
_triage_locks: dict[str, Lock] = {}


def sync_ci(project: str) -> dict:
    with _ci_lock_guard:
        lock = _ci_locks.setdefault(project, Lock())
    context = nullcontext() if current_run_id() else run_context(RunContext(run_id=new_id("ci_"), project=project, workflow="ci_sync"))
    with lock, wsx.use(project), context, span("ci_sync", "workflow") as trace:
        result = _sync_ci(project)
        trace["ok"] = not bool(result.get("errors"))
        return result


def _stored_id(s, project: str, run_id: str) -> str:
    """TestRun.external_id is unique across the database. If another workspace's repository already has a run with
    this id ('ui-tests#3'), ours is stored as '<KEY>/ui-tests#3'; the MCP gateway strips the prefix again."""
    other = s.scalar(select(TestRun.project).where(TestRun.external_id == run_id))
    return f"{project}/{run_id}" if other and other != project else run_id


def ci_inventory(project: str) -> dict:
    repo = wsx.repo_setting("github_repo", key=project)
    with session_scope() as s:
        item = s.get(CIInventory, project)
        if item is None or item.repo != repo:
            return {"workflows": [], "error": "", "checked_at": None}
        return {"workflows": item.workflows, "error": item.error, "checked_at": item.checked_at.isoformat() + "Z"}


def _sync_ci(project: str) -> dict:
    from datetime import datetime
    from app.core.config import settings

    if settings.ci_mode == "github" and not github_connected(project):
        return {"runs": 0, "new_failures": 0, "coverage_reports": 0, "errors": ["CI: choose a GitHub repository and branch in Setup."]}
    listed = mcp_gateway.call("api", "ci.list_runs", {}, timeout=180)
    runs = listed.get("runs", [])
    errors = ([f"CI: {listed['error']}"] if listed.get("error") else []) + [f"CI: {error}" for error in listed.get("errors", [])]
    if "workflows" in listed or listed.get("error"):
        repo = wsx.repo_setting("github_repo", key=project)
        with session_scope() as s:
            item = s.get(CIInventory, project)
            inventory = listed.get("workflows", item.workflows if item and item.repo == repo else [])
            s.merge(CIInventory(project=project, repo=repo, workflows=inventory, error="; ".join(errors)[:1500], checked_at=utcnow()))
    new_failures = 0
    for r in runs:
        with session_scope() as s:
            ext = _stored_id(s, project, r["id"])
            tr = s.scalar(select(TestRun).where(TestRun.external_id == ext))
            detail = s.get(CIRunDetail, tr.id) if tr else None
            if detail and detail.metadata_json.get("evidence") in ("reported", "expired") and tr.status == r["status"]:
                continue
            checked = detail.metadata_json.get("checked_at") if detail else None
            if checked and detail.metadata_json.get("evidence") == "no_report" and (utcnow() - datetime.fromisoformat(checked)).total_seconds() < 120:
                continue
        full = mcp_gateway.call("api", "ci.get_run", {"run_id": r["id"]}) if r["status"] != "running" else {"evidence": "pending"}
        if full.get("error"):
            errors.append(f"CI {r['id']}: {full['error']}")
        with session_scope() as s:
            ext = _stored_id(s, project, r["id"])
            tr = s.scalar(select(TestRun).where(TestRun.external_id == ext))
            if tr is None:
                try:
                    started = datetime.fromisoformat(r.get("started_at", ""))
                except ValueError:
                    started = utcnow()
                tr = TestRun(project=project, external_id=ext, pipeline=r["pipeline"], status=r["status"],
                             commit=r["commit"], started_at=started)
                s.add(tr)
                s.flush()
            tr.status = full.get("status", r["status"])
            if not full.get("error") and "results" in full:
                for old_res in s.scalars(select(TestResult).where(TestResult.test_run_id == tr.id)):
                    s.delete(old_res)
                for t in full.get("results", []):
                    s.add(TestResult(test_run_id=tr.id, test_name=t["test"], status=t["status"],
                                     duration_ms=t.get("duration_ms", 0), error=t.get("error", "")))
            evidence = "error" if full.get("error") else full.get("evidence", "reported" if full.get("results") else "no_report")
            meta = {k: r.get(k) for k in ("workflow_id", "workflow_path", "branch", "number", "attempt", "url")}
            meta.update(evidence=evidence, checked_at=utcnow().isoformat())
            s.merge(CIRunDetail(test_run_id=tr.id, metadata_json=meta, tests={t["test"]: {
                k: t[k] for k in ("name", "classname", "artifact", "report", "file", "case_refs") if k in t
            } for t in full.get("results", [])}))
            for t in full.get("results", []):
                if t["status"] == "failed":
                    f = s.scalar(select(Failure).where(Failure.ci_run_id == ext, Failure.test_name == t["test"]))
                    if f is None:
                        s.add(Failure(project=project, ci_run_id=ext, test_name=t["test"],
                                      evidence={"error": t.get("error", "")}))
                        new_failures += 1
    from app.coverage import service as coverage
    measured = coverage.collect(project, runs)
    out = {"runs": len(runs), "new_failures": new_failures, "coverage_reports": measured["stored"]}
    errors += measured["errors"]
    if errors:
        out["errors"] = errors
    return out


def auto_triage_new_failures(project: str, max_new: int = 10) -> list[str]:
    """Start the triage workflow for failures of FRESH finished runs that nobody has looked at yet.

    CI cannot call QAForge, so QAForge polls. Old history is ignored (CI_AUTO_TRIAGE_HOURS) and at most `max_new` workflows start per poll."""
    from datetime import timedelta

    from app.core.config import settings
    cutoff = utcnow() - timedelta(hours=settings.ci_auto_triage_hours)
    with session_scope() as s:
        todo = s.scalars(
            select(Failure.id).join(TestRun, TestRun.external_id == Failure.ci_run_id)
            .where(Failure.project == project, TestRun.project == project, Failure.status == "new",
                   Failure.workflow_run_id.is_(None), TestRun.status.in_(["failed", "passed"]),
                   TestRun.started_at >= cutoff)
            .order_by(TestRun.started_at, Failure.id).limit(max_new)
        ).all()
    return [rid for fid in todo if (rid := start_failure_triage(project, fid, "ci-poller", "ci_poll"))]


def start_failure_triage(project: str, failure_id: str, user: str, trigger: str = "manual") -> str | None:
    """Queue an imported failure once, even if a refresh and a poll overlap."""
    from app.workflows import engine

    with _ci_lock_guard:
        lock = _triage_locks.setdefault(project, Lock())
    with lock:
        with session_scope() as s:
            failure = s.get(Failure, failure_id)
            if failure is None or failure.project != project or failure.workflow_run_id:
                return None
            ci_run, test = failure.ci_run_id, failure.test_name
        rid = engine.start("failure_triage", project, test, {"ci_run_id": ci_run, "test": test}, user=user, trigger=trigger)
        with session_scope() as s:
            failure = s.get(Failure, failure_id)
            if failure:
                failure.workflow_run_id = rid
        return rid


def github_connected(project: str) -> bool:
    """A token is saved and this workspace has a repository. Checked on every poll, so no restart is needed."""
    from app.core.config import settings
    mapping = wsx.mapping(project)
    return settings.ci_mode == "github" and all(mapping[field] for field in ("github_repo", "github_branch"))


def poll_ci_once(project: str) -> dict:
    if not github_connected(project):
        return {"triage_started": 0, "skipped": "GitHub is not connected for this workspace"}
    return sync_and_triage(project)


def sync_and_triage(project: str) -> dict:
    res = sync_ci(project)
    res["triage_started"] = len(auto_triage_new_failures(project))
    return res


def retest_on_fix(project: str, defect_key: str) -> dict:
    """When a bug is marked fixed, re-run the tests linked to it (rerunning is the one write that needs no approval)."""
    with session_scope() as s:
        links = s.scalars(select(TraceLink).where(TraceLink.project == project, TraceLink.rel == "reported_as", TraceLink.dst_id == defect_key)).all()
        fids = [l.src_id for l in links]
        found = s.execute(select(Failure.test_name, TestRun.external_id, CIRunDetail.metadata_json)
                          .join(TestRun, TestRun.external_id == Failure.ci_run_id)
                          .outerjoin(CIRunDetail, CIRunDetail.test_run_id == TestRun.id)
                          .where(Failure.id.in_(fids), Failure.project == project, TestRun.project == project)
                          .order_by(TestRun.started_at.desc())).all() if fids else []
    by_workflow: dict = {}
    for test, run, metadata in found:
        workflow = (metadata or {}).get("workflow_id") or run.rpartition("#")[0]
        by_workflow.setdefault(workflow, (run, set()))[1].add(test)
    tests = sorted({t for t, _, _ in found})
    runs = []
    notes, errors = [], []
    with wsx.use(project):
        for run, test_names in by_workflow.values():
            args = {"run_id": run, "reason": f"{defect_key} fixed", "tests": sorted(test_names)}
            if "gha:" in run:
                args["latest_revision"] = True
            res = mcp_gateway.call("orchestrator", "ci.rerun_job", args)
            if isinstance(res, dict) and res.get("error"):
                errors.append(res["error"])
            else:
                runs.append(run)
                notes.append((res or {}).get("note", "rerun started"))
    audit("orchestrator", "retest_on_fix_failed" if errors else "retest_on_fix", defect_key, {"tests": tests, "errors": errors[:2]})
    if tests:
        from app.work.notices import notify
        notify(project, "retest", f"{defect_key} is fixed. " + (f"Rerun FAILED: {errors[0][:160]}" if errors else f"Retest: {'; '.join(notes)}"), "/triage")
    return {"defect": defect_key, "rerun_tests": [] if errors else tests, "runs": runs, "errors": errors,
            "note": "; ".join(notes)}


def close_fixed_bugs(project: str) -> list[str]:
    """A bug is closed when Jira puts it in the Done status category (whatever the status is called). Each bug that
    moves to Done has its linked tests rerun once."""
    with session_scope() as s:
        bugs = [(d.id, d.external_id, d.status) for d in s.scalars(select(Defect).where(
            Defect.project == project, Defect.external_id.is_not(None), Defect.status.in_(["filed", "closed"]))
            .order_by(Defect.created_at.desc()).limit(200))]
        retested = set(s.scalars(select(AuditEvent.target).where(AuditEvent.action == "retest_on_fix")))
    linked: set = set()
    with session_scope() as s:
        linked = set(s.scalars(select(TraceLink.dst_id).where(TraceLink.rel == "reported_as")))
    closed: list[str] = []
    with wsx.use(project):
        for did, key, status in bugs:
            if status == "closed" and (key in retested or key not in linked):
                continue
            issue = mcp_gateway.call("api", "jira.get_issue", {"key": key})
            if not isinstance(issue, dict) or issue.get("error"):
                continue
            issue = issue.get("issue", issue)
            if not (issue.get("done") or str(issue.get("status", "")).lower() in ("done", "closed")):
                continue
            with session_scope() as s:
                s.get(Defect, did).status = "closed"
            closed.append(key)
            if key in linked and key not in retested:
                retest_on_fix(project, key)
    return closed
