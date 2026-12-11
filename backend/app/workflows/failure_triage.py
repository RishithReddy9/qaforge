"""Workflow 2 (PDF 8.2): CI failure → evidence → classification → action.

product_bug → duplicate check + bug draft → human gate → filed in Jira
flaky       → human gate → quarantine (a commit) + a notice in the web app
script_locator → Self-Healing proposal → human gate → branch + patch
environment / test_data → a notice in the web app + re-run
Low confidence (< TRIAGE_CONFIDENCE_THRESHOLD) → human chooses the category first."""
from __future__ import annotations

from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from sqlalchemy import select

from app.agents.ops_agents import BugReporter, CannotHeal, FailureTriage, SelfHealing
from app.core.config import settings
from app.core.observability import audit
from app.core.redaction import clean
from app.db.base import utcnow
from app.db.models import Defect, Failure, QuarantinedTest, Script
from app.db.session import session_scope
from app.mcp_client.gateway import mcp_gateway
from app.memory.service import add_episode
from app.rag.graph import link
from app.rag.ingest import module_of_test
from app.services import actions, notices
from app.workflows.publish import publish_pr
from app.workflows.engine import approved, bump, gate, register, save_result, set_step
from app.workspaces.context import repo_setting


class TriageState(TypedDict, total=False):
    run_id: str
    project: str
    ci_run_id: str
    test: str
    gate_counts: dict
    failure_id: str
    evidence: dict
    triage: dict
    category: str
    bug: dict
    heal: dict
    heal_branch: dict
    pull_request: dict
    outcome: str
    summary: dict


def collect(state: TriageState) -> dict:
    set_step(state["run_id"], "collect_evidence")
    ev = FailureTriage(state["project"]).collect(state["ci_run_id"], state["test"])
    with session_scope() as s:
        f = s.scalar(select(Failure).where(Failure.ci_run_id == state["ci_run_id"], Failure.test_name == state["test"]))
        if f is None:
            f = Failure(project=state["project"], ci_run_id=state["ci_run_id"], test_name=state["test"])
            s.add(f)
        f.workflow_run_id, f.status = state["run_id"], "collecting"
        f.evidence = clean({k: ev[k] for k in ev if k not in ("diff",)})          # CI logs can hold secrets
        s.flush()
        fid = f.id
    return {"evidence": ev, "failure_id": fid, "gate_counts": {}}


def classify(state: TriageState) -> dict:
    set_step(state["run_id"], "classify")
    res = FailureTriage(state["project"]).classify(state["evidence"])
    with session_scope() as s:
        f = s.get(Failure, state["failure_id"])
        f.category, f.confidence, f.explanation = res.category, res.confidence, res.explanation
        f.status = "triaged" if res.confidence >= settings.triage_confidence_threshold else "needs_human"
    return {"triage": res.model_dump(), "category": res.category}


def confidence_gate(state: TriageState) -> dict:
    t = state["triage"]
    if t["confidence"] >= settings.triage_confidence_threshold:
        return {}
    decision, _ = gate(state, "low_confidence", f"Why did {state['test']} fail? QAForge is only {round(t['confidence'] * 100)}% sure",
                       {"test": state["test"], "ci_run_id": state["ci_run_id"], "triage": t,
                        "evidence": {k: state["evidence"].get(k) for k in ("error", "log_tail", "history", "changed_files")}})
    cat = decision.get("category") or t["category"]
    with session_scope() as s:
        f = s.get(Failure, state["failure_id"])
        f.category, f.status = cat, "triaged"
    return {"category": cat, "gate_counts": bump(state, "low_confidence")}


def route(state: TriageState) -> str:
    return {"product_bug": "draft_bug", "flaky": "quarantine", "script_locator": "heal"}.get(state["category"], "notify_env")


