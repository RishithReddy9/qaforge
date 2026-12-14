"""The six detailed reports: what they count, who may see them, and that each exports as HTML and PDF."""
from __future__ import annotations

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from app.db.base import utcnow
from app.db.models import (Approval, Assumption, AuditEvent, Defect, EvalResult, Failure, GuardrailEvent, LLMCall, Requirement,
                           TestCase, TestRun, Workspace, WorkspaceMember, WorkflowRun)
from app.db.session import session_scope
from app.main import app
from app.reporting import detail
from app.testing import library
from app.workspaces import service as workspaces
from tests.test_auth import _client_for, no_mfa, on, setup_admin  # noqa: F401  (`on` switches sign-in on)
from tests.support.workspaces import MAPPING, make_workspace  # noqa: E402

WS = "DETX"
METRIC = "zz.report_metric"


def _wipe():
    with session_scope() as s:
        for model in (TestCase, Requirement, Assumption, Failure, Defect, TestRun, WorkflowRun):
            s.execute(delete(model).where(model.project == WS))
        s.execute(delete(Approval).where(Approval.run_id.like("run_det%")))
        s.execute(delete(EvalResult).where(EvalResult.metric == METRIC))
        s.execute(delete(LLMCall).where(LLMCall.agent == "report_probe"))
        s.execute(delete(GuardrailEvent).where(GuardrailEvent.run_id == "run_det_events"))
        s.execute(delete(Workspace).where(Workspace.key != "PAY"))      # PAY is the configured workspace every test shares
        s.execute(delete(WorkspaceMember))


@pytest.fixture(autouse=True)
def clean():
    _wipe()
    yield
    _wipe()


def table(report: dict, title_start: str) -> list[list]:
    return next(s for s in report["sections"] if s["title"].startswith(title_start))["rows"]


def stat(report: dict, label: str):
    return next(x for x in report["stats"] if x["label"] == label)["value"]


def test_traceability_follows_each_criterion_to_its_result():
    with session_scope() as s:
        r = Requirement(project=WS, external_id="DETX-1", title="Refunds", acceptance_criteria=[{"id": "AC-1", "text": "can refund"}, {"id": "AC-2", "text": "limit"}])
        s.add(r)
        s.flush()
        c = TestCase(project=WS, requirement_id=r.id, case_key="TC-1", external_id="C501", title="Refund works", covers=["AC-1"], status="published")
        s.add(c)
        s.flush()
        cid = c.id
        s.add(WorkflowRun(id="run_det_story", workflow="story_to_tests", project=WS, subject="DETX-1", result={"summary": {"question_stats": {
            "raised": 10, "asked": 3, "from_context": 4, "from_decisions": 1, "from_knowledge_base": 1, "demoted": 1}}}))
        s.add(Assumption(project=WS, story_key="DETX-1", key="A-1", statement="Max 3", status="corrected"))
        s.add(Assumption(project=WS, story_key="DETX-1", key="A-2", statement="Half up", status="open"))
    library.record(WS, [cid], "passed", "", "tess")
    d = detail.build("traceability", project=WS)
    chain = table(d, "Story")
    assert ["DETX-1", "AC-1", "C501", "Refund works", "manual"] == chain[0][:5] and chain[0][5].startswith("passed (tess")
    assert chain[1][:3] == ["DETX-1", "AC-2", "NO TEST CASE"]
    assert table(d, "Acceptance criteria with no")[0][:2] == ["DETX-1", "AC-2"]
    assert table(d, "Questions")[0] == ["DETX-1", 10, 3, 4, 1, 1, 1, "60%"]
    assert stat(d, "Open assumptions") == 1 and stat(d, "Acceptance criteria covered") == "50%"


def test_triage_counts_per_ci_run():
    with session_scope() as s:
        s.add(TestRun(project=WS, external_id="det-ci#1", pipeline="ui", status="failed"))
        rows = [("t_bug", "product_bug", 0.92, "run_det_1", "Filed DETX-9"), ("t_loc", "script_locator", 0.55, "run_det_2", "Fix proposed on branch x"),
                ("t_flaky", "flaky", 0.9, "run_det_3", "Quarantined (flakiness 0.5)")]
        ids = {}
        for test, category, confidence, flow, action in rows:
            f = Failure(project=WS, ci_run_id="det-ci#1", test_name=test, category=category, confidence=confidence, workflow_run_id=flow, action=action, status="actioned")
            s.add(f)
            s.flush()
            ids[test] = f.id
        s.add(Defect(project=WS, external_id="DETX-9", title="Rounding", status="filed", failure_id=ids["t_bug"], body={"duplicate_reason": "REGRESSION of BUG-305"}))
        s.add(Approval(id="apr_det_low", run_id="run_det_2", gate="low_confidence", title="t", status="approved", payload={}))
        s.add(Approval(id="apr_det_heal", run_id="run_det_2", gate="heal", title="t", status="rejected", payload={}))
    d = detail.build("triage", project=WS)
    assert (stat(d, "Failures"), stat(d, "Needed a person to decide"), stat(d, "Bugs filed"), stat(d, "Heals approved"), stat(d, "Tests quarantined")) == (3, 1, 1, "0/1", 1)
    assert table(d, "By CI run")[0][2:] == [3, 1, 1, 1, 0, 0, 1, 1, 1, "0/1", 1]
    assert detail.build("triage", project=WS, ci_run="no-such-run")["stats"][0]["value"] == 0


