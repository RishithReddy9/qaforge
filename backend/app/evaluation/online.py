"""Aggregate observed behavior and human ratings from real workspace traffic."""
from __future__ import annotations

from datetime import timedelta
from secrets import randbelow

from sqlalchemy import case, func, select

from app.core.observability import RunContext, guardrail_event, run_context, span
from app.db.base import utcnow
from app.db.models import AskEvaluation, Feedback, WorkflowRun
from app.db.session import session_scope


def record_ask(run_id: str, project: str, owner: str, outcome: str, degraded: bool = False) -> bool:
    from app.safety.nemo import required
    from app.work import settings

    sampled = outcome == "cited" and required() and randbelow(100) < settings.get(project)["online_eval_percent"]
    with session_scope() as s:
        s.add(AskEvaluation(id=run_id, project=project, owner=owner, outcome=outcome, degraded=degraded,
                            judge_status="pending" if sampled else "unsampled"))
    return sampled


def judge_ask(run_id: str, project: str, question: str, answer: str) -> None:
    from app.evaluation.metrics import EvalCase, evaluate
    from app.guardrails.input_guards import redactor
    from app.work import settings

    score = None
    state = "cancelled"
    if settings.get(project)["online_eval_percent"]:
        state = "error"
        with run_context(RunContext(run_id=run_id, project=project, workflow="online_eval", token_budget=8000)):
            try:
                from app.evaluation.judge import QAForgeJudge

                evaluation = EvalCase(id=run_id, input=redactor.redact(question).text,
                                      actual_output=redactor.redact(answer).text, metrics=("answer_relevancy",))
                with span("online_eval", "evaluation"):
                    result = evaluate([evaluation], QAForgeJudge(sensitive=True))
                    score = result["scores"].get("answer_relevancy")
                    if score is None:
                        raise RuntimeError("No answer relevancy score returned")
                state = "scored"
            except Exception as error:
                guardrail_event("evaluation", "online_judge", "error", {"error_type": type(error).__name__})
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
                  "average_relevancy": next((average for state, _, average in judged if state == "scored"), None)}}
