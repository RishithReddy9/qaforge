"""A failed manual test result → bug draft → the normal 'bug' approval → filed in Jira."""
from __future__ import annotations

from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from app.agents.ops_agents import BugReporter
from app.db.models import Defect
from app.db.session import session_scope
from app.mcp_client.gateway import mcp_gateway
from app.rag.graph import link
from app.testing import library
from app.workflows import engine
from app.workflows.engine import bump, gate, register, save_result, set_step

WORKFLOW = "manual_bug"


class ManualBugState(TypedDict, total=False):
    run_id: str
    project: str
    case_id: str
    note: str
    gate_counts: dict
    case: dict
    bug: dict
    outcome: str


def start(project: str, case_id: str, note: str, user: str) -> str:
    return engine.start(WORKFLOW, project, case_id, {"case_id": case_id, "note": note or ""}, user=user)


def draft(state: ManualBugState) -> dict:
    set_step(state["run_id"], "draft_bug")
    case = next((c for c in library.cases(state["project"]) if c["id"] == state["case_id"]), None)
    if case is None:
        raise ValueError(f"Test case {state['case_id']} not found")
    story = (case.get("story") or {}).get("key")
    steps = "\n".join(map(str, case.get("steps") or []))
    evidence = {"test": case["title"], "ci_run_id": "manual", "error": state["note"] or "Manual test failed",
                "log_tail": f"Steps:\n{steps}\nExpected: {case.get('expected', '')}\nTester's note: {state['note']}"}
    triage = {"category": "product_bug", "confidence": 1.0, "explanation": "A tester ran this case by hand and it failed."}
    rep = BugReporter(state["project"]).draft(evidence, triage, story)
    with session_scope() as s:
        d = Defect(project=state["project"], title=rep.title, severity=rep.severity, status="draft", body=rep.model_dump(),
                   duplicate_of=rep.duplicate_of, requirement_key=story, source="ai")
        s.add(d)
        s.flush()
        did = d.id
    return {"case": case, "bug": {**rep.model_dump(), "defect_id": did}, "gate_counts": {}}


def approve(state: ManualBugState) -> dict:
    bug = state["bug"]
    decision, apr_id = gate(state, "bug", f"File bug: {bug['title']}", {"bug": bug, "test": state["case"]["title"]},
                            tools=["jira.create_issue"])
    out: dict = {"gate_counts": bump(state, "bug")}
    if not (decision.get("approve", True) and decision.get("status", "approved") == "approved"):
        with session_scope() as s:
            s.get(Defect, bug["defect_id"]).status = "rejected"
        out["outcome"] = "Bug draft rejected"
    else:
        bug = {**bug, **(decision.get("edits") or {})}
        desc = (f"{bug['summary']}\n\nSteps to reproduce:\n" + "\n".join(f"{i}. {x}" for i, x in enumerate(bug["steps_to_reproduce"], 1))
                + f"\n\nExpected: {bug['expected']}\nActual: {bug['actual']}\n\n(Manual test {state['case_id']}; drafted by "
                f"QAForge, approved by {decision.get('decided_by')})")
        res = mcp_gateway.call("bug_reporter", "jira.create_issue",
                               {"summary": bug["title"], "description": desc, "type": "Bug", "priority": bug["severity"],
                                "module": state["case"].get("module", ""), "labels": ["qaforge", "manual-test"]}, approval_id=apr_id)
        if res.get("error") or not res.get("key"):
            raise RuntimeError(f"Jira did not create the bug: {res.get('error', 'no issue key returned')}")
        with session_scope() as s:
            d = s.get(Defect, bug["defect_id"])
            d.external_id, d.status, d.title, d.body = res["key"], "filed", bug["title"], bug
        link(state["project"], "test_case", state["case_id"], "reported_as", "defect", res["key"])
        out["outcome"] = f"Bug {res['key']} filed"
    save_result(state["run_id"], outcome=out["outcome"])
    return out


@register(WORKFLOW)
def build() -> StateGraph:
    g = StateGraph(ManualBugState)
    g.add_node("draft", draft)
    g.add_node("approve", approve)
    g.add_edge(START, "draft")
    g.add_edge("draft", "approve")
    g.add_edge("approve", END)
    return g
