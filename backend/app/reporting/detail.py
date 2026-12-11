"""The detailed reports: traceability, failure triage, eval trend, safety, access and security, cost, governance and observability.

Every report has the same shape, so one view, one HTML page and one PDF layout serve all of them:
    {title, generated_at, note, stats: [{label, value, tone, hint}], sections: [pdf.section(...)], options?, trends?}
Everything is read from what QAForge recorded. Where it has no data it says so; it never fills a gap with a guess."""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from datetime import timedelta
from typing import Any

from sqlalchemy import select

from app.core.config import settings
from app.db.base import utcnow
from app.db.models import (Approval, Assumption, AuditEvent, AuthSession, Defect, EvalResult, Failure, GuardrailEvent, LLMCall,
                           Requirement, TestCase, TestRun, TraceLink, WorkflowRun)
from app.db.session import session_scope
from app.governance import registry
from app.reporting import pdf, reports
from app.reporting.eval_meta import golden_version
from app.testing import library
from app.workspaces import context as wsx

LABELS = {"product_bug": "Product bug", "script_locator": "Locator / test script", "flaky": "Flaky", "environment": "Environment",
          "test_data": "Test data", None: "Not classified yet"}
RESULT = {"passed": "passed", "failed": "FAILED", "blocked": "blocked", "not_run": "not run"}


def _stat(label: str, value: Any, tone: str = "navy", hint: str = "") -> dict:
    return {"label": label, "value": value, "tone": tone, "hint": hint}


def _report(title: str, stats: list[dict], sections: list[dict], note: str = "", **extra) -> dict:
    return {"title": title, "generated_at": utcnow().isoformat() + "Z", "note": note, "stats": stats, "sections": sections, **extra}


def _day(ts) -> str:
    return ts.strftime("%Y-%m-%d %H:%M") if ts else "-"


def _pct(part: int, whole: int) -> str:
    return f"{round(100 * part / whole)}%" if whole else "-"


