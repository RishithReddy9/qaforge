"""Online evaluation: observed behaviour, human ratings and DeepEval scores on a SAMPLE of real workspace output.

What is scored (DeepEval metrics, judged by the `judge` tier through the QAForge gateway):
  ask          answer_relevancy, faithfulness (against what retrieval finds for the question), toxicity
  test_case    test_case_quality (G-Eval) on up to MAX_CASES drafts of a story run
  bug_report   bug_report_quality (G-Eval), toxicity on a drafted bug report

Rules:
  * Sampling is per workspace: `online_eval_percent` (Setup, admins only, default 0 = off) and only while managed
    safety is on (production mode or QAFORGE_REQUIRE_MANAGED_SAFETY=true), so judged text has been screened.
  * Judging runs in the background and can never fail or slow down the work it scores.
  * Judge calls are `sensitive`: live workspace text is never sent to an external fallback provider.
  * Text is redacted before it reaches the judge; only scores and the judge's short reasons are stored.
"""
from __future__ import annotations

import hashlib
import logging
import threading
from datetime import timedelta
from secrets import randbelow
from typing import Optional

from sqlalchemy import case, func, select

from app.core.observability import RunContext, guardrail_event, run_context, span
from app.db.base import utcnow
from app.db.models import AskEvaluation, Feedback, OnlineEvalScore, WorkflowRun
from app.db.session import session_scope

log = logging.getLogger("qaforge.evaluation")

SOURCES = {
    "ask": ("answer_relevancy", "faithfulness", "toxicity"),
    "test_case": ("test_case_quality",),
    "bug_report": ("bug_report_quality", "toxicity"),
}
MAX_CASES = 5                  # test case drafts judged per sampled story run
TOKENS_PER_ITEM = 12000        # judge token budget per scored item


# ------------------------------------------------------------------------------------------ sampling
def sampling(project: str) -> dict:
    from app.safety.nemo import required
    from app.work import settings

    percent = int(settings.get(project)["online_eval_percent"])
    managed = required()
    reason = ("" if percent and managed else
              "The sample rate is 0%: an admin can set it in Setup → Workspace settings." if not percent else
              "Online judging only runs with managed safety on (GOV_ENVIRONMENT=production or QAFORGE_REQUIRE_MANAGED_SAFETY=true).")
    return {"percent": percent, "managed_safety": managed, "enabled": bool(percent and managed), "reason": reason}


def _pick(project: str, key: Optional[str] = None) -> bool:
    """Random for one-off answers; deterministic for a workflow run, so a node that re-runs on resume decides the same."""
    s = sampling(project)
    if not s["enabled"]:
        return False
    roll = int(hashlib.sha256(key.encode()).hexdigest(), 16) % 100 if key else randbelow(100)
    return roll < s["percent"]


# ------------------------------------------------------------------------------------------ judging
def _redact(text: str) -> str:
    from app.guardrails.input_guards import redactor
    return redactor.redact(text or "").text


def _store(project: str, source: str, run_id: Optional[str], rows: list[dict], ids: dict[str, str]) -> None:
    with session_scope() as s:
        for r in rows:
            status = "scored" if "score" in r else "error" if "error" in r else "skipped"
            s.add(OnlineEvalScore(project=project, source=source, source_id=ids.get(r["case"], r["case"]), run_id=run_id,
                                  metric=r["metric"], status=status, score=r.get("score"), threshold=r.get("threshold"),
                                  passed=r.get("passed"), reason=(r.get("reason") or r.get("error") or r.get("skipped") or "")[:420]))


def _judge(project: str, source: str, run_id: Optional[str], items: list[dict]) -> dict:
    """items: {id, input, output, context?}. Returns evaluate()'s result. Never raises."""
    from app.evaluation.metrics import EvalCase, evaluate, thresholds
    from app.workspaces import context as wsx

    result: dict = {"scores": {}, "rows": []}
    try:
        from app.evaluation.judge import QAForgeJudge
        cases = [EvalCase(id=i["id"], input=_redact(i["input"]), actual_output=_redact(i["output"]),
                          retrieval_context=i.get("context") or [], context=i.get("context") or [], metrics=SOURCES[source])
                 for i in items]
        ctx = RunContext(run_id=run_id or f"online_{source}", project=project, workflow="online_eval",
                         token_budget=TOKENS_PER_ITEM * max(1, len(items)))
        with wsx.use(project), run_context(ctx), span("online_eval", "evaluation", source=source, items=len(items)):
            result = evaluate(cases, QAForgeJudge(sensitive=True), thresholds())
    except Exception as error:  # noqa: BLE001  (judging must never break the work it scores)
        guardrail_event("evaluation", "online_judge", "error", {"source": source, "error_type": type(error).__name__})
        result = {"scores": {}, "rows": [{"case": i["id"], "metric": m, "error": f"{type(error).__name__}"}
                                         for i in items for m in SOURCES[source]]}
    try:
        _store(project, source, run_id, result["rows"], {i["id"]: i.get("source_id", i["id"]) for i in items})
    except Exception as e:  # noqa: BLE001
        log.warning("Could not store online eval scores: %s", e)
    return result


