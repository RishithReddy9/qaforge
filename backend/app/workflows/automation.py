"""Workflow: automate a story's published test cases. A person starts it with the Automate button, after the cases
have been reviewed and published: write scripts → review them (second person) → open a pull request.

A case shows as automated in the library only once its tests are merged and have passed in CI (app/testing/library.py)."""
from __future__ import annotations

import re
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from sqlalchemy import select

from app.agents.ops_agents import AutomationEngineer
from app.core.observability import audit
from app.db.models import Script, TestCase, TestDataSet, WorkflowRun
from app.db.session import session_scope
from app.mcp_client.gateway import mcp_gateway
from app.testing import case_types, library
from app.workflows.engine import bump, gate, register, save_result, set_step, start
from app.workflows.publish import publish_pr

WORKFLOW = "automate_story"
CHUNK = 6          # cases per model answer: more than this and the answer risks being cut short
MAX_CASES = 40     # cases per run (several batches of CHUNK, one review): a bound on time, cost and review size


class AutomationState(TypedDict, total=False):
    run_id: str
    project: str
    story_key: str
    target_id: str
    case_ids: list          # library ids, e.g. C9001
    not_automated: list     # chosen cases this test type cannot check, with the reason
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


def suggest(project: str, story_key: str) -> list[dict]:
    """Which manual cases are worth automating, with the reason. The tester decides."""
    out = []
    for i, c in enumerate(candidates(project, story_key)):
        text = f"{c.get('title', '')} {' '.join(map(str, c.get('steps') or []))}".lower()
        if re.search(r"\b(visual|look and feel|usability|exploratory|manually|captcha|otp|email inbox|print)\b", text):
            ok, why = False, "needs human judgement or something a script cannot reach"
        elif c.get("priority") in ("P1", "P2"):
            ok, why = True, f"{c.get('priority')}: worth repeating on every change"
        else:
            ok, why = False, "low priority: keep manual unless it is run often"
        kind, kind_why = case_types.classify(c)
        if kind == "manual":
            ok, why = False, kind_why
        out.append({"case_id": c["id"], "title": c.get("title", ""), "suggested": ok, "reason": why,
                    "test_type": kind, "test_type_reason": kind_why, "kinds": sorted(case_types.COMPATIBLE[kind])})
    return out


def begin(project: str, story_key: str, user: str, wait: bool = False, case_ids: list[str] | None = None,
          target_id: str = "") -> tuple[str, int]:
    """Start automating the chosen cases (or the next batch). Raises LibraryError when there is nothing to do or a run is already open."""
    running = active_run(project, story_key)
    if running:
        raise library.LibraryError(f"automation for {story_key} is already in progress (run {running})", 409)
    target = next((t for t in AutomationEngineer(project).targets() if t["id"] == target_id), None) if target_id else None
    if not target:
        raise library.LibraryError("Choose a detected test type and framework first.", 422)
    todo = candidates(project, story_key)
    if not todo:
        raise library.LibraryError("there is no manual test case to automate: publish test cases for this story first", 409)
    if case_ids is not None:
        chosen = set(case_ids)
        todo = [c for c in todo if c["id"] in chosen]
        if not todo:
            raise library.LibraryError("none of the chosen cases is a manual case of this story", 422)
    todo, left = case_types.split(todo, target["kind"])        # never send a browser-only or manual case to API generation
    if not todo:
        raise library.LibraryError(f"None of the chosen cases can be checked by a {target['kind']} test: "
                                   + "; ".join(f"{x['case_id']}: {x['reason']}" for x in left[:4]), 422)
    ids = [c["id"] for c in todo[:MAX_CASES]]
    return start(WORKFLOW, project, story_key, {"story_key": story_key, "case_ids": ids, "target_id": target_id,
                                                "not_automated": left}, user=user, wait=wait), len(ids)


