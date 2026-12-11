"""Synchronous services: CI sync, impact-based regression, retest-on-fix, metrics, insights / release readiness."""
from __future__ import annotations

import threading

from sqlalchemy import func, select

from app.agents.ops_agents import ImpactAnalyzer, Insights
from app.core.redaction import clean
from app.core.observability import RunContext, audit, run_context, span
from app.db.base import utcnow
from app.db.models import (Defect, Failure, QuarantinedTest, Requirement, TestCase, TestResult, TestRun, TraceLink,
                           WorkflowRun)
from app.db.session import session_scope
from app.mcp_client.gateway import mcp_gateway
from app.services import actions
from app.testing import library
from app.workspaces import context as wsx


_ci_locks: dict[str, threading.Lock] = {}


def sync_ci(project: str) -> dict:
    # The poller and a workspace sync both come here. Two at once would each save the same new run.
    with _ci_locks.setdefault(project, threading.Lock()), wsx.use(project):
        return _sync_ci(project)


def _stored_id(s, project: str, run_id: str) -> str:
    """TestRun.external_id is unique across the database. If another workspace's repository already has a run with
    this id ('ui-tests#3'), ours is stored as '<KEY>/ui-tests#3'; the MCP gateway strips the prefix again."""
    other = s.scalar(select(TestRun.project).where(TestRun.external_id == run_id))
    return f"{project}/{run_id}" if other and other != project else run_id


def _sync_ci(project: str) -> dict:
    listed = mcp_gateway.call("api", "ci.list_runs", {})
    runs = listed.get("runs", [])
    new_failures = 0
    for r in runs:
        full = mcp_gateway.call("api", "ci.get_run", {"run_id": r["id"]})
        with session_scope() as s:
            ext = _stored_id(s, project, r["id"])
            tr = s.scalar(select(TestRun).where(TestRun.external_id == ext))
            if tr is not None and (tr.status == "running" or not s.scalar(
                    select(func.count()).select_from(TestResult).where(TestResult.test_run_id == tr.id))):
                # refresh a build that was still running (or had no results) at the last sync
                for old_res in s.scalars(select(TestResult).where(TestResult.test_run_id == tr.id)):
                    s.delete(old_res)
                tr.status = full.get("status", tr.status)
                for t in full.get("results", []):
                    s.add(TestResult(test_run_id=tr.id, test_name=t["test"], status=t["status"],
                                     duration_ms=t.get("duration_ms", 0), error=clean(t.get("error", ""))))
            if tr is None:
                from datetime import datetime
                try:
                    started = datetime.fromisoformat(r.get("started_at", ""))
                except ValueError:
                    started = utcnow()
                tr = TestRun(project=project, external_id=ext, pipeline=r["pipeline"], status=r["status"],
                             commit=r["commit"], started_at=started)
                s.add(tr)
                s.flush()
                for t in full.get("results", []):
                    s.add(TestResult(test_run_id=tr.id, test_name=t["test"], status=t["status"],
                                     duration_ms=t.get("duration_ms", 0), error=clean(t.get("error", ""))))
            for t in full.get("results", []):
                if t["status"] == "failed":
                    f = s.scalar(select(Failure).where(Failure.ci_run_id == ext, Failure.test_name == t["test"]))
                    if f is None:
                        s.add(Failure(project=project, ci_run_id=ext, test_name=t["test"],
                                      evidence={"error": clean(t.get("error", ""))}))
                        new_failures += 1
    from app.coverage import service as coverage
    measured = coverage.collect(project, runs)
    out = {"runs": len(runs), "new_failures": new_failures, "coverage_reports": measured["stored"]}
    errors = ([f"CI: {listed['error']}"] if listed.get("error") else []) + measured["errors"]
    if errors:
        out["errors"] = errors
    return out


