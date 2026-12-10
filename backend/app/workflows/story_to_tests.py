"""Workflow 1 (PDF 8.1): story → analysed requirement → test conditions → test cases + test data (parallel) →
critic reflection loop → tester review → publish to TestRail → learn → optional automation.

Human gates: (1) clarify the story, (2) review the cases, (3) review generated automation."""
from __future__ import annotations

from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from sqlalchemy import select

from app.agents import clarification
from app.agents.design_agents import Critic, RequirementsAnalyst, TestDataAgent, TestDesigner, similarity
from app.agents.ops_agents import AutomationEngineer
from app.agents.schemas import RunPlan
from app.core.observability import audit
from app.db.models import Feedback, Requirement, Script, TestCase, TestCondition, TestDataSet
from app.db.session import session_scope
from app.llm.gateway import gateway
from app.mcp_client.gateway import mcp_gateway
from app.memory.service import add_episode, learn_from_feedback
from app.rag.graph import link
from app.workflows.publish import publish_pr
from app.workflows.engine import bump, gate, register, save_result, set_step

MAX_CRITIC_LOOPS = 2


class StoryState(TypedDict, total=False):
    run_id: str
    project: str
    story_key: str
    automate: bool
    gate_counts: dict
    plan: dict
    ctx: dict
    existing: list
    analysis: dict
    answers: list
    conditions: list
    cases: list
    datasets: list
    critique: dict
    loop: int
    more_requests: list
    review: dict
    review_approval: str
    published: list
    scripts: dict
    automation: dict
    pull_request: dict
    summary: dict
    outcome: str


# --------------------------------------------------------------------------------- nodes
def plan(state: StoryState) -> dict:
    set_step(state["run_id"], "plan")
    res = gateway.complete(tier="fast", agent="orchestrator", schema=RunPlan,
                           inputs={"goal": f"Prepare QA for {state['story_key']}"},
                           messages=[{"role": "system", "content": "You are the QAForge orchestrator. Plan the steps to "
                                      "prepare QA for a story using these agents: requirements_analyst, test_designer, "
                                      "test_data, critic, human_gate, orchestrator(publish). Writes need a human gate first."},
                                     {"role": "user", "content": f"Goal: prepare reviewed test cases for {state['story_key']}"}])
    return {"plan": res.data.model_dump() if res.data else {}, "loop": 0, "gate_counts": {}}


def gather(state: StoryState) -> dict:
    set_step(state["run_id"], "gather_context")
    analyst = RequirementsAnalyst(state["project"])
    ctx = analyst.gather_context(state["story_key"])
    designer = TestDesigner(state["project"])
    module = ctx["story"].get("module", "")
    existing = designer.tool("testrail.search_cases", {"module": module, "limit": 200}).get("cases", [])
    return {"ctx": ctx, "existing": existing}


def analyse(state: StoryState) -> dict:
    set_step(state["run_id"], "analyse")
    analyst = RequirementsAnalyst(state["project"])
    report = analyst.analyse(state["ctx"], state.get("answers") or [])
    # context-first: look the questions up, cap what is asked, turn the rest into labelled assumptions
    plan = analyst.clarify(state["ctx"], report, state.get("answers") or [])
    analysis = report.model_dump()
    analysis["raw_questions"] = analysis["questions"]
    analysis["questions"] = plan["questions"]
    analysis["assumptions"] = plan["assumptions"]
    analysis["question_stats"] = plan["stats"]
    clarification.save_assumptions(state["project"], state["story_key"], state["run_id"], plan["assumptions"])
    with session_scope() as s:
        r = s.scalar(select(Requirement).where(Requirement.external_id == state["story_key"]))
        if r:
            r.ambiguity_score = report.ambiguity_score
            r.testability = {a.ac_id: a.score for a in report.acceptance_criteria}
    open_assumptions = [a for a in plan["assumptions"] if a["status"] == "open"]
    if plan["questions"] or report.mismatches or open_assumptions:
        st = plan["stats"]
        lines = [f"QAForge analysis of {state['story_key']} (ambiguity {report.ambiguity_score:.2f}). "
                 f"{st['raised']} questions considered, {st['asked']} need the PO; "
                 f"{st['from_context'] + st['from_decisions'] + st['from_knowledge_base']} answered from project context, "
                 f"earlier decisions or documents; {st['demoted']} assumed."]
        if plan["questions"]:
            lines.append("Questions for the PO:")
            lines += [f"{q['id']}. {q['question']}" for q in plan["questions"]]
        if open_assumptions:
            lines.append("Assumptions QAForge will test against unless you correct them (reply with the id):")
            lines += [f"{a['id']}. {a['statement']}" for a in open_assumptions]
        lines += [f"Mismatch: {m.description} — story: {m.story_says}; code: {m.code_says} ({m.code_ref})" for m in report.mismatches]
        mcp_gateway.call("orchestrator", "jira.add_comment", {"key": state["story_key"], "body": "\n".join(lines)})
    return {"analysis": analysis}


