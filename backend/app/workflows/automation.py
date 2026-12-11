"""Workflow: automate a story's published test cases. A person starts it with the Automate button, after the cases
have been reviewed and published: write scripts → review them (second person) → open a pull request.

A case shows as automated once the pull request is merged and its test has passed in CI (app/testing/library.py)."""
from __future__ import annotations

from typing import Any, Optional, TypedDict

from langgraph.graph import END, START, StateGraph
from sqlalchemy import select

from app.agents.ops_agents import AutomationEngineer
from app.core.observability import audit
from app.db.models import Script, TestCase, TestDataSet, WorkflowRun
from app.db.session import session_scope
from app.mcp_client.gateway import mcp_gateway
from app.testing import library, script_runner
from app.workflows.engine import approved, bump, gate, register, save_result, set_step, start
from app.workflows.publish import publish_pr

WORKFLOW = "automate_story"
BATCH = 8          # cases per run: more than this and the model's answer gets cut short


class AutomationState(TypedDict, total=False):
    run_id: str
    project: str
    story_key: str
    case_ids: list          # library ids, e.g. C9001
    gate_counts: dict
    cases: list
    scripts: dict
    automation: dict
    pull_request: dict
    outcome: str


def candidates(project: str, story_key: str) -> list[dict]:
    """The story's published cases that are still manual, most important first."""
    return [c for c in library.cases(project) if c["story"] and c["story"]["key"] == story_key and c["automation"] == "manual"]


def active_run(project: str, story_key: str) -> str:
    with session_scope() as s:
        return s.scalar(select(WorkflowRun.id).where(WorkflowRun.project == project, WorkflowRun.workflow == WORKFLOW,
                                                     WorkflowRun.subject == story_key,
                                                     WorkflowRun.status.in_(["running", "waiting_approval"])).limit(1)) or ""


def begin(project: str, story_key: str, user: str, wait: bool = False, case_ids: Optional[list[str]] = None) -> tuple[str, int]:
    """Start automating the chosen cases (or the next batch). Raises LibraryError when there is nothing to do or a run is
    already open."""
    running = active_run(project, story_key)
    if running:
        raise library.LibraryError(f"automation for {story_key} is already in progress (run {running})", 409)
    todo = candidates(project, story_key)
    if not todo:
        raise library.LibraryError("there is no manual test case to automate: publish test cases for this story first", 409)
    if case_ids is None:
        ids = [c["id"] for c in todo[:BATCH]]
    else:
        ids = list(dict.fromkeys(case_ids))
        if not ids or len(ids) > BATCH:
            raise library.LibraryError(f"choose between 1 and {BATCH} test cases")
        if unknown := set(ids) - {c["id"] for c in todo}:
            raise library.LibraryError(f"not a manual case of {story_key}: {', '.join(sorted(unknown))}", 404)
    return start(WORKFLOW, project, story_key, {"story_key": story_key, "case_ids": ids}, user=user, wait=wait), len(ids)


def _data_for(project: str, cases: list[dict]) -> list[dict]:
    """The data sets designed with these cases; each case gets the ref it uses."""
    found: dict[tuple[str, str], dict] = {}
    with session_scope() as s:
        for c in cases:
            row = s.scalar(select(TestCase).where(TestCase.project == project, TestCase.external_id == c["id"]))
            c["data_ref"] = (row.data_ref or "") if row else ""
            if not c["data_ref"]:
                continue
            d = s.scalar(select(TestDataSet).where(TestDataSet.run_id == row.run_id, TestDataSet.ref == row.data_ref))
            if d:
                found[(row.run_id, d.ref)] = {"ref": d.ref, "description": d.description, "records": d.records}
    return list(found.values())