def draft_bug(state: TriageState) -> dict:
    set_step(state["run_id"], "draft_bug")
    reporter = BugReporter(state["project"])
    hits = reporter.retrieve(state["test"].replace("_", " ").replace("test ", ""), scopes=["story"], k=1).hits
    req = hits[0].source_id if hits else None
    rep = reporter.draft(state["evidence"], state["triage"], req)
    with session_scope() as s:
        d = Defect(project=state["project"], title=rep.title, severity=rep.severity, status="draft", body=rep.model_dump(),
                   duplicate_of=rep.duplicate_of, failure_id=state["failure_id"], requirement_key=req, source="ai")
        s.add(d)
        s.flush()
        did = d.id
    return {"bug": {**rep.model_dump(), "defect_id": did}}


def _failed(state: TriageState, message: str) -> None:
    """Record that an action did not happen, and fail the run so no screen can show it as done."""
    with session_scope() as s:
        f = s.get(Failure, state["failure_id"])
        f.status, f.action = "failed", message[:200]
    raise actions.ActionFailed(message)


def _bug_issue(payload: dict, decision: dict) -> dict:
    """The Jira issue a person approved: the draft they were shown, with their edits."""
    bug = {**payload["bug"], **(decision.get("edits") or {})}
    desc = (f"{bug['summary']}\n\nSteps to reproduce:\n" + "\n".join(f"{i}. {x}" for i, x in enumerate(bug['steps_to_reproduce'], 1))
            + f"\n\nExpected: {bug['expected']}\nActual: {bug['actual']}\nEnvironment: {bug.get('environment', '')}\n"
            f"Evidence: {', '.join(bug.get('evidence', []))}\nSuspected area: {bug.get('suspected_area', '')}\n"
            f"{bug.get('duplicate_reason', '')}\n\n(Drafted by QAForge Bug Reporter, approved by {decision.get('decided_by')})")
    return {"summary": bug["title"], "description": desc, "type": "Bug", "priority": bug["severity"],
            "module": payload.get("module", ""), "labels": ["qaforge", "ci-failure"]}


def bug_gate(state: TriageState) -> dict:
    payload = {"bug": state["bug"], "test": state["test"], "triage": state["triage"],
               "module": module_of_test(state["project"], state["test"])}
    decision, apr_id = gate(state, "bug", f"File bug: {state['bug']['title']}", payload, tools=["jira.create_issue"],
                            writes=lambda p, d: [("jira.create_issue", _bug_issue(p, d))])
    out = {"gate_counts": bump(state, "bug")}
    if approved(decision):
        bug = {**state["bug"], **(decision.get("edits") or {})}
        res, error = actions.attempt("bug_reporter", "jira.create_issue", _bug_issue(payload, decision), approval_id=apr_id)
        if error or not res.get("key"):
            _failed(state, f"Jira did not create the bug: {error or 'no issue key came back'}")
        with session_scope() as s:
            d = s.get(Defect, bug["defect_id"])
            d.external_id, d.status, d.title, d.body = res.get("key"), "filed", bug["title"], bug
            f = s.get(Failure, state["failure_id"])
            f.status, f.action = "actioned", f"Filed {res.get('key')}"
        if bug.get("related_requirement"):
            link(state["project"], "defect", res.get("key", ""), "affects", "requirement", bug["related_requirement"])
        link(state["project"], "failure", state["failure_id"], "reported_as", "defect", res.get("key", ""))
        import re as _re
        if (m := _re.search(r"REGRESSION of (BUG-\d+)", bug.get("duplicate_reason", ""))):
            link(state["project"], "defect", res.get("key", ""), "regression_of", "defect", m.group(1))
        out["outcome"] = f"Bug {res.get('key')} filed"
    else:
        with session_scope() as s:
            s.get(Defect, bug["defect_id"]).status = "rejected"
            f = s.get(Failure, state["failure_id"])
            f.status, f.action = "actioned", "Bug draft rejected by reviewer"
        out["outcome"] = "Bug draft rejected"
    return out


def _quarantine_args(payload: dict) -> dict:
    return {"test": payload["test"], "reason": payload["reason"]}