def clarify_gate(state: StoryState) -> dict:
    a = state["analysis"]
    if not a.get("questions") and not a.get("mismatches"):
        return {"answers": state.get("answers") or []}
    decision, apr_id = gate(state, "clarify", f"Clarify {state['story_key']}: {len(a['questions'])} question(s)",
                            {"story_key": state["story_key"], "questions": a["questions"], "mismatches": a["mismatches"],
                             "assumptions": a.get("assumptions", []), "question_stats": a.get("question_stats", {}),
                             "ambiguity_score": a["ambiguity_score"], "injection_warnings": a.get("injection_warnings", [])})
    given = decision.get("answers", [])
    qmap = {q["id"]: q for q in a["questions"]}
    assumptions = [dict(x) for x in a.get("assumptions", [])]
    # answers whose id is an assumption id (A-n) correct that assumption instead of answering a question
    for x in [x for x in given if str(x.get("id", "")).startswith("A-")]:
        for asm in assumptions:
            if asm["id"] == x["id"] and x.get("answer"):
                asm.update(statement=x["answer"], status="corrected", source="po_correction", kind="decision")
                clarification.remember_decision(state["project"], asm["question"], x["answer"], f"po:{state['story_key']}")
    answers = [x for x in given if not str(x.get("id", "")).startswith("A-")]
    answered = {x.get("id") for x in answers if x.get("answer")}
    if decision.get("proceed_with_assumptions"):
        for q in a["questions"]:
            if q["id"] not in answered:      # unanswered question → labelled assumption, never a silent guess
                assumptions.append({"id": f"A-{sum(1 for x in assumptions if x['id'].startswith('A-')) + 1}", "question": q["question"], "why": q.get("why", ""),
                                    "statement": q.get("assumed_answer") or "Not specified. Tests assume the conventional "
                                    "behaviour and are flagged for PO confirmation.", "source": "ai_default",
                                    "kind": "assumed", "status": "open", "related_ac": q.get("related_ac")})
    answers = [{**x, "question": x.get("question") or qmap.get(x.get("id"), {}).get("question", "")}
               for x in answers if x.get("answer")]
    for x in answers:                         # remember: the same question is never asked again on any story
        clarification.remember_decision(state["project"], x["question"], x["answer"], f"po:{state['story_key']}")
    analysis = {**a, "assumptions": assumptions}
    clarification.save_assumptions(state["project"], state["story_key"], state["run_id"], assumptions)
    with session_scope() as s:
        r = s.scalar(select(Requirement).where(Requirement.external_id == state["story_key"]))
        if r:
            r.clarifications = answers
    return {"answers": answers, "analysis": analysis, "gate_counts": bump(state, "clarify")}