# --------------------------------------------------------------------------------- nodes
def write_scripts(state: AutomationState) -> dict:
    set_step(state["run_id"], "automation")
    wanted = set(state["case_ids"])
    cases = [{k: c[k] for k in ("id", "title", "preconditions", "steps", "expected", "priority", "module", "technique")}
             for c in library.cases(state["project"]) if c["id"] in wanted]
    datasets = _data_for(state["project"], cases)               # adds each case's data_ref
    bundle, validations = AutomationEngineer(state["project"]).generate(state["story_key"], cases, datasets)
    files = [f.model_dump() for f in bundle.files]
    covers = [x for x in bundle.covers_cases if x in wanted]          # an id the model made up covers nothing
    with session_scope() as s:
        for f, v in zip(files, validations):
            s.add(Script(run_id=state["run_id"], test_case_keys=covers, path=f["path"], content=f["content"],
                         status="validated" if v["ok"] else "draft", validation=v))
    set_step(state["run_id"], "automation_run")
    run = script_runner.run(state["project"], files, validations)        # only ever inside an isolated container
    return {"cases": cases, "gate_counts": {}, "scripts": {"files": files, "validations": validations, "covers": covers, "run": run}}


def _tests_branch(payload: dict) -> dict:
    """The branch a person approved: these files, with exactly this content."""
    return {"branch": f"qaforge/{payload['story_key'].lower()}-tests",
            "files": [{"path": f["path"], "content": f["content"]} for f in payload["files"]],
            "message": f"QAForge: automation for {payload['story_key']} ({len(payload['covers'])} cases)"}


def automation_gate(state: AutomationState) -> dict:
    sc = state["scripts"]
    payload = {"story_key": state["story_key"], "files": sc["files"], "validations": sc["validations"], "covers": sc["covers"],
               "run": sc.get("run") or {"status": "not_run", "detail": "Not run."}}
    decision, apr_id = gate(state, "automation", f"Review generated automation for {state['story_key']}", payload,
                            tools=["code.create_branch_with_patch"],
                            writes=lambda p, d: [("code.create_branch_with_patch", _tests_branch(p))])
    out: dict[str, Any] = {"gate_counts": bump(state, "automation")}
    if approved(decision):
        branch = _tests_branch(payload)["branch"]
        res = mcp_gateway.call("automation_engineer", "code.create_branch_with_patch", _tests_branch(payload), approval_id=apr_id)
        with session_scope() as s:
            for scr in s.scalars(select(Script).where(Script.run_id == state["run_id"])):
                scr.branch, scr.status = branch, "proposed" if res.get("ok") else scr.status
        save_result(state["run_id"], automation={"branch": branch, "cases": sc["covers"],
                                                 "result": {k: res.get(k) for k in ("ok", "commit", "patch_file", "error")}})
        audit("automation_engineer", "branch_proposed", branch, {"commit": res.get("commit")})
        out["automation"] = {"ok": bool(res.get("ok")), "branch": branch, "files": [f["path"] for f in sc["files"]],
                             "covers": len(sc["covers"]), "error": res.get("error")}
    else:
        with session_scope() as s:
            for scr in s.scalars(select(Script).where(Script.run_id == state["run_id"])):
                scr.status = "rejected"
    return out


def publish_gate(state: AutomationState) -> dict:
    """Second gate: push the approved branch to GitHub and open a pull request (only when GitHub is configured)."""
    a = state.get("automation") or {}
    if not a.get("ok"):
        err = a.get("error") or "the branch with the generated tests could not be created"
        save_result(state["run_id"], pull_request={"status": "skipped", "branch": a.get("branch", ""),
                                                   "detail": f"No pull request was attempted because the automation branch was not created: {err}"})
        return {}
    body = (f"QAForge generated {a['covers']} automated test(s) for {state['story_key']}.\n\nFiles:\n"
            + "\n".join(f"- `{f}`" for f in a["files"]))
    out = publish_pr(state, "automation_engineer", a["branch"], a["files"],
                     f"QAForge: automated tests for {state['story_key']}", body,
                     f"Push branch and open pull request for {state['story_key']}")
    if "gate_counts" in out and "pull_request" not in out:       # the pull request was refused: the cases are manual again
        with session_scope() as s:
            for scr in s.scalars(select(Script).where(Script.run_id == state["run_id"])):
                scr.status = "rejected"
    return out


@register(WORKFLOW)
def build() -> StateGraph:
    g = StateGraph(AutomationState)
    for name, fn in [("write_scripts", write_scripts), ("automation_gate", automation_gate), ("publish_gate", publish_gate)]:
        g.add_node(name, fn)
    g.add_edge(START, "write_scripts")
    g.add_edge("write_scripts", "automation_gate")
    g.add_edge("automation_gate", "publish_gate")
    g.add_edge("publish_gate", END)
    return g
