"""Memory (PDF 7.3).

* Working memory — the state of a run — lives in the LangGraph checkpointer (data/checkpoints.db).
* Episodic memory — summaries of past runs and outcomes (episodes table).
* Team memory — conventions and preferences learned from tester edits; visible and editable in Admin.
"""
from __future__ import annotations

from sqlalchemy import select

from app.agents.schemas import MemoryLessons
from app.core.observability import audit
from app.db.models import Episode, Feedback, TeamMemory
from app.db.session import session_scope
from app.llm.gateway import AgentBudgetExceeded, gateway
from app.safety.agent_limits import AgentDisabled


def team_memory(project: str, limit: int = 25) -> list[str]:
    with session_scope() as s:
        rows = s.scalars(select(TeamMemory).where(TeamMemory.project == project, TeamMemory.active.is_(True),
                                                  TeamMemory.kind != "decision")  # PO decisions feed the clarifier, not the style guide
                         .order_by(TeamMemory.weight.desc(), TeamMemory.created_at.desc()).limit(limit)).all()
        return [r.content for r in rows]


def add_episode(project: str, workflow: str, subject: str, summary: str, outcome: dict) -> None:
    with session_scope() as s:
        s.add(Episode(project=project, workflow=workflow, subject=subject, summary=summary, outcome=outcome))


def recent_episodes(project: str, workflow: str | None = None, limit: int = 5) -> list[dict]:
    with session_scope() as s:
        q = select(Episode).where(Episode.project == project)
        if workflow:
            q = q.where(Episode.workflow == workflow)
        return [{"subject": e.subject, "summary": e.summary, "outcome": e.outcome, "at": e.created_at.isoformat()}
                for e in s.scalars(q.order_by(Episode.created_at.desc()).limit(limit))]


def learn_from_feedback(project: str, run_id: str) -> list[str]:
    """Summarise tester edits / rejections of a run into reusable team conventions."""
    with session_scope() as s:
        fbs = [{"decision": f.decision, "reason": f.reason, "edit_diff": f.edit_diff}
               for f in s.scalars(select(Feedback).where(Feedback.run_id == run_id))]
    useful = [f for f in fbs if f["decision"] in ("edited", "rejected")]
    if not useful:
        return []
    try:
        res = gateway.complete(tier="fast", agent="memory", schema=MemoryLessons, inputs={"feedback": useful},
                               messages=[{"role": "system", "content":
                                          "You turn a tester's edits and rejections of AI-written test cases into short, "
                                          "reusable writing conventions for future test cases. Only generalisable lessons; "
                                          "max 5; one sentence each."},
                                         {"role": "user", "content": str(useful)[:8000]}])
    except (AgentDisabled, AgentBudgetExceeded):
        return []                          # switched off or out of budget: the tester's review still stands
    lessons = res.data.lessons if res.data else []  # type: ignore[union-attr]
    added = []
    with session_scope() as s:
        have = {m.content.lower() for m in s.scalars(select(TeamMemory).where(TeamMemory.project == project))}
        for l in lessons:
            if l.lower() not in have:
                s.add(TeamMemory(project=project, kind="preference", content=l, source=f"feedback:{run_id}", weight=1.5))
                added.append(l)
    if added:
        audit("memory", "memory_learned", run_id, {"lessons": added})
    return added