def conditions(state: StoryState) -> dict:
    set_step(state["run_id"], "conditions")
    res = TestDesigner(state["project"]).conditions(state["ctx"], state["analysis"], state.get("answers") or [])
    conds = [c.model_dump() for c in res.conditions]
    with session_scope() as s:
        req = s.scalar(select(Requirement).where(Requirement.external_id == state["story_key"]))
        for c in conds:
            s.add(TestCondition(run_id=state["run_id"], requirement_id=req.id if req else state["story_key"], code=c["id"],
                                name=c["name"], type=c["type"], source=c["source"], risk=c["risk"], rationale=c.get("rationale", "")))
    return {"conditions": conds}


def design_cases(state: StoryState) -> dict:
    loop = state.get("loop", 0)
    revision = bool(state.get("critique")) and state["critique"].get("verdict") == "revise"
    more = state.get("more_requests") or []
    set_step(state["run_id"], "design_cases" + (f" (revision {loop})" if revision else ""))
    feedback = state["critique"].get("feedback", "") if revision else ""
    res = TestDesigner(state["project"]).cases(state["ctx"], state["conditions"], state.get("answers") or [],
                                               state.get("existing") or [], feedback=feedback, revision=revision,
                                               more_requests=more, analysis=state.get("analysis"))
    cases = [c.model_dump() for c in res.cases]
    for c in cases:
        c["covers"] = list(dict.fromkeys(c["covers"]))
    if revision:  # merge step: drop new cases that duplicate a case already in the suite (link, don't duplicate)
        import re as _re
        dup_titles = [m.group(1) for d in state["critique"].get("duplicates", [])
                      if (m := _re.search(r"\('(.+)'\)\s*$", d))]
        cases = [c for c in cases if not any(similarity(c["title"], t) >= 0.5 for t in dup_titles)]
    return {"cases": cases, "more_requests": []}


def make_data(state: StoryState) -> dict:
    set_step(state["run_id"], "test_data")
    res = TestDataAgent(state["project"]).build(state["ctx"], [])
    return {"datasets": [d.model_dump() for d in res.datasets]}


def critic(state: StoryState) -> dict:
    loop = state.get("loop", 0)
    set_step(state["run_id"], f"critic (loop {loop + 1})")
    ctx = state["ctx"]
    known = {ctx["story"]["key"], *(a["id"] for a in ctx["story"]["acceptance_criteria"]),
             *(h["source_id"] for h in ctx["related"]), *(h["source_id"].split("::")[0] for h in ctx["code"]),
             *(x.get("id", "") for x in state.get("answers") or []), "PO answer", "API spec", "tester request", "project_context", "assumption",
             *(x["id"] for x in state["analysis"].get("assumptions", [])),
             *(x["source"].split(":")[-1] for x in state["analysis"].get("assumptions", []))}
    known |= {f"{ctx['story']['key']} {a['id']}" for a in ctx["story"]["acceptance_criteria"]}
    rep = Critic(state["project"]).review(ctx["story"], state["conditions"], state["cases"], state.get("existing") or [],
                                          known, loop, MAX_CRITIC_LOOPS)
    return {"critique": rep.model_dump(), "loop": loop + 1}


def after_critic(state: StoryState) -> str:
    return "design_cases" if state["critique"]["verdict"] == "revise" else "save_drafts"


