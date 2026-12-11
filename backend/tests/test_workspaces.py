"""Workspaces: roles, membership on every request, per-call tool mapping, set-up health and the automatic sync."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app.db.models import (Approval, AuditEvent, Defect, Requirement, SyncRun, Workspace, WorkspaceMember, WorkflowRun)
from app.db.session import session_scope
from app.main import app
from app.mcp_client.gateway import ApprovalRequired, mcp_gateway
from app.sync import service as sync
from app.testing import library
from app.workspaces import context as wsx
from app.workspaces import service as workspaces
from tests.support import workspace
from tests.test_auth import H, _client_for, no_mfa, on, post, setup_admin  # noqa: F401  (`on` switches sign-in on)

OTHER = "SHOPB"


def _wipe():
    sync.wait_idle(OTHER)
    sync.wait_idle("PAY")
    with session_scope() as s:
        s.execute(delete(Workspace))
        s.execute(delete(WorkspaceMember))
        for r in s.scalars(select(WorkflowRun).where(WorkflowRun.project == OTHER)):
            s.execute(delete(Approval).where(Approval.run_id == r.id))
            s.delete(r)
        s.execute(delete(Requirement).where(Requirement.project == OTHER))
        s.execute(delete(Defect).where(Defect.project == OTHER))


@pytest.fixture(autouse=True)
def clean():
    _wipe()
    workspace.standard()
    yield
    _wipe()


@pytest.fixture()
def people(monkeypatch):
    """An admin, a tester and a lead who belong to PAY only, and a second workspace they are not in."""
    no_mfa(monkeypatch)
    admin = TestClient(app)
    setup_admin(admin)
    tester = _client_for("tess", "tester", monkeypatch)
    lead = _client_for("lena", "lead", monkeypatch)
    workspaces.create(OTHER, "Shop B", {}, "ada")
    with session_scope() as s:
        s.add(Requirement(project=OTHER, external_id="SHOPB-1", title="Secret story"))
        run = WorkflowRun(id="run_other_ws", workflow="story_to_tests", project=OTHER, subject="SHOPB-1", status="waiting_approval")
        s.add(run)
        s.add(Approval(id="apr_other_ws", run_id=run.id, gate="review", title="t", payload={"tools": ["jira.create_issue"]}))
        s.add(Defect(project=OTHER, external_id="SHOPB-9", title="Other team's bug", status="filed"))
    return type("P", (), {"admin": admin, "tester": tester, "lead": lead})


def in_ws(key: str) -> dict:
    return {**H, "X-QAForge-Workspace": key}


# ------------------------------------------------------------------------------------------------ membership
def test_people_see_only_their_workspaces_and_admins_see_all(people):
    assert [w["key"] for w in people.tester.get("/api/workspaces").json()["workspaces"]] == ["PAY"]
    assert [w["key"] for w in people.admin.get("/api/workspaces").json()["workspaces"]] == ["PAY", OTHER]


def test_a_workspace_header_is_only_honoured_for_members(people):
    r = people.tester.get("/api/stories", headers=in_ws(OTHER))
    assert r.status_code == 403 and r.json()["code"] == "workspace_forbidden"
    assert {s["project"] for s in people.tester.get("/api/stories", headers=in_ws("PAY")).json()} == {"PAY"}
    assert [s["external_id"] for s in people.admin.get("/api/stories", headers=in_ws(OTHER)).json()] == ["SHOPB-1"]


def test_a_project_sent_by_the_browser_is_ignored(people):
    for path in ("/api/stories", "/api/runs", "/api/defects"):
        body = people.tester.get(path, params={"project": OTHER}).text
        assert "SHOPB" not in body and "Secret story" not in body, path


@pytest.mark.parametrize("path", ["/api/stories/SHOPB-1", "/api/coverage/SHOPB-1", "/api/runs/run_other_ws",
                                  "/api/runs/run_other_ws/trace", "/api/stories/SHOPB-1/automation", "/api/stories/SHOPB-1/code", "/api/approvals/apr_other_ws", "/api/approvals/apr_other_ws/replies", "/api/reports/run/run_other_ws",
                                  "/api/reports/run/run_other_ws.html"])
def test_objects_of_another_workspace_look_like_they_do_not_exist(people, path):
    assert people.tester.get(path).status_code == 404
    assert people.lead.get(path).status_code == 404


def test_metrics_cover_only_a_workspace_the_person_belongs_to(people):
    assert people.tester.get("/api/reports/metrics", headers=in_ws(OTHER)).status_code == 403
    page = people.tester.get("/api/reports/metrics", params={"project": OTHER}, headers=in_ws("PAY")).json()
    assert page["workspace"] == "PAY"
    for path in ("/api/governance/dashboard", "/api/admin/observability", "/api/reports/detail/observability"):
        assert people.tester.get(path, headers=in_ws(OTHER)).status_code == 403, path
    for name in ("governance", "observability"):                    # a download link names the workspace instead
        assert people.tester.get(f"/api/reports/detail/{name}.pdf?ws={OTHER}").status_code == 404, name
    assert people.tester.get("/api/governance/dashboard", headers=in_ws("PAY")).json()["stats"]["workspace"] == "PAY"
    theirs = people.admin.get("/api/governance/dashboard", headers=in_ws(OTHER)).json()["stats"]
    assert theirs["approvals_waiting"] == 1 and theirs["workspace"] == OTHER
    assert people.tester.post("/api/stories/SHOPB-1/automate", json={}, headers=H).status_code == 404


def test_nothing_in_another_workspace_can_be_changed(people):
    assert people.tester.post("/api/approvals/apr_other_ws/decide", json={"status": "approved"}, headers=H).status_code == 404
    assert people.tester.post("/api/stories/SHOPB-1/generate", json={}, headers=H).status_code == 404
    assert people.tester.post("/api/approvals/apr_other_ws/ask-po", json={}, headers=H).status_code == 404
    assert people.tester.put("/api/stories/SHOPB-1/code", json={"commit": ""}, headers=H).status_code == 404
    assert people.lead.post("/api/defects/SHOPB-9/fixed", json={}, headers=H).status_code == 404
    with session_scope() as s:
        assert s.get(Approval, "apr_other_ws").status == "pending"


def test_a_signed_in_person_with_no_workspace_gets_nothing(people):
    with session_scope() as s:
        s.execute(delete(WorkspaceMember).where(WorkspaceMember.username == "tess"))
    for path in ("/api/stories", "/api/runs", "/api/approvals", "/api/insights", "/api/code-coverage", "/api/gate/releases", "/api/problems"):
        assert people.tester.get(path).status_code == 403, path


def test_only_an_admin_manages_workspaces_and_members(people):
    for c in (people.tester, people.lead):
        assert post(c, "/api/workspaces", jira_project="NEWW").status_code == 403
        assert c.put("/api/workspaces/PAY/members", json={"members": []}, headers=H).status_code == 403
        assert c.patch("/api/workspaces/PAY", json={"github_repo": "evil/repo"}, headers=H).status_code == 403
        assert c.get("/api/setup/health").status_code == 403
        assert c.get("/api/admin/settings").status_code == 403
        assert c.put("/api/admin/settings", json={"values": {}}, headers=H).status_code == 403
        assert c.get("/api/workspaces/PAY/github-check").status_code == 403
        assert c.get("/api/workspaces/suggest", params={"jira_project": "PAY"}).status_code == 403
    r = people.admin.put(f"/api/workspaces/{OTHER}/members", json={"members": ["tess"]}, headers=H)
    assert r.status_code == 200 and r.json()["members"] == ["tess"]
    assert people.tester.get("/api/stories", headers=in_ws(OTHER)).status_code == 200
    with session_scope() as s:
        assert s.scalar(select(AuditEvent).where(AuditEvent.action == "workspace_members_set", AuditEvent.target == OTHER))


def test_evidence_pack_needs_access_to_every_workspace(people):
    assert people.lead.get("/api/reports/evidence.html").status_code == 403
    assert people.admin.get("/api/reports/evidence.html").status_code == 200


@pytest.mark.parametrize("field,value", [("github_repo", "not-a-repo"), ("github_branch", "../x"), ("github_workflow", "../../x.yml"),
                                         ("source_path", "/definitely/not/allowed"), ("confluence_space", "a b")])
def test_a_workspace_with_a_bad_mapping_is_refused(people, field, value):
    body = {"github_repo": "acme/new", "app_url": "https://new.example.test", field: value}
    r = post(people.admin, "/api/workspaces", jira_project="NEWW", **body)
    assert r.status_code == 422, r.text
    assert "NEWW" not in workspaces.all_keys()          # nothing half-saved


def test_a_workspace_needs_a_repository_and_an_application_url(people, monkeypatch):
    monkeypatch.setattr(sync, "start", lambda *a, **k: True)
    r = post(people.admin, "/api/workspaces", jira_project="NEWW")
    assert r.status_code == 422 and "repository" in r.json()["detail"] and "application URL" in r.json()["detail"]
    for bad in ("localhost:8100", "javascript:alert(1)", "https://user:secret@host/"):
        assert post(people.admin, "/api/workspaces", jira_project="NEWW", github_repo="acme/new", app_url=bad).status_code == 422, bad
    assert "NEWW" not in workspaces.all_keys()
    r = post(people.admin, "/api/workspaces", jira_project="NEWW", github_repo="acme/new", app_url="https://new.example.test",
             critical_modules=["billing.*"])
    assert r.status_code == 200, r.text
    assert (r.json()["app_url"], r.json()["critical_modules"]) == ("https://new.example.test", ["billing.*"])
    assert wsx.mapping("NEWW")["app_url"] == "https://new.example.test"
    assert people.admin.patch("/api/workspaces/NEWW", json={"app_url": ""}, headers=H).status_code == 422       # not removable
    assert people.admin.patch("/api/workspaces/NEWW", json={"name": "Renamed"}, headers=H).status_code == 200
    assert workspaces.get("NEWW")["app_url"] == "https://new.example.test"


def test_critical_modules_belong_to_the_workspace(people):
    from app.gate import service as gate
    workspaces.create(OTHER + "2", "Shop C", {"critical_modules": ["loans"]}, "ada")
    assert gate.gate_policy(OTHER + "2")["critical_modules"] == ["loans"]
    assert gate.gate_policy("PAY")["critical_modules"] == ["payments.refunds"]
    assert gate.gate_policy(OTHER)["critical_modules"] == []
    assert people.tester.get("/api/gate/policy", headers=in_ws("PAY")).json()["critical_modules"] == ["payments.refunds"]


def test_one_workspace_per_jira_project(people):
    r = post(people.admin, "/api/workspaces", jira_project=OTHER, github_repo="acme/b", app_url="https://b.example.test")
    assert r.status_code == 409


def test_suggestions_match_by_key_or_name():
    options = [{"key": "acme/billing-service", "name": "acme/billing-service"}, {"key": "acme/shoppay", "name": "acme/shoppay"}]
    assert workspaces.best_match(options, "PAY", "ShopPay") == "acme/shoppay"
    assert workspaces.best_match([{"key": "Zebra", "name": "Zebra"}], "PAY", "ShopPay") is None


def test_a_new_installation_has_no_workspace_until_an_admin_creates_one(monkeypatch):
    no_mfa(monkeypatch)
    admin = TestClient(app)
    setup_admin(admin)
    with session_scope() as s:
        s.execute(delete(Workspace))
    assert admin.get("/api/workspaces").json()["workspaces"] == []
    r = admin.get("/api/stories")
    assert r.status_code == 409 and "Setup" in r.json()["detail"]
    assert admin.get("/api/config").json()["project"] == ""


def test_nothing_is_borrowed_from_env(monkeypatch):
    monkeypatch.setenv("GITHUB_REPO", "someone/else")
    monkeypatch.setenv("CONFLUENCE_SPACE_KEY", "ELSE")
    workspaces.create(OTHER, "Shop B", {}, "ada")
    for key in ("PAY", OTHER):
        assert wsx.mapping(key)["github_repo"] == "" and wsx.mapping(key)["confluence_space"] != "ELSE"
    assert wsx.source_dir(OTHER) is None


def test_upgrade_copies_the_old_default_workspaces_settings_from_env_once(monkeypatch, tmp_path):
    with session_scope() as s:
        s.add(Workspace(key="UPG", name="UPG (default)", created_by="system", github_branch="release"))
    for name, value in (("QAFORGE_DEFAULT_PROJECT", "UPG"), ("GITHUB_REPO", "acme/shop"), ("CONFLUENCE_SPACE_KEY", "SHOP"),
                        ("GITHUB_BRANCH", "main"), ("CODE_REPO_PATH", str(tmp_path))):
        monkeypatch.setenv(name, value)
    assert workspaces.adopt_env_settings() == "UPG"
    w = workspaces.get("UPG")
    assert (w["github_repo"], w["confluence_space"], w["github_branch"], w["name"]) == ("acme/shop", "SHOP", "release", "UPG")
    assert w["source_path"] == str(tmp_path.resolve())
    with session_scope() as s:
        s.get(Workspace, "UPG").github_repo = ""            # someone clears it later: it stays cleared
    assert workspaces.adopt_env_settings() is None and workspaces.get("UPG")["github_repo"] == ""


# ------------------------------------------------------------------------------------------------ the tool layer
def test_tools_receive_the_active_workspace_on_every_call(people):
    with wsx.use("PAY"):
        assert mcp_gateway.call("api", "jira.get_issue", {"key": "PAY-412"})["key"] == "PAY-412"
        assert mcp_gateway.call("api", "ci.list_runs", {})["runs"]
    with wsx.use(OTHER):          # same server processes, different mapping: nothing of PAY is visible
        assert "error" in mcp_gateway.call("api", "jira.get_issue", {"key": "PAY-412"})
        assert mcp_gateway.call("api", "ci.list_runs", {})["runs"] == []
        assert mcp_gateway.call("ingestion", "jira.list_all", {"project": "PAY"})["issues"] == []
        assert mcp_gateway.call("ingestion", "confluence.search", {"query": ""})["pages"] == []
        assert library.search(OTHER) == []
        assert mcp_gateway.call("ingestion", "code.list_files", {})["files"] == []      # no source folder: not the sample app


def test_a_caller_cannot_choose_the_mapping_itself(people):
    with wsx.use(OTHER):
        res = mcp_gateway.call("api", "jira.get_issue", {"key": "PAY-412", "ws_context": {"jira_project": "PAY"}})
    assert "error" in res


def test_an_approval_from_one_workspace_authorises_nothing_in_another(people):
    with session_scope() as s:
        s.get(Approval, "apr_other_ws").status = "approved"
    with wsx.use("PAY"), pytest.raises(ApprovalRequired):
        mcp_gateway.call("bug_reporter", "jira.create_issue", {"summary": "x", "description": "y"}, approval_id="apr_other_ws")


def test_setup_health_says_what_is_missing(people):
    h = people.admin.get("/api/setup/health").json()
    items = {i["id"]: i for i in h["items"]}
    detail = items[f"mapping:{OTHER}"]["detail"]
    assert not items[f"mapping:{OTHER}"]["ok"] and "repository" in detail and "application URL" in detail
    assert not items[f"members:{OTHER}"]["ok"] and items["members:PAY"]["ok"]
    assert h["ready"] is False and h["missing"] >= 2


# ------------------------------------------------------------------------------------------------ sync
def test_a_sync_fetches_without_any_script_and_is_recorded_and_audited():
    out = sync.run_sync("PAY", "manual", "ada", full=True)
    assert out["status"] == "ok", out
    assert out["counts"]["issues"] >= 20 and out["counts"]["pages"] >= 3 and out["counts"]["code_files"] > 0
    st = sync.status("PAY")
    assert st["last"]["status"] == "ok" and st["last_success_at"] and not st["running"]
    with session_scope() as s:
        assert s.scalar(select(AuditEvent).where(AuditEvent.action == "workspace_synced", AuditEvent.target == "PAY"))


def _fake_ingest(calls, fail_times=0):
    def run(key, since_minutes=0):
        calls.append(since_minutes)
        if len(calls) <= fail_times:
            return {"errors": ["Jira: HTTP 503"], "issues": 0}
        return {"errors": [], "issues": 1}
    return run


def test_sync_is_incremental_after_the_first_success(monkeypatch):
    calls: list[int] = []
    monkeypatch.setattr("app.rag.ingest.ingest_all", _fake_ingest(calls))
    monkeypatch.setattr("app.services.ops.sync_ci", lambda key: {"runs": 0})
    with session_scope() as s:
        s.execute(delete(SyncRun).where(SyncRun.workspace_key == "PAY"))
    sync.run_sync("PAY")
    sync.run_sync("PAY")
    sync.run_sync("PAY", full=True)
    assert calls[0] == 0 and 0 < calls[1] <= sync.OVERLAP_MINUTES + 1 and calls[2] == 0


def test_sync_retries_then_succeeds(monkeypatch):
    calls: list[int] = []
    waits: list[float] = []
    monkeypatch.setattr("app.rag.ingest.ingest_all", _fake_ingest(calls, fail_times=2))
    monkeypatch.setattr("app.services.ops.sync_ci", lambda key: {"runs": 0})
    monkeypatch.setattr(sync.time, "sleep", waits.append)
    monkeypatch.setenv("SYNC_RETRY_BASE_S", "5")
    out = sync.run_sync("PAY")
    assert out["status"] == "ok" and out["attempts"] == 3 and waits == [5.0, 10.0]


def test_a_failed_sync_is_reported_and_does_not_move_the_cursor(monkeypatch):
    monkeypatch.setattr("app.rag.ingest.ingest_all", _fake_ingest([], fail_times=99))
    monkeypatch.setattr("app.services.ops.sync_ci", lambda key: {"runs": 0})
    monkeypatch.setattr(sync.time, "sleep", lambda s: None)
    before = sync.last_success("PAY")
    out = sync.run_sync("PAY")
    assert out["status"] == "failed" and out["errors"] == ["Jira: HTTP 503"]
    assert sync.last_success("PAY") == before
    assert sync.status("PAY")["last"]["errors"] == ["Jira: HTTP 503"]


def test_only_one_sync_at_a_time_per_workspace():
    lock = sync._lock("PAY")
    assert lock.acquire(blocking=False)
    try:
        assert sync.run_sync("PAY") == {"status": "already_running"}
        assert sync.start("PAY") is False
    finally:
        lock.release()


def test_sync_panel_and_button_are_for_leads_and_admins(people, monkeypatch):
    started: list = []
    monkeypatch.setattr(sync, "start", lambda *a, **k: started.append(a) or True)
    assert people.tester.get("/api/sync").status_code == 403
    assert post(people.tester, "/api/sync").status_code == 403
    assert people.lead.get("/api/sync").json()["workspace"] == "PAY"
    assert post(people.lead, "/api/sync").json()["started"] is True and started[0][0] == "PAY"


def test_incremental_fetch_returns_only_recent_changes():
    from app.governance import approvals
    comment = {"key": "PAY-460", "body": "changed just now"}
    with session_scope() as s:
        s.add(Approval(id="apr_incremental", run_id="none", gate="clarify", title="t", status="answered",
                       payload={"tools": ["jira.add_comment"]}))
    approvals.bind("apr_incremental", "jira.add_comment", comment)
    with wsx.use("PAY"):
        mcp_gateway.call("orchestrator", "jira.add_comment", comment, approval_id="apr_incremental")
        recent = mcp_gateway.call("ingestion", "jira.list_all", {"project": "PAY", "updated_since_minutes": 5})["issues"]
        every = mcp_gateway.call("ingestion", "jira.list_all", {"project": "PAY"})["issues"]
    assert "PAY-460" in {i["key"] for i in recent} and len(recent) < len(every)


def test_notices_are_only_those_of_a_workspace_the_person_belongs_to(people):
    from app.services import notices
    notices.add(OTHER, "environment", "Their private outage", run_id="run_notice_other_ws")
    assert people.tester.get("/api/notices", headers=in_ws(OTHER)).status_code == 403
    assert "private outage" not in people.tester.get("/api/notices", headers=in_ws("PAY")).text
    assert "private outage" in people.admin.get("/api/notices", headers=in_ws(OTHER)).text


def test_my_work_and_assignments_stay_inside_the_workspace(people):
    assert people.tester.get("/api/my-work", headers=in_ws(OTHER)).status_code == 403
    assert people.tester.get("/api/people", headers=in_ws(OTHER)).status_code == 403
    assert "SHOPB" not in people.tester.get("/api/my-work", headers=in_ws("PAY")).text
    assert people.lead.put("/api/stories/SHOPB-1/assignment", json={"assignee": ""}, headers=in_ws("PAY")).status_code == 404


def test_only_a_lead_or_admin_reassigns_a_story(people):
    with session_scope() as s:
        s.add(Requirement(project="PAY", external_id="PAY-9002", title="Assign me"))
    body = {"assignee": "tess"}
    assert people.tester.put("/api/stories/PAY-9002/assignment", json=body, headers=in_ws("PAY")).status_code == 403
    assert people.lead.put("/api/stories/PAY-9002/assignment", json=body, headers=in_ws("PAY")).status_code == 200
    with session_scope() as s:
        s.execute(delete(Requirement).where(Requirement.external_id == "PAY-9002"))


def test_cases_of_another_workspace_cannot_be_rechecked_or_reported(people):
    from app.db.models import TestCase
    with session_scope() as s:
        c = TestCase(project=OTHER, case_key="TC-OTHER", title="Theirs", status="published")
        s.add(c)
        s.flush()
        cid = c.id
    for action in ("reviewed", "bug"):
        assert people.lead.post(f"/api/tests/{cid}/{action}", headers=in_ws("PAY")).status_code == 404, action
    with session_scope() as s:
        s.execute(delete(TestCase).where(TestCase.id == cid))


def test_cycles_stay_inside_the_workspace_and_only_a_lead_signs_off(people):
    from app.db.models import CycleCase, TestCycle
    with session_scope() as s:
        s.add(TestCycle(id="cyc_theirs", project=OTHER, name="Theirs"))
        s.add(TestCycle(id="cyc_ours", project="PAY", name="Ours"))
    assert people.tester.get("/api/cycles", headers=in_ws(OTHER)).status_code == 403
    assert "Theirs" not in people.tester.get("/api/cycles", headers=in_ws("PAY")).text
    assert people.lead.post("/api/cycles/cyc_theirs/signoff", json={"note": ""}, headers=in_ws("PAY")).status_code == 404
    assert people.tester.post("/api/cycles/cyc_ours/signoff", json={"note": ""}, headers=in_ws("PAY")).status_code == 403
    assert people.lead.post("/api/cycles/cyc_ours/signoff", json={"note": ""}, headers=in_ws("PAY")).status_code == 200
    with session_scope() as s:
        s.execute(delete(CycleCase))
        s.execute(delete(TestCycle))