# --------------------------------------------------------------------------------- nodes
def write_scripts(state: AutomationState) -> dict:
    set_step(state["run_id"], "automation")
    wanted = set(state["case_ids"])
    cases = [{k: c.get(k) for k in ("id", "title", "preconditions", "steps", "expected", "priority", "module", "technique", "data_ref")}
             for c in library.cases(state["project"]) if c["id"] in wanted]
    with session_scope() as s:
        runs = select(WorkflowRun.id).where(WorkflowRun.project == state["project"], WorkflowRun.subject == state["story_key"],
                                            WorkflowRun.workflow == "story_to_tests")
        rows = list(s.scalars(select(TestDataSet).where(TestDataSet.run_id.in_(runs))))
        datasets = [{"ref": d.ref, "description": d.description, "records": d.records} for d in rows]
        keys = list(s.execute(select(TestCase.title, TestCase.data_ref).where(TestCase.run_id.in_(runs))))
    refs = {t: r for t, r in keys if r}
    for c in cases:
        c["data_ref"] = c.get("data_ref") or refs.get(c["title"])
    engineer = AutomationEngineer(state["project"])
    batches = [cases[i:i + CHUNK] for i in range(0, len(cases), CHUNK)]
    tag = f"{state['story_key']}_{state['run_id'][-6:]}"
    files: list[dict] = []
    validations: list[dict] = []
    covers: set[str] = set()
    left: list[dict] = list(state.get("not_automated") or [])
    failed: list[tuple[list[dict], list[dict]]] = []          # (files, validations) of batches that still had problems
    for n, batch in enumerate(batches, 1):
        set_step(state["run_id"], f"automation batch {n} of {len(batches)}")
        ids = {c["id"] for c in batch}

        def leave(reason: str) -> None:
            left.extend({"case_id": c["id"], "title": c.get("title", ""), "type": "", "reason": reason} for c in batch)
        try:
            bundle, vals = engineer.generate(state["story_key"], batch, datasets, state.get("target_id", ""),
                                             file_stem=f"{tag}_{n}" if len(batches) > 1 else tag)
        except Exception as e:  # noqa: BLE001  (one batch must not take the others down)
            leave(f"batch {n} could not be generated ({type(e).__name__}: {str(e)[:160]}); automate these cases again")
            continue
        batch_files = [f.model_dump() for f in bundle.files]
        marked = library.case_markers({f["path"]: f["content"] for f in batch_files})
        if marked != ids and vals and not any("@pytest.mark.case" in i or "Case markers" in i for i in vals[0].get("issues") or []):
            vals[0]["issues"] = list(vals[0].get("issues") or []) + ["Generated test markers must match the selected cases exactly."]
            vals[0]["ok"] = False
        for v in vals:
            v["batch"], v["cases"] = n, sorted(ids & marked)
        if not batch_files or any(not v["ok"] or blocking(v.get("run") or {}) for v in vals):
            failed.append((batch_files, vals))
            issues = "; ".join(i for v in vals for i in v.get("issues") or [])[:220] or "its tests failed when run"
            leave(f"batch {n} still had problems after {vals[0].get('repairs', 0) if vals else 0} repair round(s): {issues}")
            continue
        files += batch_files
        validations += vals
        covers |= ids & marked
    if not files:
        if not failed:
            raise ValueError("No test files were generated: " + "; ".join(x["reason"] for x in left[-3:]))
        for batch_files, vals in failed:          # nothing usable: show the reviewer what went wrong
            files += batch_files
            validations += vals
        left = list(state.get("not_automated") or [])
    with session_scope() as s:
        for f, v in zip(files, validations):
            s.add(Script(run_id=state["run_id"], test_case_keys=v.get("cases") or [], path=f["path"], content=f["content"],
                         status="validated" if v["ok"] else "draft", validation=v))
    return {"cases": cases, "gate_counts": {}, "not_automated": left,
            "scripts": {"files": files, "validations": validations, "covers": sorted(covers), "batches": len(batches)}}


def blocking(run: dict) -> bool:
    """A pre-review run blocks approval only for test mistakes. Failures sorted as a possible product bug, or as needing the
    running app, are for the reviewer to judge: a test that correctly catches a bug must be allowed through."""
    if run.get("status") != "failed":
        return False
    return run.get("blocking", True)


def automation_gate(state: AutomationState) -> dict:
    sc = state["scripts"]
    decision, apr_id = gate(state, "automation", f"Review generated automation for {state['story_key']}",
                            {"files": sc["files"], "validations": sc["validations"], "covers": sc["covers"],
                             "not_automated": state.get("not_automated") or [], "batches": sc.get("batches", 1)},
                            tools=["code.create_branch_with_patch"])
    out: dict[str, Any] = {"gate_counts": bump(state, "automation")}
    if decision.get("approve", True) and decision.get("status", "approved") == "approved":
        if not sc["validations"] or any(not item["ok"] or blocking(item.get("run") or {}) for item in sc["validations"]):
            raise ValueError("Resolve the script validation or isolated test failures before opening a pull request.")
        branch = f"qaforge/{state['story_key'].lower()}-tests-{state['run_id'][-8:]}"
        res = mcp_gateway.call("automation_engineer", "code.create_branch_with_patch",
                               {"branch": branch, "files": [{"path": f["path"], "content": f["content"]} for f in sc["files"]],
                                "message": f"QAForge: automation for {state['story_key']} ({len(sc['covers'])} cases)"},
                               approval_id=apr_id)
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
    return publish_pr(state, "automation_engineer", a["branch"], a["files"],
                      f"QAForge: automated tests for {state['story_key']}", body,
                      f"Push branch and open pull request for {state['story_key']}")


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