def save_drafts(state: StoryState) -> dict:
    set_step(state["run_id"], "save_drafts")
    ds_by_ref = {d["ref"]: d for d in state.get("datasets") or []}
    for c in state["cases"]:
        if c.get("data_ref") in ds_by_ref and c["id"] not in ds_by_ref[c["data_ref"]]["for_cases"]:
            ds_by_ref[c["data_ref"]]["for_cases"].append(c["id"])
    flagged = set()
    for item in state["critique"].get("duplicates", []) + state["critique"].get("ungrounded", []):
        flagged.add(item.split(" ")[0])
    with session_scope() as s:
        req = s.scalar(select(Requirement).where(Requirement.external_id == state["story_key"]))
        old = s.scalars(select(TestCase).where(TestCase.run_id == state["run_id"], TestCase.status == "draft")).all()
        for o in old:
            s.delete(o)
        existing_keys = {t.case_key for t in s.scalars(select(TestCase).where(TestCase.run_id == state["run_id"]))}
        for c in state["cases"]:
            if c["id"] in existing_keys:
                continue
            s.add(TestCase(project=state["project"], requirement_id=req.id if req else None, run_id=state["run_id"],
                           case_key=c["id"], module=state["ctx"]["story"].get("module", ""), title=c["title"],
                           preconditions=c["preconditions"], steps=c["steps"], expected=c["expected"],
                           priority=c["priority"], technique=c["technique"], covers=c["covers"], data_ref=c.get("data_ref"),
                           sources=c["sources"], confidence=c["confidence"], assumptions=c.get("assumptions", []),
                           review_note="Flagged by critic" if c["id"] in flagged else ""))
        for d in state.get("datasets") or []:
            if not s.scalar(select(TestDataSet.id).where(TestDataSet.run_id == state["run_id"], TestDataSet.ref == d["ref"])):
                s.add(TestDataSet(run_id=state["run_id"], ref=d["ref"], description=d["description"], records=d["records"]))
    return {"datasets": list(ds_by_ref.values())}


def review_gate(state: StoryState) -> dict:
    crit = state["critique"]
    decision, apr_id = gate(state, "review", f"Review {len(state['cases'])} test cases for {state['story_key']}",
                            {"story_key": state["story_key"], "case_keys": [c["id"] for c in state["cases"]],
                             "critique": crit, "conditions": state["conditions"]},
                            tools=["testrail.add_cases", "jira.add_comment"])
    return {"review": decision, "review_approval": apr_id, "more_requests": decision.get("more", []),
            "automate": bool(decision.get("automate", state.get("automate"))), "gate_counts": bump(state, "review")}


def after_review(state: StoryState) -> str:
    if state.get("more_requests"):
        return "design_cases"
    return "apply_review"


def apply_review(state: StoryState) -> dict:
    set_step(state["run_id"], "apply_review")
    decisions = {d["case_key"]: d for d in (state.get("review") or {}).get("decisions", [])}
    default = (state.get("review") or {}).get("default", "approve")
    user = (state.get("review") or {}).get("decided_by", "tester")
    approved = []
    with session_scope() as s:
        for tc in s.scalars(select(TestCase).where(TestCase.run_id == state["run_id"])):
            d = decisions.get(tc.case_key, {"decision": default})
            kind = d.get("decision", default)
            if kind == "reject":
                tc.status, tc.review_note = "rejected", d.get("reason", "")
                s.add(Feedback(run_id=state["run_id"], target_type="test_case", target_id=tc.case_key, decision="rejected",
                               reason=d.get("reason", ""), user=user))
                continue
            if kind == "edit":
                edits = d.get("edits") or {}
                diff = {}
                for field in ("title", "steps", "expected", "priority", "preconditions"):
                    if field in edits and edits[field] != getattr(tc, field):
                        diff[field] = {"before": getattr(tc, field), "after": edits[field]}
                        setattr(tc, field, edits[field])
                tc.status = "edited"
                s.add(Feedback(run_id=state["run_id"], target_type="test_case", target_id=tc.case_key, decision="edited",
                               reason=d.get("reason", ""), edit_diff=diff, user=user))
            else:
                tc.status = "approved"
                s.add(Feedback(run_id=state["run_id"], target_type="test_case", target_id=tc.case_key, decision="approved", user=user))
            tc.approved_by = user
            approved.append({"case_key": tc.case_key, "title": tc.title, "steps": tc.steps, "expected": tc.expected,
                             "priority": tc.priority, "module": tc.module, "preconditions": tc.preconditions,
                             "technique": tc.technique, "covers": tc.covers})
    return {"published": approved}


