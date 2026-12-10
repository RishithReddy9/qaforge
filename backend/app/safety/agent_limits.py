"""Per-agent controls an admin sets on the Safety page: the kill switch and a rolling 24-hour token budget.

Both are stored in agent_settings (enabled, max_tokens) and checked at the LLM gateway, which every model call goes through,
so an agent cannot get around them by calling the model outside its usual run wrapper. No budget set means no limit."""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import func, select

from app.core.observability import audit, guardrail_event
from app.db.base import utcnow
from app.db.models import AgentSetting, LLMCall
from app.db.session import session_scope

WINDOW_HOURS = 24


class AgentDisabled(Exception):
    pass


def tokens_used(agent: str) -> int:
    """Tokens this agent used in the last 24 hours."""
    since = utcnow() - timedelta(hours=WINDOW_HOURS)
    with session_scope() as s:
        return int(s.scalar(select(func.coalesce(func.sum(LLMCall.tokens_in + LLMCall.tokens_out), 0))
                            .where(LLMCall.agent == agent, LLMCall.created_at >= since)) or 0)


def usage_by_agent() -> dict[str, int]:
    since = utcnow() - timedelta(hours=WINDOW_HOURS)
    with session_scope() as s:
        rows = s.execute(select(LLMCall.agent, func.sum(LLMCall.tokens_in + LLMCall.tokens_out))
                         .where(LLMCall.created_at >= since).group_by(LLMCall.agent)).all()
    return {a: int(t or 0) for a, t in rows}


def settings_for(agent: str) -> tuple[bool, int | None]:
    """(enabled, daily token budget or None)."""
    with session_scope() as s:
        st = s.get(AgentSetting, agent)
        return (True, None) if st is None else (bool(st.enabled), st.max_tokens or None)


def check(agent: str) -> None:
    """Raise AgentDisabled (kill switch) or AgentBudgetExceeded before a model call."""
    enabled, budget = settings_for(agent)
    if not enabled:
        guardrail_event("action", "kill_switch", "blocked", {"agent": agent})
        raise AgentDisabled(f"Agent '{agent}' is disabled by an admin (kill switch)")
    if budget:
        used = tokens_used(agent)
        if used >= budget:
            from app.llm.gateway import AgentBudgetExceeded
            guardrail_event("action", "agent_budget", "blocked", {"agent": agent, "used": used, "budget": budget})
            audit(agent, "agent_budget_exceeded", agent, {"used": used, "budget": budget})
            raise AgentBudgetExceeded(f"Agent '{agent}' used its daily token budget ({used}/{budget}). An admin can raise it on the Safety page.")