def auto_triage_new_failures(project: str, max_new: int = 10) -> list[str]:
    """Start the triage workflow for failures of FRESH finished runs that nobody has looked at yet.

    QAForge polls the CI system for finished runs. Old history is ignored (CI_AUTO_TRIAGE_HOURS) and at most
    `max_new` workflows start per poll."""
    from datetime import timedelta

    from app.core.config import settings
    from app.workflows import engine
    cutoff = utcnow() - timedelta(hours=settings.ci_auto_triage_hours)
    started: list[str] = []
    with session_scope() as s:
        rows = s.execute(select(Failure, TestRun).join(TestRun, TestRun.external_id == Failure.ci_run_id)
                         .where(Failure.project == project, Failure.status == "new", Failure.workflow_run_id.is_(None),
                                TestRun.status.in_(["failed", "passed"]), TestRun.started_at >= cutoff)
                         .order_by(TestRun.started_at)).all()
        todo = [(f.id, f.ci_run_id, f.test_name) for f, _ in rows][:max_new]
    for fid, ci_run, test in todo:
        rid = engine.start("failure_triage", project, test, {"ci_run_id": ci_run, "test": test}, user="ci-poller", trigger="ci_poll")
        with session_scope() as s:
            f = s.get(Failure, fid)
            if f:
                f.workflow_run_id = rid          # claim it so the next poll does not start a second triage
        started.append(rid)
    return started


def poll_ci_once(project: str) -> dict:
    res = sync_ci(project)
    res["triage_started"] = len(auto_triage_new_failures(project))
    return res


def _simple_run(workflow: str, project: str, subject: str):
    with session_scope() as s:
        wr = WorkflowRun(workflow=workflow, project=project, subject=subject, trigger="manual")
        s.add(wr)
        s.flush()
        return wr.id


def _finish_run(run_id: str, result: dict, ctx: RunContext, error: str = "") -> None:
    with session_scope() as s:
        wr = s.get(WorkflowRun, run_id)
        wr.status, wr.result, wr.error = ("failed" if error else "completed"), result, clean(error)
        wr.tokens, wr.steps, wr.ended_at, wr.current_step = ctx.tokens_used, ctx.steps, utcnow(), "done"


def run_impact(project: str, base: str = "HEAD~1", head: str = "HEAD") -> dict:
    run_id = _simple_run("impact_analysis", project, f"{base}..{head}")
    ctx = RunContext(run_id=run_id, project=project, workflow="impact_analysis")
    with run_context(ctx), span("workflow:impact_analysis", "workflow"):
        try:
            res, extra = ImpactAnalyzer(project).analyse(base, head)
            selected = [t.model_dump() for t in res.selected_tests]
            total = len(extra["all_tests"]) or 1
            saving = round(100 * (1 - len(selected) / total)) if selected else 0
            out = {"summary": res.summary, "changed_modules": res.changed_modules, "changed_files": extra["changed_files"],
                   "selected_tests": selected, "total_tests": total, "runtime_saving_pct": saving}
            _finish_run(run_id, out, ctx)
            return {"run_id": run_id, **out}
        except Exception as e:
            _finish_run(run_id, {}, ctx, f"{type(e).__name__}: {e}")
            raise


def poll_targets() -> list[str]:
    """The workspaces whose CI results to look for now. Asked on every round, so a workspace connected while
    QAForge is running is picked up without a restart."""
    from app.connections.store import github_connected
    from app.workspaces import service as workspaces
    if not github_connected():
        return []
    return [key for key in workspaces.all_keys() if wsx.mapping(key)["github_repo"]]


def retest_on_fix(project: str, defect_key: str) -> dict:
    """When a bug is marked fixed, re-run the tests linked to it (reversible: no approval needed)."""
    with session_scope() as s:
        failures = s.scalars(select(TraceLink).where(TraceLink.rel == "reported_as", TraceLink.dst_id == defect_key)).all()
        fids = [l.src_id for l in failures]
        tests = [f.test_name for f in s.scalars(select(Failure).where(Failure.id.in_(fids)))] if fids else []
        runs = {f.ci_run_id for f in s.scalars(select(Failure).where(Failure.id.in_(fids)))} if fids else set()
    failed: list[str] = []
    details: list[str] = []
    with wsx.use(project):
        for r in sorted(runs):
            res, error = actions.attempt("orchestrator", "ci.rerun_job",
                                         {"run_id": r, "reason": f"{defect_key} marked fixed", "tests": tests})
            if error:
                failed.append(f"{r}: {error}")
            elif res.get("detail"):
                details.append(res["detail"])
    audit("orchestrator", "retest_failed" if failed else "retest_on_fix", defect_key, {"tests": tests, "failed": failed})
    return {"defect": defect_key, "rerun_tests": [] if failed else tests, "runs": sorted(runs), "failed": failed,
            "detail": " ".join(dict.fromkeys(details))}


