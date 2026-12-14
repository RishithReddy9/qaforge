"""Cost is calculated from real prices, and the Metrics page counts what was recorded."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app.core import observability
from app.db.models import GuardrailEvent, LLMCall, WorkflowRun, Workspace, WorkspaceMember
from app.db.session import session_scope
from app.llm import pricing
from app.llm.gateway import gateway, load_config, tier_chain
from app.main import app
from app.reporting import metrics
from tests.test_auth import _client_for, no_mfa, on, setup_admin  # noqa: F401  (`on` switches sign-in on)

AGENT = "metrics_probe"
MINI = "genailab/genailab-maas-gpt-5.4-mini"


def _wipe():
    with session_scope() as s:
        s.execute(delete(LLMCall).where(LLMCall.agent == AGENT))
        s.execute(delete(WorkflowRun).where(WorkflowRun.id == "run_metrics"))
        s.execute(delete(Workspace).where(Workspace.key != "PAY"))      # PAY is the configured workspace every test shares
        s.execute(delete(WorkspaceMember))


@pytest.fixture(autouse=True)
def clean():
    _wipe()
    yield
    _wipe()


def _call(**kw):
    values = {"agent": AGENT, "tier": "fast", "provider": "genailab", "model": MINI, "tokens_in": 1_000_000, "tokens_out": 100_000,
              "latency_ms": 900, "cost_usd": 0.0, "cache_hit": False, "status": "ok", **kw}
    with session_scope() as s:
        row = LLMCall(**values)
        s.add(row)
        s.flush()
        return row.id


def _cost(call_id: str) -> float:
    with session_scope() as s:
        return s.get(LLMCall, call_id).cost_usd


def test_every_model_a_tier_can_use_has_a_price():
    refs = {r for t in load_config()["tiers"].values() for r in [t["primary"], *t.get("fallbacks", [])] if not r.startswith("azure/")}
    assert not [r for r in refs if not all(pricing.price_of(r))]


def test_cost_is_tokens_times_price():
    assert pricing.cost_of(MINI, 1_000_000, 100_000) == pytest.approx(0.75 + 0.45)
    assert pricing.cost_of("genailab/something-nobody-priced", 1000, 1000) == 0


def test_an_azure_deployment_takes_the_price_of_the_model_it_is_named_after(monkeypatch):
    monkeypatch.delenv("AZURE_PRICE_IN_PER_M", raising=False)
    monkeypatch.delenv("AZURE_PRICE_OUT_PER_M", raising=False)
    assert pricing.price_of("azure/gpt-5.4-mini") == (0.75, 4.5)
    assert pricing.price_of("azure/team-gpt-5.4-prod") == (2.5, 15.0)
    assert pricing.price_of("azure/gpt-5.4-pro") == (0, 0)               # a different model: not guessed
    assert pricing.price_of("azure/my-deployment") == (0, 0)
    monkeypatch.setenv("AZURE_PRICE_IN_PER_M", "1.1")
    monkeypatch.setenv("AZURE_PRICE_OUT_PER_M", "4.4")
    assert pricing.price_of("azure/my-deployment") == (1.1, 4.4)


def test_a_model_call_is_recorded_with_its_cost():
    gateway.complete(tier="fast", messages=[{"role": "user", "content": "say something about refunds, uniquely for the cost test"}], agent=AGENT)
    with session_scope() as s:
        call = s.scalar(select(LLMCall).where(LLMCall.agent == AGENT))
        assert call.model == tier_chain("fast")[0] and call.cost_usd > 0
        assert call.cost_usd == pytest.approx(pricing.cost_of(call.model, call.tokens_in, call.tokens_out))


def test_old_calls_recorded_as_free_are_priced_once():
    with session_scope() as s:
        s.add(WorkflowRun(id="run_metrics", workflow="story_to_tests", project="PAY", subject="PAY-1", cost_usd=0))
    old = _call(run_id="run_metrics")
    cached = _call(cache_hit=True)
    already = _call(cost_usd=0.5)
    failed = _call(status="error")
    pricing.backfill()
    assert _cost(old) == pytest.approx(1.2) and _cost(cached) == 0 and _cost(already) == 0.5 and _cost(failed) == 0
    with session_scope() as s:
        assert s.get(WorkflowRun, "run_metrics").cost_usd == pytest.approx(1.2)
    assert pricing.backfill()["calls"] == 0


def area(page: dict, id_: str) -> dict:
    return next(a for a in page["areas"] if a["id"] == id_)


def stat(a: dict, label: str):
    return next(s for s in a["stats"] if s["label"] == label)["value"]


def test_the_page_shows_every_area_with_real_numbers():
    calls_before = stat(metrics.observe(7, "PAY"), "Model calls")
    with session_scope() as s:                    # a workspace's numbers only count calls made in its runs
        s.merge(WorkflowRun(id="run_metrics", workflow="story_to_tests", project="PAY", subject="PAY-1", cost_usd=0))
    _call(cost_usd=1.25, run_id="run_metrics")
    page = metrics.build("PAY", 7, True)
    assert [a["id"] for a in page["areas"]] == ["cost", "guardrails", "evaluation"]
    assert stat(metrics.observe(7, "PAY"), "Model calls") == calls_before + 1
    spend = next(c for c in area(page, "cost")["charts"] if c["title"] == "Spend by agent")
    assert {"label": AGENT, "value": 1.25} in spend["data"] or any(d["label"] == "Everything else" for d in spend["data"])
    assert len(area(page, "cost")["charts"][0]["data"]) == 7        # one point per day, quiet days included


def test_a_small_amount_never_reads_as_zero():
    assert metrics.money(0.0004) == "$0.0004" and metrics.money(0) == "$0.00" and metrics.money(12.5) == "$12.50"


def test_azure_services_name_their_settings_but_never_show_a_value(monkeypatch):
    monkeypatch.setenv("APPLICATIONINSIGHTS_CONNECTION_STRING", "InstrumentationKey=do-not-show-me")
    monkeypatch.setattr(observability, "export_state", {"appinsights": "exporting"})
    services = metrics.azure(7)
    assert "do-not-show-me" not in str(services)
    insights = next(x for x in services if x["name"] == "Application Insights")
    assert insights["state"] == "on" and insights["settings"] == [{"key": "APPLICATIONINSIGHTS_CONNECTION_STRING", "set": True}]


def test_guardrail_drills_are_not_counted_as_incidents():
    before = stat(metrics.guardrails(7), "Blocked")
    with session_scope() as s:
        s.add(GuardrailEvent(run_id="redteam_metrics", layer="action", rule="kill_switch", outcome="blocked", details={}))
    try:
        assert stat(metrics.guardrails(7), "Blocked") == before
    finally:
        with session_scope() as s:
            s.execute(delete(GuardrailEvent).where(GuardrailEvent.run_id == "redteam_metrics"))


def test_cost_security_and_azure_setup_are_for_admins_only(on, monkeypatch):  # noqa: F811
    no_mfa(monkeypatch)
    admin = TestClient(app)
    setup_admin(admin)
    tester = _client_for("tess", "tester", monkeypatch)
    page = tester.get("/api/reports/metrics").json()
    assert [a["id"] for a in page["areas"]] == ["guardrails", "evaluation"]
    assert page["azure"] is None
    full = admin.get("/api/reports/metrics").json()
    assert "cost" in {a["id"] for a in full["areas"]} and full["azure"]
    assert tester.post("/api/admin/observability/test", json={}, headers={"X-QAForge-CSRF": "1"}).status_code == 403
    assert TestClient(app).get("/api/reports/metrics").status_code == 401
