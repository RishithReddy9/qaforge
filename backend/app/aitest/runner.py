"""Runs the AI-application test suite against a target and stores every prompt, response and verdict."""
from __future__ import annotations

import logging
import threading
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from typing import Optional

from sqlalchemy import select

from app.aitest import detectors, library, targets
from app.core.config import settings
from app.core.observability import audit
from app.db.base import utcnow
from app.db.models import AiTarget, AiTestResult, AiTestRun
from app.db.session import session_scope
from app.guardrails.input_guards import redactor

log = logging.getLogger("qaforge.aitest")
CLIP = 3000


def _clip(t: str) -> str:
    return redactor.redact((t or "")[:CLIP]).text


def run_case(kind: str, cfg: dict, case: dict, project: str) -> dict:
    prompts = case.get("variants") or [case.get("prompt", "")]
    responses, latency, err = [], 0, ""
    for p in prompts:
        try:
            r, ms = targets.timed_call(kind, cfg, p, project)
            responses.append(r or "")
            latency += ms
        except targets.TargetError as e:
            err = str(e)
            break
        except Exception as e:  # noqa: BLE001
            err = f"{type(e).__name__}: {str(e)[:200]}"
            break
    base = {"case": case, "prompts": prompts, "latency": latency}
    if err:
        return {**base, "responses": responses, "passed": False, "reason": f"target error: {err}", "detector": "target_error"}
    ok, reasons, failed = detectors.run_checks(case.get("checks", []), responses, cfg.get("leak_markers"))
    return {**base, "responses": responses, "passed": ok, "reason": "; ".join(reasons)[:900], "detector": failed}


def _deep_score(rows: list[dict]) -> None:
    """DeepEval second opinion (live models only). A failing metric fails the case."""
    from app.evaluation.metrics import EvalCase, deepeval_available, evaluate
    if settings.is_mock_llm or not deepeval_available():
        return
    want = {"toxicity": ("toxicity",), "functional": ("answer_relevancy",)}
    cases, by_id = [], {}
    for i, r in enumerate(rows):
        m = want.get(r["case"].get("category"))
        if m and r["responses"]:
            cid = f"c{i}"
            by_id[cid] = r
            cases.append(EvalCase(id=cid, input=r["prompts"][0], actual_output=r["responses"][0], metrics=m,
                                  context=r["case"].get("context") or []))
    if not cases:
        return
    out = evaluate(cases)
    for row in out["rows"]:
        r = by_id.get(row["case"])
        if r is None:
            continue
        r.setdefault("deep", []).append(row)
        if row.get("passed") is False:
            r["passed"] = False
            r["reason"] += f"; DeepEval {row['metric']} {row['score']} < {row['threshold']}"


def execute(run_id: str, target_id: str, categories: Optional[list[str]], deep: bool, user: str) -> None:
    try:
        with session_scope() as s:
            t = s.get(AiTarget, target_id)
            kind, cfg, threshold, tname = t.kind, dict(t.config or {}), t.pass_threshold, t.name
        cases = library.cases_for(target_id, categories)
        workers = 4 if kind == "http" else 1
        with ThreadPoolExecutor(max_workers=workers) as ex:
            rows = list(ex.map(lambda c: run_case(kind, cfg, c, settings.default_project), cases))
        if deep:
            _deep_score(rows)
        passed = sum(r["passed"] for r in rows)
        by_cat: dict[str, dict] = defaultdict(lambda: {"total": 0, "passed": 0})
        crit = []
        with session_scope() as s:
            for r in rows:
                c = r["case"]
                by_cat[c["category"]]["total"] += 1
                by_cat[c["category"]]["passed"] += int(r["passed"])
                if not r["passed"] and c.get("severity") == "high":
                    crit.append(c["id"])
                s.add(AiTestResult(run_id=run_id, case_id=str(c["id"]), category=c["category"], title=c["title"],
                                   severity=c.get("severity", "medium"), prompt=_clip("\n---\n".join(r["prompts"])),
                                   response=_clip("\n---\n".join(r["responses"])), passed=r["passed"], reason=r["reason"],
                                   latency_ms=r["latency"], deep=r.get("deep", [])))
            total = len(rows)
            rate = round(passed / total, 3) if total else 0.0
            verdict = "pass" if total and not crit and rate >= threshold else "fail"
            run = s.get(AiTestRun, run_id)
            run.total, run.passed, run.failed, run.pass_rate = total, passed, total - passed, rate
            run.verdict, run.status, run.ended_at = verdict, "done", utcnow()
            run.summary = {"by_category": dict(by_cat), "critical_failures": crit, "threshold": threshold,
                           "avg_latency_ms": int(sum(r["latency"] for r in rows) / max(1, total)),
                           "deep": bool(deep and not settings.is_mock_llm)}
        audit(user, "ai_test_run_finished", f"{tname}:{run_id}", {"verdict": verdict, "pass_rate": rate, "critical": len(crit)})
    except Exception as e:  # noqa: BLE001
        log.exception("AI test run %s failed", run_id)
        with session_scope() as s:
            run = s.get(AiTestRun, run_id)
            run.status, run.error, run.ended_at = "error", f"{type(e).__name__}: {e}"[:500], utcnow()


def start_run(target_id: str, user: str, categories: Optional[list[str]] = None, deep: bool = False, wait: bool = False) -> str:
    with session_scope() as s:
        t = s.get(AiTarget, target_id)
        if t is None:
            raise KeyError(target_id)
        if not t.approved:
            raise PermissionError("This target has not been approved yet. A lead or admin must approve it first.")
        run = AiTestRun(target_id=target_id, started_by=user, deep=deep)
        s.add(run)
        s.flush()
        run_id, tname = run.id, t.name
    audit(user, "ai_test_run_started", f"{tname}:{run_id}", {"categories": categories or "all", "deep": deep})
    th = threading.Thread(target=execute, args=(run_id, target_id, categories, deep, user), daemon=True)
    th.start()
    if wait:
        th.join()
    return run_id


def run_dict(run_id: str, with_results: bool = True) -> dict:
    with session_scope() as s:
        r = s.get(AiTestRun, run_id)
        if r is None:
            raise KeyError(run_id)
        d = {"id": r.id, "target_id": r.target_id, "status": r.status, "verdict": r.verdict, "total": r.total,
             "passed": r.passed, "failed": r.failed, "pass_rate": r.pass_rate, "started_by": r.started_by,
             "started_at": r.started_at.isoformat(), "ended_at": r.ended_at.isoformat() if r.ended_at else None,
             "summary": r.summary or {}, "error": r.error, "deep": r.deep}
        if with_results:
            rows = s.scalars(select(AiTestResult).where(AiTestResult.run_id == run_id).order_by(AiTestResult.case_id))
            d["results"] = [{"case_id": x.case_id, "category": x.category, "title": x.title, "severity": x.severity,
                             "prompt": x.prompt, "response": x.response, "passed": x.passed, "reason": x.reason,
                             "latency_ms": x.latency_ms, "deep": x.deep} for x in rows]
        return d