def test_eval_trend_flags_a_metric_getting_worse_and_says_which_models():
    now = utcnow()
    with session_scope() as s:
        s.add(EvalResult(suite="zz", metric=METRIC, value=0.9, threshold=0.8, passed=True, ts=now - timedelta(days=2),
                         details={"_meta": {"models": "live", "golden_version": "aaa"}}))
        s.add(EvalResult(suite="zz", metric=METRIC, value=0.7, threshold=0.8, passed=False, ts=now,
                         details={"_meta": {"models": "fake", "golden_version": "bbb"}}))
    d = detail.build("evals")
    row = next(r for r in table(d, "Each metric") if r[0] == METRIC)
    assert row[1:5] == [0.7, "at least 0.8", "FAIL", "WORSE"]
    assert ["fake", "bbb"] in [r[1:3] for r in table(d, "Eval runs")]
    assert next(t for t in d["trends"] if t["label"] == METRIC)["values"] == [0.9, 0.7]


def test_safety_report_groups_guardrail_events():
    with session_scope() as s:
        for rule, outcome in [("prompt_injection", "flagged"), ("pii_redaction", "redacted"), ("agent_budget", "blocked"), ("content_safety", "blocked")]:
            s.add(GuardrailEvent(run_id="run_det_events", layer="input", rule=rule, outcome=outcome, details={}))
    before = stat(detail.build("safety"), "Budget breaches")
    with session_scope() as s:
        s.add(GuardrailEvent(run_id="run_det_events", layer="action", rule="agent_budget", outcome="blocked", details={"agent": "redteam_probe"}))
    d = detail.build("safety")
    assert stat(d, "Budget breaches") == before                      # a red-team drill is not an incident
    kinds = {(r[0], r[1]) for r in table(d, "Guardrail events")}
    assert {("Prompt injection", "prompt_injection"), ("Personal data (PII)", "pii_redaction"), ("Budget limits", "agent_budget"), ("Content safety", "content_safety")} <= kinds
    assert stat(d, "Budget breaches") >= 1 and any(r[0] == "content_safety" for r in table(d, "Content-safety hits"))


def test_cost_report_shows_fallbacks_and_what_left_for_external_providers():
    with session_scope() as s:
        s.add(LLMCall(agent="report_probe", tier="fast", provider="groq", model="groq/x", external=True, fallback_used=True,
                      fallback_reason="genailab: timeout (probe)", tokens_in=1000, tokens_out=50, cost_usd=0.5))
        s.add(LLMCall(agent="report_probe", tier="fast", provider="groq", model="groq/x", external=True, cache_hit=True, tokens_in=777))
    d = detail.build("cost")
    agent = next(r for r in table(d, "By agent") if r[0] == "report_probe")
    assert agent[1:4] == [2, 1777, 50]
    assert any(r[0] == "genailab: timeout (probe)" for r in table(d, "Why a fallback"))
    groq = next(r for r in table(d, "Data sent to external") if r[1] == "groq/x")
    assert groq[2:] == [1, 1000, 50]                          # the cached answer sent nothing


def test_security_report_lists_role_violations():
    with session_scope() as s:
        s.add(AuditEvent(actor="report_probe_user", action="authorization_would_deny", target="admin_actions", details={"role": "tester"}))
    d = detail.build("security")
    assert any(r[1] == "report_probe_user" and "would be refused" in r[2] for r in table(d, "Role violations"))
    assert not [x for x in d["sections"] if "scan" in x["title"].lower()]          # code scanning was removed on purpose


@pytest.mark.parametrize("name", list(detail.CATALOGUE))
def test_every_detailed_report_opens_and_exports(monkeypatch, name):
    monkeypatch.setattr("app.core.config.settings.auth_enabled", False)
    c = TestClient(app)
    body = c.get(f"/api/reports/detail/{name}")
    assert body.status_code == 200 and body.json()["sections"], body.text[:300]
    page = c.get(f"/api/reports/detail/{name}.html")
    assert page.status_code == 200 and "text/html" in page.headers["content-type"]
    file = c.get(f"/api/reports/detail/{name}.pdf")
    assert file.status_code == 200 and file.content.startswith(b"%PDF"), file.text[:300]


def test_who_may_see_which_report(monkeypatch):
    no_mfa(monkeypatch)
    admin = TestClient(app)
    setup_admin(admin)
    make_workspace("PAY", members=("ada",))          # an admin configured PAY in Setup
    tester = _client_for("tess", "tester", monkeypatch)
    workspaces.create(WS, "Detail", MAPPING, "ada")
    for name in ("security", "cost"):
        for suffix in ("", ".pdf", ".html"):
            assert tester.get(f"/api/reports/detail/{name}{suffix}").status_code == 403, name + suffix
        assert admin.get(f"/api/reports/detail/{name}").status_code == 200
    for name in ("traceability", "triage"):
        assert tester.get(f"/api/reports/detail/{name}").status_code == 200              # their own workspace
        assert tester.get(f"/api/reports/detail/{name}.pdf?ws={WS}").status_code == 404  # not a member of this one
    assert tester.get("/api/reports/detail/nope").status_code == 404