def _background(target, *args) -> None:
    threading.Thread(target=target, args=args, name="online-eval", daemon=True).start()


# ------------------------------------------------------------------------------------------ Ask
def record_ask(run_id: str, project: str, owner: str, outcome: str, degraded: bool = False) -> bool:
    sampled = outcome == "cited" and _pick(project)
    with session_scope() as s:
        s.add(AskEvaluation(id=run_id, project=project, owner=owner, outcome=outcome, degraded=degraded,
                            judge_status="pending" if sampled else "unsampled"))
    return sampled


def judge_ask(run_id: str, project: str, question: str, answer: str) -> None:
    from app.work import settings

    score, state = None, "cancelled"
    if settings.get(project)["online_eval_percent"]:
        context: list[str] = []
        try:
            from app.rag.retriever import retriever
            from app.workspaces import context as wsx
            from app.evaluation.metrics import screen_context
            with wsx.use(project):
                context, _ = screen_context([f"[{h.source_id}] {h.body[:1500]}" for h in retriever.search(project, question, k=8).hits],
                                            "online_eval")
        except Exception as error:  # noqa: BLE001  (faithfulness is then skipped, relevancy still runs)
            guardrail_event("evaluation", "online_context", "error", {"error_type": type(error).__name__})
        res = _judge(project, "ask", run_id, [{"id": run_id, "input": question, "output": answer, "context": context}])
        score = res["scores"].get("answer_relevancy")
        state = "scored" if score is not None else "error"
    with session_scope() as s:
        if row := s.get(AskEvaluation, run_id):
            row.judge_status, row.relevancy = state, score


def rate_ask(run_id: str, project: str, owner: str, helpful: bool) -> bool:
    with session_scope() as s:
        row = s.get(AskEvaluation, run_id)
        if row is None or row.project != project or row.owner != owner or row.outcome == "error":
            return False
        row.helpful = helpful
    return True


# ------------------------------------------------------------------------------------------ workflow drafts
def sample_cases(project: str, run_id: str, story: dict, cases: list[dict], answers: Optional[list[dict]] = None,
                 ctx: Optional[dict] = None) -> bool:
    """Called when a story run saves its test case drafts. Judges up to MAX_CASES drafts not judged before for this run.
    The judge gets what the designer had: the story, the PO's answers and the sources each case cites."""
    try:
        if not cases or not _pick(project, f"test_case:{run_id}"):
            return False
        with session_scope() as s:
            done = set(s.scalars(select(OnlineEvalScore.source_id).where(OnlineEvalScore.source == "test_case",
                                                                          OnlineEvalScore.run_id == run_id)))
        left = MAX_CASES - len(done)
        todo = [c for c in cases if f"{run_id}:{c.get('id')}" not in done][:max(0, left)]
        if not todo:
            return False
        from app.evaluation.metrics import case_input, case_output, source_index
        sources = source_index(ctx or {})
        items = [{"id": f"case-{c.get('id')}", "source_id": f"{run_id}:{c.get('id')}",
                  "input": case_input(story, answers or [], c, sources), "output": case_output(c)} for c in todo]
        _background(_judge, project, "test_case", run_id, items)
        return True
    except Exception as e:  # noqa: BLE001
        log.warning("Online test case sampling failed: %s", e)
        return False


def sample_bug(project: str, run_id: str, defect_id: str, evidence: dict, report: dict) -> bool:
    """Called when failure sorting drafts a bug report."""
    try:
        if not _pick(project, f"bug_report:{run_id}"):
            return False
        with session_scope() as s:
            if s.scalar(select(OnlineEvalScore.id).where(OnlineEvalScore.source == "bug_report",
                                                         OnlineEvalScore.source_id == defect_id).limit(1)):
                return False
        steps = "\n".join(f"{i}. {x}" for i, x in enumerate(report.get("steps_to_reproduce") or [], 1))
        text = (f"{report.get('title', '')}\nSteps:\n{steps}\nExpected: {report.get('expected')}\nActual: {report.get('actual')}"
                f"\nEvidence: {', '.join(map(str, report.get('evidence') or []))}")
        failure = f"Failed test {evidence.get('test', '')}: {str(evidence.get('error', ''))[:600]}"
        _background(_judge, project, "bug_report", run_id, [{"id": f"bug-{defect_id}", "source_id": defect_id,
                                                              "input": failure, "output": text}])
        return True
    except Exception as e:  # noqa: BLE001
        log.warning("Online bug report sampling failed: %s", e)
        return False