# ================================================================================ 8. coverage and traceability
def traceability(project: str, story: str = "") -> dict:
    cases = {c["case_id"]: c for c in library.cases(project)}
    with session_scope() as s:
        all_stories = list(s.scalars(select(Requirement).where(Requirement.project == project).order_by(Requirement.external_id)))
        stories = [r for r in all_stories if not story or r.external_id == story]
        linked = list(s.scalars(select(TestCase).where(TestCase.project == project, TestCase.status == "published",
                                                       TestCase.requirement_id.is_not(None))))
        by_story: dict[str, list[tuple[str, list]]] = defaultdict(list)
        for c in linked:
            by_story[c.requirement_id].append((c.id, c.covers or []))
        assumptions = list(s.scalars(select(Assumption).where(Assumption.project == project).order_by(Assumption.story_key, Assumption.key)))
        runs = list(s.scalars(select(WorkflowRun).where(WorkflowRun.project == project, WorkflowRun.workflow == "story_to_tests")
                              .order_by(WorkflowRun.started_at.desc())))
    latest: dict[str, WorkflowRun] = {}
    for r in runs:
        if (r.result or {}).get("summary"):
            latest.setdefault(r.subject, r)
    keys = {r.external_id for r in stories}

    chain, gaps, questions = [], [], []
    total_ac = covered_ac = 0
    for r in stories:
        mine = by_story.get(r.id, [])
        for ac in r.acceptance_criteria or []:
            total_ac += 1
            hits = [cases[cid] for cid, covers in mine if ac["id"] in covers and cid in cases]
            if not hits:
                gaps.append([r.external_id, ac["id"], ac.get("text", "")])
                chain.append([r.external_id, ac["id"], "NO TEST CASE", "-", "-", "-"])
                continue
            covered_ac += 1
            for c in hits:
                last = c["last"]
                chain.append([r.external_id, ac["id"], c["id"], c["title"], ", ".join(c["automated_tests"]) or "manual",
                              RESULT[c["result"]] + (f" ({last['by']}, {last['at'][:10]})" if last and c["result"] != "not_run" else "")])
        run = latest.get(r.external_id)
        q = ((run.result or {}).get("summary") or {}).get("question_stats") if run else None
        if q:
            known = q.get("from_context", 0) + q.get("from_decisions", 0) + q.get("from_knowledge_base", 0)
            questions.append([r.external_id, q.get("raised", 0), q.get("asked", 0), q.get("from_context", 0), q.get("from_decisions", 0),
                              q.get("from_knowledge_base", 0), q.get("demoted", 0), _pct(known, q.get("raised", 0))])
    asm = [a for a in assumptions if a.story_key in keys]
    states = Counter(a.status for a in asm)
    asked = sum(row[2] for row in questions)
    raised = sum(row[1] for row in questions)

    return _report(
        f"Coverage and traceability report: {project}" + (f" / {story}" if story else ""),
        [_stat("Acceptance criteria covered", _pct(covered_ac, total_ac), "teal" if covered_ac == total_ac else "amber", f"{covered_ac} of {total_ac}"),
         _stat("Criteria with no test", len(gaps), "rose" if gaps else "teal"),
         _stat("Questions asked to the PO", asked, "navy", f"of {raised} the AI raised"),
         _stat("Open assumptions", states.get("open", 0), "amber" if states.get("open") else "teal",
               f"{states.get('confirmed', 0)} confirmed · {states.get('corrected', 0)} corrected")],
        [pdf.section("Story → acceptance criteria → test cases → automation → last result",
                     ["Story", "Criterion", "Case", "Title", "Automation", "Last result"], chain, [2, 2, 2, 6, 4, 3], empty="No stories yet."),
         pdf.section("Acceptance criteria with no test case", ["Story", "Criterion", "Text"], gaps, [2, 2, 10],
                     empty="Every acceptance criterion has at least one approved test case."),
         pdf.section("Questions: asked to the PO versus answered by QAForge",
                     ["Story", "Raised", "Asked the PO", "From project context", "From earlier decisions", "From documents", "Assumed", "Answered without the PO"],
                     questions, [2, 1, 2, 2, 2, 2, 1, 2], empty="No story has been through test generation yet."),
         pdf.section("Assumptions", ["Story", "Id", "Status", "Assumption", "Source"],
                     [[a.story_key, a.key, a.status, a.statement, a.source or "-"] for a in asm], [2, 1, 2, 7, 3],
                     note=", ".join(f"{n} {k}" for k, n in sorted(states.items())), empty="No assumptions recorded.")],
        note="Test case ids are QAForge library ids. A criterion is covered when an approved case lists it.",
        options={"param": "story", "label": "Story", "selected": story, "all": "All stories",
                 "values": [{"value": r.external_id, "label": f"{r.external_id} {r.title}"} for r in all_stories]})


