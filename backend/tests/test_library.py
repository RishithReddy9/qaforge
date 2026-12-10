"""The test case library: publishing after approval, recording results, CI results, readiness and the release gate."""
from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app.core.config import settings
from app.db.base import utcnow
from app.db.models import (Approval, AuditEvent, CaseAutomation, TestCase, TestExecution, TestResult, TestRun, Workspace,
                           WorkspaceMember)
from app.db.session import session_scope
from app.gate import analyzer
from app.main import app
from app.services import ops
from app.testing import library
from app.workspaces import service as workspaces
from tests.test_auth import H, _client_for, no_mfa, on, setup_admin  # noqa: F401  (`on` switches sign-in on)

WS = "LIBX"
FACTS = {"files": [], "head_sha": "abc1234", "totals": {}, "graph": {}}


@pytest.fixture(autouse=True)
def clean():
    def wipe():
        with session_scope() as s:
            ids = list(s.scalars(select(TestRun.id).where(TestRun.project == WS)))
            s.execute(delete(TestResult).where(TestResult.test_run_id.in_(ids)))
            for model in (TestRun, TestCase, TestExecution, CaseAutomation):
                s.execute(delete(model).where(model.project == WS))
            s.execute(delete(Approval).where(Approval.run_id == "run_lib"))
            s.execute(delete(Workspace))
            s.execute(delete(WorkspaceMember))
    wipe()
    yield
    wipe()


def add_case(ref: str, priority: str = "P1", status: str = "published", run_id: str = "") -> str:
    with session_scope() as s:
        c = TestCase(project=WS, case_key=ref, external_id=ref if status == "published" else None, title=f"Case {ref}",
                     priority=priority, status=status, run_id=run_id or None)
        s.add(c)
        s.flush()
        return c.id


def add_ci(test: str, status: str, days_ago: int = 0) -> None:
    with session_scope() as s:
        run = TestRun(project=WS, external_id="lib-" + uuid.uuid4().hex[:8], pipeline="ui", status=status,
                      started_at=utcnow() - timedelta(days=days_ago))
        s.add(run)
        s.flush()
        s.add(TestResult(test_run_id=run.id, test_name=test, status=status, error="boom" if status == "failed" else ""))


def one(ref: str) -> dict:
    return next(c for c in library.cases(WS) if c["id"] == ref)


# ------------------------------------------------------------------------------------------------ publishing
def test_cases_enter_the_library_only_with_that_runs_approved_review():
    add_case("TC-1", status="approved", run_id="run_lib")
    with session_scope() as s:
        s.add(Approval(id="apr_lib", run_id="run_lib", gate="review", title="t", status="pending", payload={}))
    for approval in ("apr_lib", "apr_made_up"):
        with pytest.raises(library.LibraryError):
            library.publish(WS, "run_lib", ["TC-1"], approval)
    assert library.cases(WS) == []
    with session_scope() as s:
        s.get(Approval, "apr_lib").status = "approved"
    created = library.publish(WS, "run_lib", ["TC-1"], "apr_lib")
    assert created[0]["id"].startswith("C") and one(created[0]["id"])["result"] == "not_run"


# ------------------------------------------------------------------------------------------------ results
def test_a_person_records_results_and_history_is_kept():
    cid = add_case("C1")
    library.record(WS, [cid], "failed", "Button did nothing", "tess")
    assert one("C1")["result"] == "failed"
    library.record(WS, [cid], "passed", "", "tess")
    assert one("C1")["result"] == "passed"
    assert [h["status"] for h in library.history(WS, cid)] == ["passed", "failed"]
    with session_scope() as s:
        assert s.scalar(select(AuditEvent).where(AuditEvent.action == "test_result_recorded", AuditEvent.actor == "tess"))


def test_a_failure_needs_a_note_and_other_workspaces_cases_cannot_be_marked():
    cid = add_case("C1")
    for status, notes in (("failed", ""), ("blocked", "  "), ("skipped", "x")):
        with pytest.raises(library.LibraryError):
            library.record(WS, [cid], status, notes, "tess")
    with pytest.raises(library.LibraryError):
        library.record("PAY", [cid], "passed", "", "tess")
    assert one("C1")["result"] == "not_run"


