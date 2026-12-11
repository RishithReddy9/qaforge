"""A test a person ran by hand failed (W7): draft a bug report from their note, and file it only when approved."""
from __future__ import annotations

from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from app.agents.ops_agents import BugReporter
from app.db.models import Defect
from app.db.session import session_scope
from app.rag.graph import link
from app.services import actions
from app.workflows.engine import approved, bump, gate, register, save_result, set_step
from app.workflows.failure_triage import _bug_issue


class ManualBugState(TypedDict, total=False):
    run_id: str
    project: str
    case: dict            # id, title, steps, expected, module, story_key
    notes: str
    reporter: str
    gate_counts: dict
    bug: dict
    outcome: str


def draft(state: ManualBugState) -> dict:
    set_step(state["run_id"], "draft_bug")
    case = state["case"]
    steps = "\n".join(f"{i}. {x}" for i, x in enumerate(case["steps"], 1))
    evidence = {"test": f"{case['id']} {case['title']}", "ci_run_id": "manual", "error": state["notes"],
                "log_tail": f"Steps the tester followed:\n{steps}\nExpected: {case['expected']}",
                "history": [], "changed_files": [], "commits": [], "diff": ""}
    why = {"category": "product_bug", "confidence": 1.0, "explanation": f"{state['reporter']} ran this by hand and it failed."}
    rep = BugReporter(state["project"]).draft(evidence, why, case.get("story_key") or None)
    with session_scope() as s:
        d = Defect(project=state["project"], title=rep.title, severity=rep.severity, status="draft", body=rep.model_dump(),
                   duplicate_of=rep.duplicate_of, requirement_key=case.get("story_key") or None, source="ai")
        s.add(d)
        s.flush()
        did = d.id
    return {"bug": {**rep.model_dump(), "defect_id": did}, "gate_counts": {}}


def review(state: ManualBugState) -> dict:
    case = state["case"]
    payload = {"bug": state["bug"], "test": f"{case['id']} {case['title']}", "module": case.get("module", ""),
               "story_key": case.get("story_key", ""),
               "triage": {"category": "product_bug", "confidence": 1.0,
                          "explanation": f"{state['reporter']} ran this by hand: {state['notes']}"}}
    decision, apr_id = gate(state, "bug", f"File bug: {state['bug']['title']}", payload, tools=["jira.create_issue"],
                            writes=lambda p, d: [("jira.create_issue", _bug_issue(p, d))])
    bug = {**state["bug"], **(decision.get("edits") or {})}
    if not approved(decision):
        with session_scope() as s:
            s.get(Defect, bug["defect_id"]).status = "rejected"
        outcome = "Bug draft rejected"
    else:
        res, error = actions.attempt("bug_reporter", "jira.create_issue", _bug_issue(payload, decision), approval_id=apr_id)
        if error or not res.get("key"):
            raise actions.ActionFailed(f"Jira did not create the bug: {error or 'no issue key came back'}")
        with session_scope() as s:
            d = s.get(Defect, bug["defect_id"])
            d.external_id, d.status, d.title, d.body = res["key"], "filed", bug["title"], bug
        if case.get("story_key"):
            link(state["project"], "defect", res["key"], "affects", "requirement", case["story_key"])
        outcome = f"Bug {res['key']} filed"
    save_result(state["run_id"], summary={"outcome": outcome})
    return {"outcome": outcome, "gate_counts": bump(state, "bug")}


@register("manual_bug")
def build() -> StateGraph:
    g = StateGraph(ManualBugState)
    g.add_node("draft", draft)
    g.add_node("review", review)
    g.add_edge(START, "draft")
    g.add_edge("draft", "review")
    g.add_edge("review", END)
    return g