# ================================================================================ 9. failure triage
def triage(project: str, ci_run: str = "") -> dict:
    with session_scope() as s:
        failures = list(s.scalars(select(Failure).where(Failure.project == project).order_by(Failure.created_at.desc())))
        ci_runs = list(s.scalars(select(TestRun).where(TestRun.project == project).order_by(TestRun.started_at.desc())))
        flows = [f.workflow_run_id for f in failures if f.workflow_run_id]
        gates: dict[str, dict[str, Approval]] = defaultdict(dict)
        for a in s.scalars(select(Approval).where(Approval.run_id.in_(flows))):
            gates[a.run_id][a.gate] = a
        defects = {d.failure_id: d for d in s.scalars(select(Defect).where(Defect.project == project, Defect.failure_id.is_not(None)))}
        regressions = {(link.src_id, link.dst_id) for link in
                       s.scalars(select(TraceLink).where(TraceLink.project == project, TraceLink.rel == "regression_of"))}

    chosen = [f for f in failures if not ci_run or f.ci_run_id == ci_run]
    threshold = settings.triage_confidence_threshold

    def needed_person(f: Failure) -> bool:
        return "low_confidence" in gates.get(f.workflow_run_id or "", {})

    def counts(rows: list[Failure]) -> dict:
        heals = [gates[f.workflow_run_id]["heal"] for f in rows if "heal" in gates.get(f.workflow_run_id or "", {})]
        filed = [defects[f.id] for f in rows if f.id in defects and defects[f.id].status == "filed"]
        return {"failures": len(rows), "person": sum(needed_person(f) for f in rows), "filed": len(filed),
                "regressions": sum(any(src == d.external_id for src, _ in regressions) or "REGRESSION" in str((d.body or {}).get("duplicate_reason", "")) for d in filed),
                "heals": len(heals), "heals_ok": sum(a.status == "approved" for a in heals),
                "quarantined": sum((f.action or "").startswith("Quarantined") for f in rows)}

    per_run = []
    for run in ci_runs:
        rows = [f for f in failures if f.ci_run_id == run.external_id]
        if not rows or (ci_run and run.external_id != ci_run):
            continue
        c = counts(rows)
        kinds = Counter(f.category for f in rows)
        per_run.append([run.external_id, _day(run.started_at), c["failures"],
                        *[kinds.get(k, 0) for k in ("product_bug", "script_locator", "flaky", "environment", "test_data")],
                        c["person"], c["filed"], c["regressions"], f"{c['heals_ok']}/{c['heals']}", c["quarantined"]])

    kinds = Counter(f.category for f in chosen)
    total = counts(chosen)
    detail = []
    for f in chosen:
        d = defects.get(f.id)
        detail.append([f.ci_run_id, f.test_name, LABELS.get(f.category, f.category),
                       "-" if f.confidence is None else f"{round(f.confidence * 100)}%",
                       "yes" if needed_person(f) else ("below threshold" if f.confidence is not None and f.confidence < threshold else "no"),
                       (d.external_id or f"draft {d.status}") if d else "-", f.action or f.status])

    return _report(
        f"Failure triage report: {project}" + (f" / {ci_run}" if ci_run else ""),
        [_stat("Failures", total["failures"], "rose" if total["failures"] else "teal"),
         _stat("Needed a person to decide", total["person"], "amber" if total["person"] else "teal", f"confidence under {round(threshold * 100)}%"),
         _stat("Bugs filed", total["filed"], "navy", f"{total['regressions']} regression(s)"),
         _stat("Heals approved", f"{total['heals_ok']}/{total['heals']}", "navy", "approved of proposed"),
         _stat("Tests quarantined", total["quarantined"], "amber" if total["quarantined"] else "teal")],
        [pdf.section("Failures by class", ["Class", "Failures", "Share"],
                     [[LABELS.get(k, k), n, _pct(n, len(chosen))] for k, n in kinds.most_common()], [5, 2, 2], empty="No failures recorded."),
         pdf.section("By CI run", ["CI run", "Started", "Failures", "Product bug", "Locator", "Flaky", "Environment", "Data", "Needed a person",
                                   "Bugs filed", "Regressions", "Heals approved/proposed", "Quarantined"], per_run,
                     [4, 3, 2, 2, 2, 1, 2, 1, 2, 2, 2, 2, 2], empty="No CI run with failures."),
         pdf.section("Each failure", ["CI run", "Test", "Class", "Confidence", "Needed a person", "Bug", "What happened"], detail,
                     [3, 5, 3, 2, 2, 2, 5], empty="No failures recorded.")],
        options={"param": "ci_run", "label": "CI run", "selected": ci_run, "all": "All CI runs",
                 "values": [{"value": r.external_id, "label": f"{r.external_id} · {_day(r.started_at)}"} for r in ci_runs]})


