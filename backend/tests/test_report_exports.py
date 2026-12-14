"""The test coverage report (functional and non-functional) and PDF export of every report."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from app.db.models import Requirement, TestCase, TestExecution, Workspace, WorkspaceMember, WorkflowRun
from app.db.session import session_scope
from app.main import app
from app.reporting import coverage_report
from app.testing import library
from app.workspaces import service as workspaces
from tests.test_auth import _client_for, no_mfa, on, setup_admin  # noqa: F401  (`on` switches sign-in on)
from tests.support.workspaces import MAPPING, make_workspace  # noqa: E402

WS = "REPX"


@pytest.fixture(autouse=True)
def story_with_cases():
    def wipe():
        with session_scope() as s:
            for model in (TestCase, TestExecution, Requirement, WorkflowRun):
                s.execute(delete(model).where(model.project == WS))
            s.execute(delete(Workspace).where(Workspace.key != "PAY"))      # PAY is the configured workspace every test shares
            s.execute(delete(WorkspaceMember))
    wipe()
    with session_scope() as s:
        r = Requirement(project=WS, external_id="REPX-1", title="Refunds <b>screen</b>",
                        acceptance_criteria=[{"id": "AC-1", "text": "a"}, {"id": "AC-2", "text": "b"}])
        s.add(r)
        s.add(Requirement(project=WS, external_id="REPX-2", title="Untested story", acceptance_criteria=[{"id": "AC-1", "text": "c"}]))
        s.flush()
        for ref, technique, covers, status in [("C1", "boundary", ["AC-1"], "published"), ("C2", "security", [], "published"),
                                               ("C3", "accessibility", [], "published"), ("C4", "happy_path", ["AC-2"], "rejected")]:
            s.add(TestCase(project=WS, requirement_id=r.id, case_key=ref, external_id=ref, title=ref, technique=technique,
                           covers=covers, status=status, module="refunds"))
        s.add(WorkflowRun(id="run_report_x", workflow="story_to_tests", project=WS, subject="REPX-1"))
    yield
    wipe()


def test_coverage_report_splits_functional_and_non_functional():
    first = library.cases(WS)
    library.record(WS, [c["case_id"] for c in first if c["id"] == "C1"], "passed", "", "tess")
    d = coverage_report.data(WS)
    s = d["summary"]
    assert (s["functional"], s["non_functional"], s["cases"]) == (1, 2, 3)          # the rejected case does not count
    assert (s["criteria_covered"], s["criteria"]) == (1, 3) and (s["stories_with_cases"], s["stories"]) == (1, 2)
    assert s["missing_non_functional"] == ["usability", "compatibility", "reliability"]
    assert s["functional_results"]["passed"] == 1 and s["non_functional_results"]["not_run"] == 2
    by_type = {t["type"]: t["cases"] for t in d["by_type"]}
    assert by_type["Security"] == 1 and by_type["Usability"] == 0                    # a gap is shown, not hidden
    story = {r["story"]: r for r in d["stories"]}
    assert story["REPX-1"]["non_functional"] == 2 and story["REPX-2"]["cases"] == 0


@pytest.mark.parametrize("path", ["/api/reports/test-coverage.pdf?ws=REPX", "/api/reports/readiness.pdf", "/api/reports/system-card.pdf",
                                  "/api/reports/audit.pdf", "/api/reports/run/run_report_x.pdf", "/api/reports/evidence.pdf"])
def test_every_report_downloads_as_pdf(monkeypatch, path):
    monkeypatch.setattr("app.core.config.settings.auth_enabled", False)
    r = TestClient(app).get(path)
    assert r.status_code == 200, r.text[:300]
    assert r.headers["content-type"] == "application/pdf" and r.content.startswith(b"%PDF")
    assert "attachment" in r.headers["content-disposition"]


@pytest.mark.parametrize("path", ["/api/reports/test-coverage.html?ws=REPX", "/api/reports/run/run_report_x.html"])
def test_html_reports_open_and_escape_what_they_show(monkeypatch, path):
    monkeypatch.setattr("app.core.config.settings.auth_enabled", False)
    r = TestClient(app).get(path)
    assert r.status_code == 200 and "text/html" in r.headers["content-type"], r.text[:200]
    assert "<b>screen</b>" not in r.text


def test_reports_respect_membership_and_roles(monkeypatch):
    no_mfa(monkeypatch)
    setup_admin(TestClient(app))
    make_workspace("PAY", members=("ada",))          # an admin configured PAY in Setup
    tester = _client_for("tess", "tester", monkeypatch)
    workspaces.create(WS, "Reports", MAPPING, "ada")
    for path in ("/api/reports/test-coverage?ws=REPX", "/api/reports/test-coverage.pdf?ws=REPX", "/api/reports/run/run_report_x.pdf"):
        assert tester.get(path).status_code == 404, path
    assert tester.get("/api/reports/audit.pdf").status_code == 403
    with session_scope() as s:
        s.add(WorkspaceMember(workspace_key=WS, username="tess"))
    assert tester.get("/api/reports/test-coverage.pdf?ws=REPX").status_code == 200
