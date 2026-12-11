"""S4, S8, S9."""
import re
from pathlib import Path

import pytest
from sqlalchemy import select

from app.agents.registry import get_spec, list_specs
from app.db.models import AgentSetting, LLMCall
from app.db.session import session_scope
from app.llm import gateway as gw
from app.memory.service import learn_from_feedback
from app.workspaces import service as workspaces

ROOT = Path(__file__).resolve().parents[2]


def set_internal(value: bool) -> None:
    with session_scope() as s:
        workspaces._save_settings(s, "PAY", {"internal_only": value})


@pytest.fixture
def internal_only():
    set_internal(True)
    yield
    set_internal(False)


def test_an_internal_only_workspace_never_uses_an_external_provider(internal_only, monkeypatch):
    monkeypatch.setattr(gw, "tier_chain", lambda tier: ["groq/some-model", "gemini/some-model"])
    with pytest.raises(gw.LLMError, match="sensitive data never leaves"):
        gw.gateway.complete(tier="fast", agent="reranker", messages=[{"role": "user", "content": "hello"}])
    assert workspaces.get("PAY")["internal_only"] is True


def test_its_calls_are_recorded_as_sensitive(internal_only):
    gw.gateway.complete(tier="fast", agent="reranker", messages=[{"role": "user", "content": "hello internal"}])
    with session_scope() as s:
        assert s.scalar(select(LLMCall.sensitive).where(LLMCall.agent == "reranker").order_by(LLMCall.created_at.desc()).limit(1)) is True


def test_every_model_caller_has_a_spec_so_it_can_be_switched_off_and_budgeted():
    callers = set()
    for f in [*(ROOT / "backend" / "app").rglob("*.py"), *(ROOT / "evals").glob("*.py")]:
        callers |= set(re.findall(r'gateway\.complete\([^)]*?agent="([a-z_]+)"', f.read_text(encoding="utf-8"), re.S))
    assert {"reranker", "memory", "question_resolver", "context_drafter", "eval_judge"} <= callers
    assert sorted(c for c in callers if get_spec(c) is None) == []


def test_a_helper_that_is_switched_off_does_not_break_the_work_around_it():
    from app.db.models import Feedback
    with session_scope() as s:
        s.add(Feedback(run_id="run_helper_off", target_type="test_case", target_id="TC-1", decision="rejected", reason="too vague", user="t"))
        s.merge(AgentSetting(agent="memory", enabled=False))
    try:
        assert learn_from_feedback("PAY", "run_helper_off") == []
    finally:
        with session_scope() as s:
            s.delete(s.get(AgentSetting, "memory"))


def test_specs_declare_no_limit_that_nothing_enforces():
    assert not any(hasattr(sp, "limits") for sp in list_specs())
    for f in (ROOT / "backend" / "app" / "agents" / "specs").glob("*.yaml"):
        assert not re.search(r"(?m)^(limits|\s+(max_steps|timeout_s)):", f.read_text(encoding="utf-8")), f.name