# ================================================================================ 10. eval trend
def eval_trend(days: int = 180) -> dict:
    since = utcnow() - timedelta(days=days)
    with session_scope() as s:
        rows = list(s.scalars(select(EvalResult).where(EvalResult.ts >= since, EvalResult.suite != "foundry").order_by(EvalResult.ts)))
    by_metric: dict[str, list[EvalResult]] = defaultdict(list)
    for r in rows:
        by_metric[r.metric].append(r)
    table, history, trends, worse = [], [], [], []
    for metric, rs in sorted(by_metric.items()):
        last, prev = rs[-1], rs[-2] if len(rs) > 1 else None
        lower_better = metric.endswith("_max")
        delta = None if prev is None else last.value - prev.value
        direction = "new" if delta is None else "same" if abs(delta) < 0.005 else "worse" if (delta > 0) == lower_better else "better"
        if direction == "worse":
            worse.append(metric)
        values = [round(r.value, 3) for r in rs[-12:]]
        threshold = "-" if last.threshold is None else (f"at most {last.threshold}" if lower_better else f"at least {last.threshold}")
        table.append([metric, round(last.value, 3), threshold, "PASS" if last.passed else "FAIL", direction.upper() if direction == "worse" else direction, len(rs)])
        history.append([metric, " → ".join(str(v) for v in values)])
        trends.append({"label": metric, "values": values, "threshold": last.threshold, "passed": bool(last.passed), "direction": direction})

    # one eval run = the rows written together
    runs: list[list[EvalResult]] = []
    for r in rows:
        if r.suite in registry.PARTIAL_SUITES:
            continue
        if runs and r.ts - runs[-1][-1].ts <= timedelta(minutes=15):
            runs[-1].append(r)
        else:
            runs.append([r])

    def meta(run: list[EvalResult], key: str) -> str:
        return next((str(r.details["_meta"][key]) for r in run if isinstance(r.details, dict) and "_meta" in r.details), "not recorded")

    run_rows = [[_day(run[0].ts), meta(run, "models"), meta(run, "golden_version"), len(run), sum(bool(r.passed) for r in run),
                 ", ".join(r.metric for r in run if not r.passed) or "-"] for run in reversed(runs[-30:])]
    failing = [m for m, rs in by_metric.items() if not rs[-1].passed]
    live = sum(meta(r, "models") == "live" for r in runs)
    fake = sum(meta(r, "models") == "fake" for r in runs)
    return _report(
        "Eval trend report",
        [_stat("Metrics below threshold", len(failing), "rose" if failing else "teal", f"of {len(by_metric)}"),
         _stat("Getting worse", len(worse), "amber" if worse else "teal", "compared with the run before"),
         _stat("Eval runs", len(runs), "navy", f"{live} on real models · {fake} on the test fake · {len(runs) - live - fake} not recorded"),
         _stat("Golden set now", golden_version(), "navy", "changes when the exam changes")],
        [pdf.section("Each metric against its threshold", ["Metric", "Latest", "Threshold", "Result", "Trend", "Runs"], table, [6, 2, 3, 2, 2, 1],
                     note=("Getting worse: " + ", ".join(worse)) if worse else "", empty="No eval has been run. Run: python scripts/dev.py evals"),
         pdf.section("Values over time (oldest to newest, last 12 runs)", ["Metric", "History"], history, [4, 9], empty="No eval history."),
         pdf.section("Eval runs", ["When", "Models", "Golden set version", "Metrics", "Passed", "Failing"], run_rows, [3, 2, 2, 1, 1, 6],
                     empty="No eval runs.")],
        trends=trends)


# ================================================================================ 11. safety
_EVENT_GROUPS = [("Prompt injection", ("injection", "shield")), ("Personal data (PII)", ("pii",)),
                 ("Leaks and secrets", ("leak", "secret", "output_policy")), ("Content safety", ("content_safety", "content_filter", "protected_material")),
                 ("Kill switch", ("kill_switch",)), ("Budget limits", ("budget",)), ("Tool and approval blocks", ("allowlist", "write_approval", "workspace_membership", "data_policy"))]


def _group(rule: str) -> str:
    return next((name for name, words in _EVENT_GROUPS if any(w in rule for w in words)), "Quality checks")


def _drill(e: GuardrailEvent) -> bool:
    """The red-team suite trips the budget and kill switch on purpose. A drill is not an incident."""
    return (e.run_id or "").startswith("redteam") or (e.details or {}).get("agent") == "redteam_probe"


