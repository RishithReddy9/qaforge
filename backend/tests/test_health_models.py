"""System health must not call the AI model 'ok' just because keys are set: it looks at the last day's calls."""
from datetime import timedelta

from sqlalchemy import delete

from app.api import work_routes
from app.db.base import utcnow
from app.db.models import LLMCall
from app.db.session import session_scope
from app.workspaces import context as wsx


def _health(monkeypatch):
    import types
    from app.llm import providers
    monkeypatch.setattr(work_routes, "require_role", lambda request, perm: "admin")
    monkeypatch.setattr(providers, "get_provider", lambda name: types.SimpleNamespace(configured=name == "azure"))
    with wsx.use("PAY"):
        return work_routes.health_details(None)["connections"][0]


def _calls(n, fallback, reason="AuthenticationError: Error code: 401"):
    with session_scope() as s:
        s.execute(delete(LLMCall))
        for _ in range(n):
            s.add(LLMCall(agent="test", tier="fast", provider="azure", model="azure/x", fallback_used=fallback,
                          fallback_reason=reason if fallback else "", status="ok", created_at=utcnow() - timedelta(hours=1)))


def test_mostly_fallback_calls_are_reported_as_a_problem(monkeypatch):
    _calls(5, True)
    h = _health(monkeypatch)
    assert h["ok"] is False and "used a fallback model" in h["detail"] and "401" in h["detail"]


def test_healthy_calls_are_ok_and_no_calls_says_so(monkeypatch):
    _calls(5, False)
    assert _health(monkeypatch)["ok"] is True
    with session_scope() as s:
        s.execute(delete(LLMCall))
    assert "no model calls in the last 24 h" in _health(monkeypatch)["detail"]