def publish(state: StoryState) -> dict:
    set_step(state["run_id"], "publish")
    approved = state.get("published") or []
    created = []
    if approved:
        res = mcp_gateway.call("orchestrator", "testrail.add_cases",
                               {"cases": [{**c, "key": c["case_key"]} for c in approved], "refs": state["story_key"]},
                               approval_id=state["review_approval"])
        created = res.get("created", [])
        with session_scope() as s:
            by_key = {c["key"]: c["id"] for c in created}
            for tc in s.scalars(select(TestCase).where(TestCase.run_id == state["run_id"])):
                if tc.case_key in by_key:
                    tc.external_id, tc.status = by_key[tc.case_key], "published"
        for c in approved:
            link(state["project"], "requirement", state["story_key"], "tested_by", "test_case", c["case_key"])
            if c.get("module"):
                link(state["project"], "test_case", c["case_key"], "in_module", "module", c["module"])
        covered = sorted({x for c in approved for x in c.get("covers", []) if x.startswith("AC-")})
        mcp_gateway.call("orchestrator", "jira.add_comment", {"key": state["story_key"], "body":
                         f"QAForge: {len(created)} reviewed test cases published to TestRail "
                         f"({', '.join(x['id'] for x in created[:20])}). Acceptance criteria covered: {', '.join(covered)}."})
    return {"published": approved}


def learn(state: StoryState) -> dict:
    set_step(state["run_id"], "learn")
    lessons = learn_from_feedback(state["project"], state["run_id"])
    with session_scope() as s:
        rows = s.scalars(select(TestCase).where(TestCase.run_id == state["run_id"])).all()
        counts: dict[str, int] = {}
        for r in rows:
            counts[r.status] = counts.get(r.status, 0) + 1
    total = sum(counts.values()) or 1
    accepted = counts.get("published", 0) + counts.get("approved", 0) + counts.get("edited", 0)
    summary = {"generated": total, "status_counts": counts, "acceptance_rate": round(accepted / total, 2),
               "conditions": len(state["conditions"]), "critic_loops": state.get("loop", 0),
               "critic_score": state["critique"].get("score"), "lessons_learned": lessons,
               "questions": len(state["analysis"].get("questions", [])),
               "question_stats": state["analysis"].get("question_stats", {}),
               "assumptions": len([x for x in state["analysis"].get("assumptions", []) if x["status"] != "resolved"]),
               "mismatches": len(state["analysis"].get("mismatches", []))}
    add_episode(state["project"], "story_to_tests", state["story_key"],
                f"{state['story_key']}: {total} cases generated, {accepted} accepted, {state.get('loop', 0)} critic loops. "
                f"Lessons: {'; '.join(lessons) or 'none'}", summary)
    save_result(state["run_id"], summary=summary)
    return {"summary": summary}


def after_learn(state: StoryState) -> str:
    return "automate" if state.get("automate") and state.get("published") else END


def automate(state: StoryState) -> dict:
    set_step(state["run_id"], "automation")
    eng = AutomationEngineer(state["project"])
    cases = [{"id": c["case_key"], **c} for c in state["published"]]
    bundle, validations = eng.generate(state["story_key"], cases)
    files = [f.model_dump() for f in bundle.files]
    with session_scope() as s:
        for f, v in zip(files, validations):
            s.add(Script(run_id=state["run_id"], test_case_keys=bundle.covers_cases, path=f["path"], content=f["content"],
                         status="validated" if v["ok"] else "draft", validation=v))
    return {"scripts": {"files": files, "validations": validations, "covers": bundle.covers_cases}}