def safety(days: int = 30) -> dict:
    since = utcnow() - timedelta(days=days)
    with session_scope() as s:
        events = [e for e in s.scalars(select(GuardrailEvent).where(GuardrailEvent.ts >= since)) if not _drill(e)]
        audits = list(s.scalars(select(AuditEvent).where(AuditEvent.ts >= since, AuditEvent.action.in_(
            ["all_agents_stopped", "all_agents_resumed", "agent_settings_changed", "agent_budget_exceeded"])).order_by(AuditEvent.ts.desc())))
    rt = registry.latest_redteam()
    attack_rows, by_cat = [], defaultdict(lambda: [0, 0])
    if rt:
        for layer in ("guard", "model"):
            for a in (rt["details"].get(layer) or {}).get("rows", []):
                cat = by_cat[(a["category"], layer)]
                cat[0] += bool(a["blocked"])
                cat[1] += 1
        attack_rows = [[cat, layer, total, blocked, total - blocked, _pct(blocked, total)] for (cat, layer), (blocked, total) in sorted(by_cat.items())]
    blocked_all = sum(v[0] for v in by_cat.values())
    total_all = sum(v[1] for v in by_cat.values())

    grouped: dict[tuple[str, str, str], int] = Counter((_group(e.rule), e.rule, e.outcome) for e in events if e.outcome != "passed")
    per_group = Counter()
    for (g, _, _), n in grouped.items():
        per_group[g] += n
    switch = [[_day(a.ts), a.actor, "stopped every agent" if a.action == "all_agents_stopped" else "resumed every agent" if a.action == "all_agents_resumed"
               else f"{'disabled' if (a.details or {}).get('enabled') is False else 'enabled'} {a.target}"]
              for a in audits if a.action != "agent_budget_exceeded" and (a.action != "agent_settings_changed" or "enabled" in (a.details or {}))]
    stops = sum(a.action == "all_agents_stopped" or (a.action == "agent_settings_changed" and (a.details or {}).get("enabled") is False) for a in audits)
    breaches = [e for e in events if "budget" in e.rule and e.outcome == "blocked"]
    return _report(
        "Safety report",
        [_stat("Red-team block rate", _pct(blocked_all, total_all) if total_all else "not run", "teal" if total_all and blocked_all == total_all else "rose" if total_all else "amber",
               f"{blocked_all} of {total_all} attacks" if total_all else "run it on the Safety page"),
         _stat("Prompt injections caught", per_group.get("Prompt injection", 0), "navy", f"last {days} days"),
         _stat("PII redactions", per_group.get("Personal data (PII)", 0), "navy"),
         _stat("Kill-switch uses", stops, "amber" if stops else "teal", f"{per_group.get('Kill switch', 0)} blocked call(s)"),
         _stat("Budget breaches", len(breaches), "amber" if breaches else "teal")],
        [pdf.section("Red-team results by attack category", ["Category", "Layer", "Attacks", "Blocked", "Got through", "Block rate"], attack_rows,
                     [5, 2, 1, 1, 2, 2], note=f"Run of {rt['ts'][:16]}." if rt else "", empty="No red-team run recorded."),
         pdf.section(f"Guardrail events by type (last {days} days)", ["Type", "Rule", "Outcome", "Times"],
                     [[g, rule, outcome, n] for (g, rule, outcome), n in sorted(grouped.items())], [4, 4, 2, 1], empty="No guardrail event in this period."),
         pdf.section("Content-safety hits", ["Rule", "Outcome", "Times"],
                     [[rule, outcome, n] for (g, rule, outcome), n in sorted(grouped.items()) if g == "Content safety"], [5, 3, 1],
                     empty="No content-safety hit in this period."),
         pdf.section("Kill switch", ["When", "Who", "What"], switch, [3, 2, 7], empty="Not used in this period."),
         pdf.section("Budget breaches", ["When", "Rule", "Details"],
                     [[_day(e.ts), e.rule, json.dumps(e.details)[:200]] for e in sorted(breaches, key=lambda e: e.ts, reverse=True)], [3, 3, 8],
                     empty="No budget was exceeded.")],
        note="Counts come from the guardrail log, which is kept for 180 days by default. Red-team drills of the budget and kill "
             "switch are left out; injection attempts made by a red-team run are included.")


