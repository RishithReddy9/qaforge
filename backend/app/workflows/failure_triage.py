"""Workflow 2 (PDF 8.2): CI failure → evidence → classification → action.

product_bug → duplicate check + bug draft → human gate → filed in Jira
flaky       → human gate → quarantine (commits to the repository) + notice in the web app
script_locator → Self-Healing proposal → human gate → branch + patch
environment / test_data → notice in the web app + re-run (automatic)
Low confidence (< TRIAGE_CONFIDENCE_THRESHOLD) → human chooses the category first."""
from __future__ import annotations

import re
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from sqlalchemy import select

from app.agents.ops_agents import BugReporter, FailureTriage, SelfHealing
from app.core.config import settings
from app.core.observability import audit
from app.db.base import utcnow
from app.db.models import Defect, Failure, QuarantinedTest, Script
from app.db.session import session_scope
from app.evaluation import online
from app.mcp_client.gateway import mcp_gateway
from app.memory.service import add_episode
from app.rag.graph import link
from app.workflows.publish import publish_pr
from app.workflows.engine import bump, gate, register, save_result, set_step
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
    flakiness: float


def collect(state: TriageState) -> dict:
    set_step(state["run_id"], "collect_evidence")
    ev = FailureTriage(state["project"]).collect(state["ci_run_id"], state["test"])
    with session_scope() as s:
        f = s.scalar(select(Failure).where(Failure.ci_run_id == state["ci_run_id"], Failure.test_name == state["test"]))
        if f is None:
            f = Failure(project=state["project"], ci_run_id=state["ci_run_id"], test_name=state["test"])
            s.add(f)
        f.workflow_run_id, f.evidence, f.status = state["run_id"], {k: ev[k] for k in ev if k not in ("diff",)}, "collecting"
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
    decision, _ = gate(state, "low_confidence", f"Low-confidence triage for {state['test']} ({t['confidence']:.2f})",
                       {"test": state["test"], "ci_run_id": state["ci_run_id"], "triage": t,
                        "evidence": {k: state["evidence"].get(k) for k in ("error", "log_tail", "history", "changed_files")}})
    cat = decision.get("category") or t["category"]
    with session_scope() as s:
        f = s.get(Failure, state["failure_id"])
        f.category, f.status = cat, "triaged"
    return {"category": cat, "gate_counts": bump(state, "low_confidence")}


def route(state: TriageState) -> str:
    return {"product_bug": "draft_bug", "flaky": "quarantine", "script_locator": "heal"}.get(state["category"], "notify_env")


def module_of(project: str, test: str) -> str:
    """The failed test's module from the repository's module map ('' when the map does not name it)."""
    from app.rag.ingest import module_map
    name = test.split("::")[-1].split("[")[0]
    for mod, cfg in (module_map(project).get("modules") or {}).items():
        if any(name == t or name == t.split("::")[-1] for t in cfg.get("tests", [])):
            return mod
    return ""


def _notify(project: str, kind: str, text: str, href: str = "") -> None:
    from app.work.notices import notify
    notify(project, kind, text, href=href)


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
    # online eval: a sample of bug drafts is scored by DeepEval in the background
    online.sample_bug(state["project"], state["run_id"], did, {**state["evidence"], "test": state["test"]}, rep.model_dump())
    return {"bug": {**rep.model_dump(), "defect_id": did}}


def bug_gate(state: TriageState) -> dict:
    bug = state["bug"]
    decision, apr_id = gate(state, "bug", f"File bug: {bug['title']}", {"bug": bug, "test": state["test"],
                                                                       "triage": state["triage"]}, tools=["jira.create_issue"])
    out = {"gate_counts": bump(state, "bug")}
    if decision.get("status", "approved") == "approved" and decision.get("approve", True):
        edits = decision.get("edits") or {}
        bug = {**bug, **edits}
        desc = (f"{bug['summary']}\n\nSteps to reproduce:\n" + "\n".join(f"{i}. {x}" for i, x in enumerate(bug['steps_to_reproduce'], 1))
                + f"\n\nExpected: {bug['expected']}\nActual: {bug['actual']}\nEnvironment: {bug.get('environment', '')}\n"
                f"Evidence: {', '.join(bug.get('evidence', []))}\nSuspected area: {bug.get('suspected_area', '')}\n"
                f"{bug.get('duplicate_reason', '')}\n\n(Drafted by QAForge Bug Reporter, approved by {decision.get('decided_by')})")
        res = mcp_gateway.call("bug_reporter", "jira.create_issue",
                               {"summary": bug["title"], "description": desc, "type": "Bug", "priority": bug["severity"],
                                "module": module_of(state["project"], state["test"]), "labels": ["qaforge", "ci-failure"]}, approval_id=apr_id)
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


def quarantine(state: TriageState) -> dict:
    set_step(state["run_id"], "quarantine")
    hist = state["evidence"].get("history", [])
    flips = sum(1 for a, b in zip(hist, hist[1:]) if a != b)
    return {"flakiness": round(flips / max(1, len(hist) - 1), 2)}