def test_automated_tests_are_found_from_the_marker_and_ci_fills_in_the_result():
    add_case("C1")
    source = ('import pytest\n\n@pytest.mark.case("C1")\n@pytest.mark.slow\ndef test_refund_once(page):\n    pass\n\n'
              '@pytest.mark.case("C999")\ndef test_unknown_case():\n    pass\n')
    assert library.link_automation(WS, {"tests/test_x.py": source}) == 1
    assert one("C1")["automated_tests"] == ["test_refund_once"] and one("C1")["result"] == "not_run"
    add_ci("test_refund_once", "failed")
    assert one("C1")["result"] == "failed" and one("C1")["last"]["source"] == "ci"
    add_ci("test_refund_once", "passed")
    assert one("C1")["result"] == "passed"


def test_the_newest_result_wins_and_an_old_one_counts_as_not_run(monkeypatch):
    cid = add_case("C1")
    library.link_automation(WS, {"tests/test_x.py": '@pytest.mark.case("C1")\ndef test_a():\n    pass\n'})
    add_ci("test_a", "failed", days_ago=2)
    library.record(WS, [cid], "passed", "checked by hand after the fix", "tess")
    assert one("C1")["result"] == "passed"
    with session_scope() as s:
        for e in s.scalars(select(TestExecution).where(TestExecution.case_id == cid)):
            e.executed_at = utcnow() - timedelta(days=90)
    monkeypatch.setenv("RESULT_MAX_AGE_DAYS", "1")
    assert one("C1")["result"] == "not_run" and one("C1")["stale"] is True


# ------------------------------------------------------------------------------------------------ readiness and gate
def blockers() -> set[str]:
    return {b["id"] for b in analyzer.assess(FACTS, {}, {"tests": library.summary(WS)})["blockers"]}


def test_an_unrun_or_failed_p1_blocks_the_release_but_lower_priorities_only_cost_points():
    p1, p2 = add_case("C1", "P1"), add_case("C2", "P2")
    assert "p1_not_run" in blockers()
    library.record(WS, [p1], "failed", "wrong amount refunded", "tess")
    assert "p1_failed" in blockers()
    library.record(WS, [p1], "passed", "", "tess")
    assert not blockers() & {"p1_not_run", "p1_failed"}                        # C2 is still not run
    factor = next(f for f in analyzer.assess(FACTS, {}, {"tests": library.summary(WS)})["factors"] if f["id"] == "cases")
    assert factor["penalty"] > 0 and "1 not run" in factor["detail"]
    library.record(WS, [p2], "passed", "", "tess")
    assert next(f for f in analyzer.assess(FACTS, {}, {"tests": library.summary(WS)})["factors"] if f["id"] == "cases")["penalty"] == 0


def test_readiness_drops_while_tests_are_pending():
    a, b = add_case("C1"), add_case("C2", "P2")
    before = ops.compute_metrics(WS)["readiness"]
    library.record(WS, [a, b], "passed", "", "tess")
    after = ops.compute_metrics(WS)
    assert after["readiness"] > before and after["tests"]["passed"] == 2


# ------------------------------------------------------------------------------------------------ API
def test_members_record_results_under_their_own_name_and_machines_cannot(monkeypatch):
    no_mfa(monkeypatch)
    setup_admin(TestClient(app))
    tester = _client_for("tess", "tester", monkeypatch)
    workspaces.create(WS, "Library", {}, "ada")
    cid = add_case("C1")
    head = {**H, "X-QAForge-Workspace": WS}
    body = {"case_ids": [cid], "status": "passed", "user": "ada"}

    assert tester.post("/api/tests/results", json=body, headers=head).status_code == 403      # not a member yet
    with session_scope() as s:
        s.add(WorkspaceMember(workspace_key=WS, username="tess"))
    assert tester.post("/api/tests/results", json=body, headers=head).status_code == 200
    listed = tester.get("/api/tests", headers=head).json()
    assert listed["cases"][0]["last"]["by"] == "tess" and listed["summary"]["passed"] == 1     # not the name in the body

    monkeypatch.setattr(settings, "api_token", "svc-secret")
    r = TestClient(app).post("/api/tests/results", json=body, headers={"Authorization": "Bearer svc-secret"})
    assert r.status_code == 403 and r.json()["code"] == "person_required"