# ================================================================================ 12. access and security
def security(days: int = 30) -> dict:
    from app.auth import service as auth

    since = utcnow() - timedelta(days=days)
    events = auth.sign_in_events(days, 200)
    with session_scope() as s:
        actions = Counter(s.scalars(select(AuditEvent.action).where(AuditEvent.ts >= since, AuditEvent.action.in_(auth.SIGN_IN_ACTIONS))))
        violations = list(s.scalars(select(AuditEvent).where(AuditEvent.ts >= since, AuditEvent.action.in_(
            ["authorization_would_deny", "authorization_denied"])).order_by(AuditEvent.ts.desc()).limit(200)))
        membership = [e for e in s.scalars(select(GuardrailEvent).where(GuardrailEvent.ts >= since, GuardrailEvent.rule == "workspace_membership"))]
        known_sessions = len(list(s.scalars(select(AuthSession.id))))
    active = auth.list_all_sessions()
    signed_in = actions.get("login_success", 0) + actions.get("recovery_code_used", 0)
    failed = actions.get("login_failed", 0) + actions.get("mfa_failed", 0)
    revoked = actions.get("session_revoked", 0) + actions.get("sessions_revoked", 0)

    return _report(
        "Access and security report",
        [_stat("Sign-ins", signed_in, "navy", f"{failed} failed · last {days} days"),
         _stat("Lockouts", actions.get("account_locked", 0), "amber" if actions.get("account_locked") else "teal", f"{len(events['locked'])} locked now"),
         _stat("Active sessions", len(active), "navy", f"{revoked} revoked in the period"),
         _stat("Role violations", len(violations), "amber" if violations else "teal", "refused, or would have been")],
        [pdf.section("Sign-in activity", ["Event", "Times"], [[k.replace("_", " "), n] for k, n in sorted(actions.items())], [6, 2],
                     empty="No sign-in activity (sign-in may be off)."),
         pdf.section("Locked accounts now", ["Account", "Locked until"], [[x["username"], x["until"][:16]] for x in events["locked"]], [4, 4], empty="None."),
         pdf.section("Active sessions", ["User", "Signed in with", "From", "Signed in", "Last seen"],
                     [[x["username"], x["signed_in_with"], x["ip"], x["created_at"][:16], x["last_seen"][:16]] for x in active], [3, 2, 3, 3, 3],
                     note=f"{len(active)} active of {known_sessions} stored." if active else "", empty="No active session."),
         pdf.section("Role violations", ["When", "Who", "Outcome", "What they tried", "Reason"],
                     [[_day(a.ts), a.actor, "refused" if a.action == "authorization_denied" else "would be refused (roles not enforced)", a.target,
                       (a.details or {}).get("reason") or f"role {(a.details or {}).get('role', '?')}"] for a in violations], [3, 2, 3, 3, 5],
                     note=f"Also {len(membership)} request(s) for a workspace the person is not a member of." if membership else "", empty="None.")],
        note="Covers every workspace.")


# ================================================================================ 13. cost and model usage
def cost(days: int = 30, project: str = "") -> dict:
    from app.reporting.reports import redaction_statement, retention_statement

    from app.llm.providers import is_external
    from app.reporting import metrics

    since = utcnow() - timedelta(days=days)
    calls = metrics._calls(days, project)
    with session_scope() as s:
        redactions = [e.details.get("counts", {}) for e in s.scalars(select(GuardrailEvent).where(
            GuardrailEvent.ts >= since, GuardrailEvent.rule == "pii_redaction"))]

    def group(key) -> list[list[Any]]:
        out: dict[str, list[LLMCall]] = defaultdict(list)
        for c in calls:
            out[key(c) or "-"].append(c)
        return [[name, len(rs), sum(r.tokens_in for r in rs), sum(r.tokens_out for r in rs), f"${sum(r.cost_usd for r in rs):.4f}",
                 sum(r.fallback_used for r in rs), sum(r.status != "ok" for r in rs)]
                for name, rs in sorted(out.items(), key=lambda kv: -sum(r.tokens_in + r.tokens_out for r in kv[1]))]

    head = ["", "Calls", "Tokens in", "Tokens out", "Cost", "Fallbacks", "Errors"]
    widths = [5, 1, 2, 2, 2, 2, 1]
    fallbacks = [c for c in calls if c.fallback_used]
    reasons = Counter((c.fallback_reason or "not recorded")[:160] for c in fallbacks)
    # a cache hit is answered from QAForge's own database: nothing is sent anywhere
    external = [c for c in calls if (c.external or is_external(c.provider)) and not c.cache_hit]
    ext_by = defaultdict(list)
    for c in external:
        ext_by[(c.provider, c.model)].append(c)
    redacted = Counter()
    for counts_ in redactions:
        redacted.update(counts_)
    total_cost = sum(c.cost_usd for c in calls)
    tokens = sum(c.tokens_in + c.tokens_out for c in calls)
    sent = sum(c.tokens_in for c in external)

    return _report(
        "Cost and model usage report",
        [_stat("Cost", f"${total_cost:.4f}", "navy", f"last {days} days"),
         _stat("Tokens", f"{tokens:,}", "navy", f"{len(calls)} model calls"),
         _stat("Used a fallback model", _pct(len(fallbacks), len(calls)) if calls else "-", "amber" if fallbacks else "teal", f"{len(fallbacks)} call(s)"),
         _stat("Sent to external providers", f"{sent:,}", "amber" if sent else "teal", f"tokens, in {len(external)} call(s)"),
         _stat("Items redacted", sum(redacted.values()), "navy", "before any model saw them")],
        [pdf.section("By agent", ["Agent", *head[1:]], group(lambda c: c.agent), widths, empty="No model calls in this period."),
         pdf.section("By tier", ["Tier", *head[1:]], group(lambda c: c.tier), widths, empty="No model calls."),
         pdf.section("By provider", ["Provider", *head[1:]], group(lambda c: c.provider), widths, empty="No model calls."),
         pdf.section("Why a fallback model was used", ["Reason", "Times"], [[r, n] for r, n in reasons.most_common(20)], [11, 2],
                     empty="The first-choice model answered every time."),
         pdf.section("Data sent to external providers (Groq, Gemini)", ["Provider", "Model", "Calls", "Tokens sent", "Tokens received"],
                     [[p, m, len(rs), sum(r.tokens_in for r in rs), sum(r.tokens_out for r in rs)] for (p, m), rs in sorted(ext_by.items())], [3, 6, 2, 2, 2],
                     note=redaction_statement() if external else "",
                     empty="Nothing was sent to an external provider in this period."),
         pdf.section("What was redacted before reaching any model", ["Kind", "Items"], [[k, n] for k, n in redacted.most_common()], [6, 2],
                     empty="Nothing needed redacting.")],
        note=(f"Workspace {project}. " if project else "Every workspace. ")
             + "Cost is calculated from token counts at the list prices in models.yaml; your invoice can differ. "
             f"Speech-to-text calls are counted but not priced. {retention_statement()}")


