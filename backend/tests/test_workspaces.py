"""Workspaces: roles, membership on every request, per-call tool mapping, set-up health and the automatic sync."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select

from app.db.models import (Approval, AuditEvent, Defect, Requirement, SyncRun, Workspace, WorkspaceMember, WorkflowRun)
from app.db.session import session_scope
from app.main import app
from app.mcp_client.gateway import ApprovalRequired, mcp_gateway
from app.sync import service as sync
from app.testing import library
from app.workspaces import context as wsx
from app.workspaces import service as workspaces
from tests.test_auth import H, _client_for, no_mfa, on, post, setup_admin  # noqa: F401  (`on` switches sign-in on)
from tests.support.workspaces import MAPPING, approved, make_workspace  # noqa: E402

OTHER = "SHOPB"


def _wipe():
    sync.wait_idle(OTHER)
    sync.wait_idle("PAY")
    with session_scope() as s:
        s.execute(delete(Workspace).where(Workspace.key != "PAY"))      # PAY is the configured workspace every test shares
        s.execute(delete(WorkspaceMember))
        for r in s.scalars(select(WorkflowRun).where(WorkflowRun.project == OTHER)):
            s.execute(delete(Approval).where(Approval.run_id == r.id))
            s.delete(r)
        s.execute(delete(Requirement).where(Requirement.project == OTHER))
        s.execute(delete(Defect).where(Defect.project == OTHER))


@pytest.fixture(autouse=True)
def clean():
    _wipe()
    yield
    _wipe()


@pytest.fixture()
def people(monkeypatch):
    """An admin, a tester and a lead who belong to PAY only, and a second workspace they are not in."""
    no_mfa(monkeypatch)
    admin = TestClient(app)
    setup_admin(admin)
    make_workspace("PAY", members=("ada",))          # an admin configured PAY in Setup
    tester = _client_for("tess", "tester", monkeypatch)
    lead = _client_for("lena", "lead", monkeypatch)
    workspaces.create(OTHER, "Shop B", {**MAPPING, "confluence_space": "SHOPB", "github_repo": "demo/shop-b"}, "ada")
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
                                  "/api/approvals/apr_other_ws", "/api/reports/run/run_other_ws",
                                  "/api/reports/run/run_other_ws.html"])
def test_objects_of_another_workspace_look_like_they_do_not_exist(people, path):
    assert people.tester.get(path).status_code == 404
    assert people.lead.get(path).status_code == 404


def test_run_traces_are_for_admins_whatever_the_workspace(people):
    for run in ("run_other_ws", "run_that_does_not_exist"):          # same answer either way: nothing to probe
        assert people.tester.get(f"/api/runs/{run}/trace").status_code == 403
        assert people.lead.get(f"/api/runs/{run}/trace").status_code == 403


def test_metrics_cover_only_a_workspace_the_person_belongs_to(people):
    assert people.tester.get("/api/reports/metrics", headers=in_ws(OTHER)).status_code == 403
    page = people.tester.get("/api/reports/metrics", params={"project": OTHER}, headers=in_ws("PAY")).json()
    assert page["workspace"] == "PAY"
    for path in ("/api/governance/dashboard", "/api/admin/observability", "/api/reports/detail/observability"):
        assert people.tester.get(path, headers=in_ws(OTHER)).status_code == 403, path
    with session_scope() as s:                  # what PAY really has waiting (other tests may leave some): never SHOPB's
        pay_waiting = s.scalar(select(func.count()).select_from(Approval).join(WorkflowRun, WorkflowRun.id == Approval.run_id)
                               .where(WorkflowRun.project == "PAY", Approval.status == "pending"))
    assert people.tester.get("/api/governance/dashboard", headers=in_ws("PAY")).json()["stats"]["approvals_waiting"] == pay_waiting
    theirs = people.admin.get("/api/governance/dashboard", headers=in_ws(OTHER)).json()["stats"]
    assert theirs["approvals_waiting"] == 1 and theirs["workspace"] == OTHER
    assert people.tester.post("/api/stories/SHOPB-1/automate", json={}, headers=H).status_code == 404


def test_nothing_in_another_workspace_can_be_changed(people):
    assert people.tester.post("/api/approvals/apr_other_ws/decide", json={"status": "approved"}, headers=H).status_code == 404
    assert people.tester.post("/api/stories/SHOPB-1/generate", json={}, headers=H).status_code == 404
    assert people.lead.post("/api/defects/SHOPB-9/fixed", json={}, headers=H).status_code == 404
    with session_scope() as s:
        assert s.get(Approval, "apr_other_ws").status == "pending"


def test_a_signed_in_person_with_no_workspace_gets_nothing(people):
    with session_scope() as s:
        s.execute(delete(WorkspaceMember).where(WorkspaceMember.username == "tess"))
    for path in ("/api/stories", "/api/runs", "/api/approvals", "/api/defects"):
        assert people.tester.get(path).status_code == 403, path


def test_only_an_admin_manages_workspaces_and_members(people):
    for c in (people.tester, people.lead):
        assert post(c, "/api/workspaces", jira_project="NEWW").status_code == 403
        assert c.put("/api/workspaces/PAY/members", json={"members": []}, headers=H).status_code == 403
        assert c.patch("/api/workspaces/PAY", json={"github_repo": "evil/repo"}, headers=H).status_code == 403
        assert c.get("/api/setup/health").status_code == 403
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
    r = post(people.admin, "/api/workspaces", jira_project="NEWW", **{field: value})
    assert r.status_code == 422, r.text
    assert "NEWW" not in workspaces.all_keys()          # nothing half-saved


def test_one_workspace_per_jira_project(people):
    assert post(people.admin, "/api/workspaces", jira_project=OTHER, **MAPPING).status_code == 409


def test_there_is_no_default_workspace_until_an_admin_configures_one():
    from app.workspaces import service
    with pytest.raises(service.WorkspaceError):
        service.create("NOMAP", "Unconfigured", {}, "ada")            # every required setting must be picked first
    assert "NOMAP" not in service.all_keys()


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
        res = mcp_gateway.call("api", "jira.get_issue", {"key": "PAY-412", "ws_context": {"jira_project": "PAY", "is_default": True}})
    assert "error" in res


def test_an_approval_from_one_workspace_authorises_nothing_in_another(people):
    with session_scope() as s:
        s.get(Approval, "apr_other_ws").status = "approved"
    with wsx.use("PAY"), pytest.raises(ApprovalRequired):
        mcp_gateway.call("bug_reporter", "jira.create_issue", {"summary": "x", "description": "y"}, approval_id="apr_other_ws")


def test_setup_health_says_what_is_missing(people):
    h = people.admin.get("/api/setup/health").json()
    items = {i["id"]: i for i in h["items"]}
    assert items[f"mapping:{OTHER}"]["ok"]                                       # every required setting was picked
    assert not items[f"code:{OTHER}"]["ok"] and "not downloaded" in items[f"code:{OTHER}"]["detail"]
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
    with wsx.use("PAY"):
        mcp_gateway.call("orchestrator", "jira.add_comment", {"key": "PAY-460", "body": "changed just now"},
                         approval_id=approved(["jira.add_comment"]))
        recent = mcp_gateway.call("ingestion", "jira.list_all", {"project": "PAY", "updated_since_minutes": 5})["issues"]
        every = mcp_gateway.call("ingestion", "jira.list_all", {"project": "PAY"})["issues"]
    assert "PAY-460" in {i["key"] for i in recent} and len(recent) < len(every)


def test_active_runs_filter_returns_only_running_and_waiting_in_workspace(people):
    ids = {}
    with session_scope() as s:
        for name, st in (("run_act_r", "running"), ("run_act_w", "waiting_approval"),
                         ("run_act_c", "completed"), ("run_act_f", "failed")):
            s.add(WorkflowRun(id=name, workflow="story_to_tests", project="PAY", subject="PAY-1", status=st))
            ids[st] = name
    try:
        got = {r["id"] for r in people.tester.get("/api/runs", params={"active": "true"}).json()}
        assert {"run_act_r", "run_act_w"} <= got
        assert "run_act_c" not in got and "run_act_f" not in got
    finally:
        with session_scope() as s:
            for name in ids.values():
                obj = s.get(WorkflowRun, name)
                if obj is not None:
                    s.delete(obj)


def test_terminate_run_and_terminate_all(people):
    created_runs = ("run_term_tess", "run_term_admin", "run_term_done")
    created_aprs = ("apr_term_tess", "apr_term_admin")
    with session_scope() as s:
        s.add(WorkflowRun(id="run_term_tess", workflow="story_to_tests", project="PAY", subject="PAY-1",
                          status="waiting_approval", created_by="tess"))
        s.add(WorkflowRun(id="run_term_admin", workflow="story_to_tests", project="PAY", subject="PAY-1",
                          status="waiting_approval", created_by="asha"))
        s.add(WorkflowRun(id="run_term_done", workflow="story_to_tests", project="PAY", subject="PAY-1",
                          status="completed", created_by="asha"))
        s.add(Approval(id="apr_term_tess", run_id="run_term_tess", gate="review", title="Review tess"))
        s.add(Approval(id="apr_term_admin", run_id="run_term_admin", gate="clarify", title="Clarify admin"))
    try:
        # Cross-workspace run appears non-existent (404), tester cannot terminate admin's run (403)
        assert post(people.tester, "/api/runs/run_other_ws/terminate").status_code == 404
        assert post(people.tester, "/api/runs/run_term_admin/terminate").status_code == 403

        # Starter can terminate their own pending run, clearing its pending approval and active status
        r = post(people.tester, "/api/runs/run_term_tess/terminate")
        assert r.status_code == 200 and r.json()["status"] == "cancelled"
        assert post(people.tester, "/api/runs/run_term_tess/terminate").status_code == 409

        active_ids = {x["id"] for x in people.tester.get("/api/runs", params={"active": "true"}).json()}
        pending_aprs = {x["id"] for x in people.tester.get("/api/approvals").json()}
        assert "run_term_tess" not in active_ids and "apr_term_tess" not in pending_aprs
        assert "run_term_admin" in active_ids and "apr_term_admin" in pending_aprs

        # Lead can terminate all remaining active runs in the workspace without affecting completed runs
        r_all = post(people.lead, "/api/runs/terminate-all")
        assert r_all.status_code == 200 and "run_term_admin" in r_all.json()["run_ids"]
        assert {x["id"] for x in people.lead.get("/api/runs", params={"active": "true"}).json()} == set()
        with session_scope() as s:
            assert s.get(WorkflowRun, "run_term_done").status == "completed"
            assert s.get(Approval, "apr_term_admin").status == "cancelled"
    finally:
        with session_scope() as s:
            for aid in created_aprs:
                obj = s.get(Approval, aid)
                if obj is not None:
                    s.delete(obj)
            for rid in created_runs:
                obj = s.get(WorkflowRun, rid)
                if obj is not None:
                    s.delete(obj)