def quarantine_gate(state: TriageState) -> dict:
    score, test = state.get("flakiness", 0.0), state["test"]
    branch = repo_setting("github_branch", key=state["project"])
    decision, apr_id = gate(state, "quarantine", f"Quarantine flaky test {test}",
                            {"test": test, "triage": state["triage"], "flakiness": score, "file": "quarantine.json",
                             "branch": branch, "change": f"Adds {test} to quarantine.json on branch {branch}. "
                             "Tests are only skipped if the repository's test setup reads that file."},
                            tools=["ci.quarantine_test"])
    out = {"gate_counts": bump(state, "quarantine")}
    if not (decision.get("approve", True) and decision.get("status", "approved") == "approved"):
        _set_action(state["failure_id"], "Quarantine rejected by reviewer")
        return {**out, "outcome": "Quarantine rejected"}
    try:
        res = mcp_gateway.call("failure_triage", "ci.quarantine_test",
                               {"test": test, "reason": state["triage"]["explanation"]}, approval_id=apr_id)
        err = res.get("error") or ("refused" if res.get("ok") is False else "")
    except Exception as e:  # noqa: BLE001
        err = str(e)[:300]
    if err:
        _set_action(state["failure_id"], f"Quarantine FAILED: {err}", "needs_human")
        _notify(state["project"], "quarantine_failed", f"Quarantine of {test} failed: {err}", "/triage")
        return {**out, "outcome": f"Quarantine failed: {err}"}
    with session_scope() as s:
        q = s.get(QuarantinedTest, test) or QuarantinedTest(test_name=test)
        q.reason, q.flakiness_score, q.since = state["triage"]["explanation"], score, utcnow()
        s.merge(q)
    _set_action(state["failure_id"], f"Quarantined (flakiness {score})")
    _notify(state["project"], "flaky", f"Flaky test {test} was quarantined (flakiness {score}).", "/triage")
    return {**out, "outcome": f"Quarantined {test}"}


def _set_action(failure_id: str, action: str, status: str = "actioned") -> None:
    with session_scope() as s:
        f = s.get(Failure, failure_id)
        f.status, f.action = status, action


def heal(state: TriageState) -> dict:
    set_step(state["run_id"], "self_heal")
    prop, patch = SelfHealing(state["project"]).propose(state["evidence"])
    return {"heal": {"proposal": prop.model_dump(), "patch": patch}}


def heal_gate(state: TriageState) -> dict:
    h = state["heal"]
    if not h.get("patch"):
        return {"outcome": "No safe patch could be produced; routed to a human"}
    decision, apr_id = gate(state, "heal", f"Self-healing fix for {state['test']}",
                            {"proposal": h["proposal"], "patch": h["patch"], "test": state["test"]},
                            tools=["code.create_branch_with_patch"])
    out = {"gate_counts": bump(state, "heal")}
    if decision.get("status", "approved") == "approved" and decision.get("approve", True):
        branch = f"qaforge/heal-{state['test'].replace('_', '-')}"[:80]
        res = mcp_gateway.call("self_healing", "code.create_branch_with_patch",
                               {"branch": branch, "files": [{"path": h["patch"]["path"], "content": h["patch"]["content"]}],
                                "message": f"QAForge self-heal: {h['proposal']['old_locator']} -> {h['proposal']['new_locator']}"},
                               approval_id=apr_id)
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
    set_step(state["run_id"], "rerun")
    _notify(state["project"], state["category"],
            f"{state['test']} failed because of {state['category'].replace('_', ' ')}: {state['triage']['explanation']}", "/triage")
    if state["evidence"].get("retries", 0) > 0 and re.search(r"(?:^|/)gha:\d+:\d+$", state["ci_run_id"]):
        note = "The rerun still failed. A tester needs to look at it."
        _set_action(state["failure_id"], note, "needs_human")
        return {"outcome": note}
    try:
        res = mcp_gateway.call("failure_triage", "ci.rerun_job", {"run_id": state["ci_run_id"], "reason": "environment issue", "tests": [state["test"]]})
        err = res.get("error") or ("refused" if res.get("ok") is False else "")
    except Exception as e:  # noqa: BLE001
        res, err = {}, str(e)[:300]
    if err:
        _set_action(state["failure_id"], f"Re-run FAILED: {err}", "needs_human")
        return {"outcome": f"Re-run failed: {err}"}
    note = res.get("note") or res.get("message") or "Re-run queued"
    _set_action(state["failure_id"], note)
    return {"outcome": note}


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
                  ("draft_bug", draft_bug), ("bug_gate", bug_gate), ("quarantine", quarantine), ("quarantine_gate", quarantine_gate),
                  ("heal", heal),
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
    g.add_edge("quarantine", "quarantine_gate")
    for n in ("bug_gate", "quarantine_gate", "publish_heal", "notify_env"):
        g.add_edge(n, "finish")
    g.add_edge("finish", END)
    return g