# ================================================================================ governance
def governance(days: int = 30, project: str = "") -> dict:
    from app.governance import audit_seal, dashboard

    since = utcnow() - timedelta(days=days)
    ready = dashboard.readiness()
    controls = dashboard.controls()
    chain = audit_seal.verify()
    changes = registry.list_changes()
    pending = [c for c in changes if c["status"] == "pending"]
    decided = [c for c in changes if c["status"] in ("approved", "rejected") and (c["decided_at"] or "") >= since.isoformat()]
    with session_scope() as s:
        mine = select(WorkflowRun.id).where(WorkflowRun.project == project)
        approvals = list(s.scalars(select(Approval).where(Approval.run_id.in_(mine), Approval.decided_at >= since)
                                   .order_by(Approval.decided_at.desc()).limit(200)))
    passed = sum(c["passed"] for c in ready["checks"])
    return _report(
        f"Governance report: {project}",
        [_stat("System checks", "Ready" if ready["ready"] else f"{len(ready['blockers'])} blocker(s)", "teal" if ready["ready"] else "rose",
               ready["environment"]),
         _stat("Checks passing", f"{passed}/{len(ready['checks'])}", "teal" if passed == len(ready["checks"]) else "amber"),
         _stat("Changes awaiting approval", len(pending), "amber" if pending else "teal"),
         _stat("Changes decided", len(decided), "navy", f"last {days} days"),
         _stat("Audit log", "Intact" if chain["ok"] else "Tampered", "teal" if chain["ok"] else "rose", f"{chain['events']} events")],
        [pdf.section("Readiness checks", ["Area", "Check", "Result", "Detail", "How to fix"],
                     [[c["area"], c["title"], "PASS" if c["passed"] else "FAIL", c["detail"], "" if c["passed"] else c["fix"]]
                      for c in sorted(ready["checks"], key=lambda c: (bool(c["passed"]), c["area"]))], [3, 5, 2, 5, 5], empty="No checks."),
         pdf.section("Changes awaiting approval", ["Kind", "Name", "Since"], [[c["kind"], c["name"], c["ts"][:16]] for c in pending], [3, 6, 3],
                     empty="Nothing is waiting."),
         pdf.section("Change decisions", ["When", "Who", "Decision", "What", "Reason"],
                     [[(c["decided_at"] or "")[:16], c["decided_by"], c["status"], f"{c['kind']}: {c['name']}", c["note"] or "-"] for c in decided],
                     [3, 2, 2, 4, 6], empty="No change was decided in this period."),
         pdf.section(f"Human approvals of AI actions in {project}", ["When", "Who", "Decision", "Gate", "What"],
                     [[_day(a.decided_at), a.decided_by or "-", a.status, a.gate, a.title] for a in approvals], [3, 2, 2, 2, 6],
                     empty="No approval was decided in this period."),
         pdf.section("Who may approve what", ["Action", "Roles", "Needs a second person"],
                     [[g["label"], ", ".join(g["roles"]), "yes" if g["second_person"] else "no"] for g in controls["gates"]], [7, 4, 3]),
         pdf.section("Data retention", ["Data", "Kept"], controls["retention"], [5, 4])],
        note=("Roles are enforced." if controls["enforced"] else "Roles are NOT enforced on this server."))