def compute_metrics(project: str) -> dict:
    with session_scope() as s:
        ai_cases = s.scalars(select(TestCase).where(TestCase.project == project, TestCase.source == "ai",
                                                    TestCase.run_id.is_not(None))).all()
        reviewed = [c for c in ai_cases if c.status in ("approved", "edited", "rejected", "published")]
        accepted = [c for c in reviewed if c.status != "rejected"]
        edited = [c for c in ai_cases if c.status == "edited"]
        reqs = s.scalars(select(Requirement).where(Requirement.project == project)).all()
        req_keys_with_tests = set(s.scalars(select(TraceLink.src_id).where(TraceLink.rel == "tested_by")))
        active = [r for r in reqs if r.status not in ("To Do",)]
        traced = [r for r in active if r.external_id in req_keys_with_tests or r.status == "Done"]
        open_p1 = s.scalar(select(func.count()).select_from(Defect).where(Defect.project == project, Defect.severity == "P1",
                                                                          Defect.status == "filed")) or 0
        open_defects = s.scalar(select(func.count()).select_from(Defect).where(Defect.project == project, Defect.status == "filed")) or 0
        last_run = s.scalar(select(TestRun).where(TestRun.project == project).order_by(TestRun.started_at.desc()))
        failing = 0
        total_tests = 0
        if last_run:
            res = s.scalars(select(TestResult).where(TestResult.test_run_id == last_run.id)).all()
            total_tests, failing = len(res), sum(1 for r in res if r.status == "failed")
        failures = s.scalars(select(Failure).where(Failure.project == project)).all()
        triaged = [f for f in failures if f.category]
        quarantined = s.scalar(select(func.count()).select_from(QuarantinedTest)) or 0
        runs = s.scalars(select(WorkflowRun).where(WorkflowRun.project == project)).all()
        total_cost = sum(r.cost_usd or 0 for r in runs)
        total_tokens = sum(r.tokens or 0 for r in runs)
    acceptance = round(100 * len(accepted) / len(reviewed)) if reviewed else 0
    traceability = round(100 * len(traced) / len(active)) if active else 0
    pass_rate = round(100 * (total_tests - failing) / total_tests) if total_tests else 100
    tests = library.summary(project)
    unrun = tests["not_run"] / tests["total"] if tests["total"] else 0
    untested = 10 * len(tests["p1_failed"]) + 20 * unrun             # failed P1 cases, and cases nobody has run
    readiness = max(0, min(100, round(100 - 25 * open_p1 - 6 * failing - 0.3 * (100 - traceability) - 2 * quarantined - min(untested, 40))))
    return {"ai_cases_generated": len(ai_cases), "ai_cases_reviewed": len(reviewed), "approved_cases": len(accepted),
            "edited_cases": len(edited), "acceptance_rate": acceptance, "traceability": traceability,
            "open_p1": open_p1, "open_defects": open_defects, "last_run": last_run.external_id if last_run else None,
            "failing_tests": failing, "pass_rate": pass_rate, "failures_total": len(failures),
            "failures_triaged": len(triaged), "quarantined_tests": quarantined, "readiness": readiness, "tests": tests,
            "workflow_runs": len(runs), "total_cost_usd": round(total_cost, 4), "total_tokens": total_tokens}


def insights_report(project: str) -> dict:
    run_id = _simple_run("insights", project, "release_readiness")
    ctx = RunContext(run_id=run_id, project=project, workflow="insights")
    with run_context(ctx), span("workflow:insights", "workflow"):
        m = compute_metrics(project)
        rep = Insights(project).report(m)
        reasons = []
        if m["open_p1"]:
            reasons.append(f"{m['open_p1']} open P1 defect(s)")
        if m["failing_tests"]:
            reasons.append(f"{m['failing_tests']} failing test(s) in {m['last_run']}")
        if m["traceability"] < 95:
            reasons.append(f"traceability {m['traceability']}% (< 95%)")
        if m["tests"]["p1_failed"]:
            reasons.append(f"{len(m['tests']['p1_failed'])} P1 test case(s) failed or blocked")
        if m["tests"]["not_run"]:
            reasons.append(f"{m['tests']['not_run']} of {m['tests']['total']} test cases not run")
        if m["quarantined_tests"]:
            reasons.append(f"{m['quarantined_tests']} quarantined flaky test(s)")
        out = {"metrics": m, "report": rep.model_dump(), "readiness": m["readiness"], "reasons": reasons}
        _finish_run(run_id, out, ctx)
        return {"run_id": run_id, **out}