def quarantine(state: TriageState) -> dict:
    set_step(state["run_id"], "quarantine")
    hist = state["evidence"].get("history", [])
    flips = sum(1 for a, b in zip(hist, hist[1:]) if a != b)
    score = round(flips / max(1, len(hist) - 1), 2)
    payload = {"test": state["test"], "reason": state["triage"]["explanation"], "history": hist, "flakiness": score,
               "file": "quarantine.json", "branch": repo_setting("github_branch", "main", key=state["project"]),
               "repo": repo_setting("github_repo", key=state["project"])}
    decision, apr_id = gate(state, "quarantine", f"Skip unreliable test {state['test']}", payload, tools=["ci.quarantine_test"],
                            writes=lambda p, d: [("ci.quarantine_test", _quarantine_args(p))])
    counts = {"gate_counts": bump(state, "quarantine")}
    if not approved(decision):
        with session_scope() as s:
            f = s.get(Failure, state["failure_id"])
            f.status, f.action = "actioned", "Quarantine rejected by reviewer"
        return {**counts, "outcome": "Quarantine rejected: the test keeps running"}
    _, error = actions.attempt("failure_triage", "ci.quarantine_test", _quarantine_args(payload), approval_id=apr_id)
    if error:
        notices.add(state["project"], "flaky test", f"Could not quarantine flaky test {state['test']}", error, state["run_id"])
        _failed(state, f"Quarantine failed: {error}")
    with session_scope() as s:
        q = s.get(QuarantinedTest, state["test"]) or QuarantinedTest(test_name=state["test"])
        q.reason, q.flakiness_score, q.since = state["triage"]["explanation"], score, utcnow()
        s.merge(q)
        f = s.get(Failure, state["failure_id"])
        f.status, f.action = "actioned", f"Quarantined (flakiness {score})"
    notices.add(state["project"], "flaky test", f"Quarantined flaky test {state['test']}",
                f"Flakiness {score}. Recent results: {', '.join(map(str, hist))}.\n{state['triage']['explanation']}", state["run_id"])
    return {**counts, "outcome": f"Quarantined {state['test']}"}


def heal(state: TriageState) -> dict:
    set_step(state["run_id"], "self_heal")
    try:
        prop, patch = SelfHealing(state["project"]).propose(state["evidence"])
    except CannotHeal as e:
        with session_scope() as s:
            f = s.get(Failure, state["failure_id"])
            f.status, f.action = "needs_person", str(e)[:200]
        return {"heal": {"proposal": None, "patch": None}, "outcome": str(e)}
    return {"heal": {"proposal": prop.model_dump(), "patch": patch}}


def _fix_branch(payload: dict) -> dict:
    """The branch a person approved: this file, with exactly this content."""
    p, patch = payload["proposal"], payload["patch"]
    return {"branch": f"qaforge/heal-{payload['test'].replace('_', '-')}"[:80],
            "files": [{"path": patch["path"], "content": patch["content"]}],
            "message": f"QAForge self-heal: {p['old_locator']} -> {p['new_locator']}"}


def heal_gate(state: TriageState) -> dict:
    h = state["heal"]
    if not h.get("patch"):
        return {"outcome": state.get("outcome") or "No safe patch could be produced; routed to a human"}
    payload = {"proposal": h["proposal"], "patch": h["patch"], "test": state["test"]}
    decision, apr_id = gate(state, "heal", f"Self-healing fix for {state['test']}", payload, tools=["code.create_branch_with_patch"],
                            writes=lambda p, d: [("code.create_branch_with_patch", _fix_branch(p))])
    out = {"gate_counts": bump(state, "heal")}
    if approved(decision):
        branch = _fix_branch(payload)["branch"]
        res = mcp_gateway.call("self_healing", "code.create_branch_with_patch", _fix_branch(payload), approval_id=apr_id)
        with session_scope() as s:
            s.add(Script(run_id=state["run_id"], path=h["patch"]["path"], content=h["patch"]["content"], branch=branch,
                         status="proposed", validation=h["patch"]["checks"], last_healed_at=utcnow()))
            f = s.get(Failure, state["failure_id"])
            f.status, f.action = "actioned", f"Fix proposed on branch {branch}"
        from app.db.models import TeamMemory
        with session_scope() as s:
            s.add(TeamMemory(project=state["project"], kind="fix_pattern",
                             content=f"Locator '{h['proposal']['old_locator']}' was replaced by '{h['proposal']['new_locator']}' "
                                     f"(prefer data-testid locators).", source=f"heal:{state['run_id']}"))
        out["outcome"] = f"Fix proposed on branch {branch} ({res.get('commit')})"
        if res.get("ok"):
            out["heal_branch"] = {"branch": branch, "path": h["patch"]["path"]}
    else:
        out["outcome"] = "Self-healing fix rejected"
    return out