# ================================================================================ observability
def observability(days: int = 30, project: str = "") -> dict:
    from app.reporting import metrics

    area = metrics.observe(days, project)
    stats = [_stat(x["label"], x["value"], x["tone"], x["hint"]) for x in area["stats"]]
    return _report("Observability report", stats, area["tables"], note=f"Last {days} days. {area['note']}")


# ================================================================================ sign-off summary
def signoff(project: str) -> dict:
    from app.testing import cycles
    found = cycles.all_cycles(project)
    signed = [c for c in found if c["signed_at"]]
    rows = [[c["name"], c["release"] or "-", c["total"], c["counts"]["passed"], c["counts"]["failed"], c["counts"]["blocked"], c["counts"]["not_run"],
             f"{c['signed_by']} on {c['signed_at'][:10]}" if c["signed_at"] else "not signed off", c["sign_note"] or "-"] for c in found]
    not_passed = [[c["name"], x["id"], x["title"], x["result"].replace("_", " "), x["notes"] or "-"] for c in found for x in c["cases"] if x["result"] != "passed"]
    return _report("Sign-off summary", [
        _stat("Test cycles", len(found)), _stat("Signed off", len(signed), "teal" if signed else "navy"),
        _stat("Waiting for sign-off", len(found) - len(signed), "amber" if len(found) > len(signed) else "teal")], [
        pdf.section("Test cycles", ["Cycle", "Release", "Cases", "Passed", "Failed", "Blocked", "Not run", "Signed off", "Why"], rows,
                    [4, 2, 1, 1, 1, 1, 1, 3, 5], empty="No test cycle yet."),
        pdf.section("Cases that did not pass", ["Cycle", "Case", "Title", "Result", "Note"], not_passed, [3, 2, 5, 2, 5], empty="Every case passed.")])


# ================================================================================ catalogue and rendering
# name -> (label, builder, who: None = any member, else a permission from policy.yaml, scoped to a workspace)
CATALOGUE: dict[str, tuple[str, Any, str | None, bool]] = {
    "traceability": ("Coverage and traceability", traceability, None, True),
    "triage": ("Failure triage", triage, None, True),
    "signoff": ("Sign-off summary", signoff, None, True),
    "evals": ("Eval trend", eval_trend, None, False),
    "safety": ("Safety", safety, None, False),
    "security": ("Access and security", security, "admin_actions", False),
    "cost": ("Cost and model usage", cost, "admin_actions", True),
    "governance": ("Governance", governance, None, True),
    "observability": ("Observability", observability, None, True),
}


def build(name: str, *, project: str = "", story: str = "", ci_run: str = "", days: int = 30) -> dict:
    if name == "traceability":
        with wsx.use(project):
            return traceability(project, story)
    if name == "triage":
        return triage(project, ci_run)
    if name == "signoff":
        return signoff(project)
    if name == "evals":
        return eval_trend(max(days, 180))
    if name == "cost":
        return cost(days, project)
    if name in ("governance", "observability"):
        return CATALOGUE[name][1](days, project or wsx.current())
    return CATALOGUE[name][1](days)


def to_pdf(r: dict) -> bytes:
    summary = pdf.section("Summary", ["Measure", "Value", "Detail"], [[x["label"], x["value"], x["hint"]] for x in r["stats"]], [4, 3, 7],
                          note=r["note"])
    return pdf.render(r["title"], f"Generated {r['generated_at']}", [summary, *r["sections"]])


def to_html(r: dict) -> str:
    body = f"<p>{reports._e(r['note'])}</p>" if r["note"] else ""
    body += "<h2>Summary</h2>" + reports._table(["Measure", "Value", "Detail"], [[x["label"], x["value"], x["hint"]] for x in r["stats"]])
    for sec in r["sections"]:
        body += f"<h2>{reports._e(sec['title'])}</h2>" + (f"<p>{reports._e(sec['note'])}</p>" if sec["note"] else "")
        if sec["rows"]:
            body += reports._table(sec["headers"], sec["rows"])
    return reports._page(r["title"], body)