def automation_gate(state: StoryState) -> dict:
    sc = state["scripts"]
    decision, apr_id = gate(state, "automation", f"Review generated automation for {state['story_key']}",
                            {"files": sc["files"], "validations": sc["validations"], "covers": sc["covers"]},
                            tools=["code.create_branch_with_patch"])
    out: dict[str, Any] = {"gate_counts": bump(state, "automation")}
    if decision.get("approve", True) and decision.get("status", "approved") == "approved":
        branch = f"qaforge/{state['story_key'].lower()}-tests"
        res = mcp_gateway.call("automation_engineer", "code.create_branch_with_patch",
                               {"branch": branch, "files": [{"path": f["path"], "content": f["content"]} for f in sc["files"]],
                                "message": f"QAForge: automation for {state['story_key']} ({len(sc['covers'])} cases)"},
                               approval_id=apr_id)
        with session_scope() as s:
            for scr in s.scalars(select(Script).where(Script.run_id == state["run_id"])):
                scr.branch, scr.status = branch, "proposed" if res.get("ok") else scr.status
        save_result(state["run_id"], automation={"branch": branch, "result": {k: res.get(k) for k in ("ok", "commit", "patch_file", "error")}})
        audit("automation_engineer", "branch_proposed", branch, {"commit": res.get("commit")})
        out["automation"] = {"ok": bool(res.get("ok")), "branch": branch, "files": [f["path"] for f in sc["files"]],
                             "covers": len(sc["covers"]), "error": res.get("error")}
    else:
        with session_scope() as s:
            for scr in s.scalars(select(Script).where(Script.run_id == state["run_id"])):
                scr.status = "rejected"
    return out


def publish_gate(state: StoryState) -> dict:
    """Second gate: push the approved branch to GitHub and open a pull request (only when GitHub is configured)."""
    a = state.get("automation") or {}
    if not a.get("ok"):
        err = ((state.get("automation") or {}).get("error")) or "the branch with the generated tests could not be created"
        save_result(state["run_id"], pull_request={"status": "skipped", "branch": a.get("branch", ""),
                                                   "detail": f"No pull request was attempted because the automation branch was not created: {err}"})
        return {}
    body = (f"QAForge generated {a['covers']} automated test(s) for {state['story_key']}.\n\nFiles:\n"
            + "\n".join(f"- `{f}`" for f in a["files"]))
    return publish_pr(state, "automation_engineer", a["branch"], a["files"],
                      f"QAForge: automated tests for {state['story_key']}", body,
                      f"Push branch and open pull request for {state['story_key']}")


@register("story_to_tests")
def build() -> StateGraph:
    g = StateGraph(StoryState)
    for name, fn in [("plan", plan), ("gather", gather), ("analyse", analyse), ("clarify_gate", clarify_gate),
                     ("conditions", conditions), ("design_cases", design_cases), ("make_data", make_data),
                     ("critic", critic), ("save_drafts", save_drafts), ("review_gate", review_gate),
                     ("apply_review", apply_review), ("publish", publish), ("learn", learn),
                     ("automate", automate), ("automation_gate", automation_gate),
                     ("publish_gate", publish_gate)]:
        g.add_node(name, fn)
    g.add_edge(START, "plan")
    g.add_edge("plan", "gather")
    g.add_edge("gather", "analyse")
    g.add_edge("analyse", "clarify_gate")
    g.add_edge("clarify_gate", "conditions")
    g.add_edge("conditions", "design_cases")     # parallel fan-out:
    g.add_edge("conditions", "make_data")        #   cases and data run in the same step
    g.add_edge("design_cases", "critic")
    g.add_edge("make_data", "critic")            # join
    g.add_conditional_edges("critic", after_critic, {"design_cases": "design_cases", "save_drafts": "save_drafts"})
    g.add_edge("save_drafts", "review_gate")
    g.add_conditional_edges("review_gate", after_review, {"design_cases": "design_cases", "apply_review": "apply_review"})
    g.add_edge("apply_review", "publish")
    g.add_edge("publish", "learn")
    g.add_conditional_edges("learn", after_learn, {"automate": "automate", END: END})
    g.add_edge("automate", "automation_gate")
    g.add_edge("automation_gate", "publish_gate")
    g.add_edge("publish_gate", END)
    return g