def publish_heal(state: TriageState) -> dict:
    """Second gate for a self-healing fix: push the branch and open a pull request (only when GitHub is configured)."""
    hb, h = state.get("heal_branch") or {}, state.get("heal") or {}
    if not hb:
        return {}
    p = h["proposal"]
    body = (f"QAForge self-healing fix for `{state['test']}`.\n\nLocator `{p['old_locator']}` -> `{p['new_locator']}` "
            f"({p['strategy']}, confidence {round(p['confidence'] * 100)}%).\n\n{p['rationale']}\n\nFile: `{hb['path']}`")
    out = publish_pr(state, "self_healing", hb["branch"], [hb["path"]], f"QAForge self-heal: {state['test']}", body,
                     f"Push fix branch and open pull request for {state['test']}")
    pr = out.get("pull_request") or {}
    if pr.get("pr_url"):
        out["outcome"] = f"{state.get('outcome', '')}; PR #{pr['pr_number']} opened"
    return out


def notify_env(state: TriageState) -> dict:
    set_step(state["run_id"], "notify_team")
    kind = "test data" if state["category"] == "test_data" else "environment"
    res, error = actions.attempt("failure_triage", "ci.rerun_job",
                                 {"run_id": state["ci_run_id"], "reason": f"{kind} problem", "tests": [state["test"]]})
    rerun = f"The re-run could not be started: {error}" if error else (res.get("detail") or "A re-run was started.")
    notices.add(state["project"], kind, f"{kind.capitalize()} problem: {state['test']} failed",
                f"Run {state['ci_run_id']}. {rerun}\n{state['triage']['explanation']}", state["run_id"])
    if error:
        _failed(state, rerun)
    with session_scope() as s:
        f = s.get(Failure, state["failure_id"])
        f.status, f.action = "actioned", f"Team notified. {rerun}"[:200]
    return {"outcome": f"Team notified. {rerun}"}


def finish(state: TriageState) -> dict:
    summary = {"test": state["test"], "category": state["category"], "confidence": state["triage"]["confidence"],
               "outcome": state.get("outcome", "")}
    add_episode(state["project"], "failure_triage", state["test"], f"{state['test']}: {state['category']} → {summary['outcome']}", summary)
    save_result(state["run_id"], summary=summary)
    audit("failure_triage", "triage_done", state["test"], summary)
    return {"summary": summary}


@register("failure_triage")
def build() -> StateGraph:
    g = StateGraph(TriageState)
    for n, fn in [("collect", collect), ("classify", classify), ("confidence_gate", confidence_gate),
                  ("draft_bug", draft_bug), ("bug_gate", bug_gate), ("quarantine", quarantine), ("heal", heal),
                  ("heal_gate", heal_gate), ("publish_heal", publish_heal), ("notify_env", notify_env), ("finish", finish)]:
        g.add_node(n, fn)
    g.add_edge(START, "collect")
    g.add_edge("collect", "classify")
    g.add_edge("classify", "confidence_gate")
    g.add_conditional_edges("confidence_gate", route, {"draft_bug": "draft_bug", "quarantine": "quarantine",
                                                       "heal": "heal", "notify_env": "notify_env"})
    g.add_edge("draft_bug", "bug_gate")
    g.add_edge("heal", "heal_gate")
    g.add_edge("heal_gate", "publish_heal")
    for n in ("bug_gate", "quarantine", "publish_heal", "notify_env"):
        g.add_edge(n, "finish")
    g.add_edge("finish", END)
    return g