# ------------------------------------------------------------------------------------------ summary
def deepeval_summary(project: str, days: int) -> dict:
    from app.evaluation.metrics import thresholds
    from app.evaluation.offline import baseline

    since = utcnow() - timedelta(days=days)
    thr = thresholds()
    with session_scope() as s:
        rows = list(s.scalars(select(OnlineEvalScore).where(OnlineEvalScore.project == project,
                                                            OnlineEvalScore.created_at >= since)
                              .order_by(OnlineEvalScore.created_at.asc()).limit(20000)))
        s.expunge_all()
    base = baseline()
    metrics = []
    for source, names in SOURCES.items():
        for name in names:
            mine = [r for r in rows if r.source == source and r.metric == name]
            scored = [r for r in mine if r.status == "scored" and r.score is not None]
            daily: dict[str, list[float]] = {}
            for r in scored:
                daily.setdefault(r.created_at.date().isoformat(), []).append(r.score)
            avg = round(sum(r.score for r in scored) / len(scored), 3) if scored else None
            metrics.append({"source": source, "metric": name, "threshold": thr.get(name), "samples": len(mine),
                            "scored": len(scored), "errors": sum(r.status == "error" for r in mine),
                            "skipped": sum(r.status == "skipped" for r in mine), "average": avg,
                            "pass_rate": round(sum(bool(r.passed) for r in scored) / len(scored), 3) if scored else None,
                            "offline": base.get(name),
                            "daily": [{"day": d, "average": round(sum(v) / len(v), 3), "count": len(v)} for d, v in sorted(daily.items())]})
    failing = sorted((r for r in rows if r.status == "scored" and r.passed is False), key=lambda r: r.score or 0)[:12]
    return {"sampling": sampling(project), "metrics": metrics,
            "lowest": [{"source": r.source, "source_id": r.source_id, "run_id": r.run_id, "metric": r.metric,
                        "score": r.score, "threshold": r.threshold, "reason": r.reason, "ts": r.created_at.isoformat()}
                       for r in failing]}


def summary(project: str, days: int) -> dict:
    since = utcnow() - timedelta(days=days)
    with session_scope() as s:
        ask = list(s.execute(select(AskEvaluation.outcome, AskEvaluation.degraded, AskEvaluation.helpful, func.count())
                             .where(AskEvaluation.project == project, AskEvaluation.created_at >= since)
                             .group_by(AskEvaluation.outcome, AskEvaluation.degraded, AskEvaluation.helpful)))
        runs = list(s.execute(select(WorkflowRun.workflow, WorkflowRun.status, func.count())
                              .where(WorkflowRun.project == project, WorkflowRun.started_at >= since)
                              .group_by(WorkflowRun.workflow, WorkflowRun.status).order_by(WorkflowRun.workflow, WorkflowRun.status)))
        feedback = dict(s.execute(select(Feedback.decision, func.count())
                                  .join(WorkflowRun, Feedback.run_id == WorkflowRun.id)
                                  .where(WorkflowRun.project == project, Feedback.ts >= since, Feedback.target_type == "test_case")
                                  .group_by(Feedback.decision)).all())
        judge_state = case((
            (AskEvaluation.judge_status == "pending") & (AskEvaluation.created_at < utcnow() - timedelta(minutes=30)),
            "interrupted",
        ), else_=AskEvaluation.judge_status)
        judged = list(s.execute(select(judge_state, func.count(), func.avg(AskEvaluation.relevancy))
                                .where(AskEvaluation.project == project, AskEvaluation.created_at >= since).group_by(judge_state)))
    return {"days": days, "ask": {
        "total": sum(n for _, _, _, n in ask),
        "cited": sum(n for outcome, _, _, n in ask if outcome == "cited"),
        "without_citations": sum(n for outcome, _, _, n in ask if outcome == "without_citations"),
        "blocked": sum(n for outcome, _, _, n in ask if outcome == "blocked"),
        "errors": sum(n for outcome, _, _, n in ask if outcome == "error"),
        "degraded": sum(n for _, degraded, _, n in ask if degraded),
        "helpful": sum(n for _, _, vote, n in ask if vote is True),
        "unhelpful": sum(n for _, _, vote, n in ask if vote is False),
    }, "workflows": [{"workflow": workflow, "status": status, "count": count} for workflow, status, count in runs],
        "test_case_feedback": {decision: feedback.get(decision, 0) for decision in ("approved", "edited", "rejected")},
        "judge": {"counts": {state: count for state, count, _ in judged},
                  "average_relevancy": next((average for state, _, average in judged if state == "scored"), None)},
        "deepeval": deepeval_summary(project, days)}
