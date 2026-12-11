"""Report builders. Every HTML report is a single file (inline CSS, no network) so it can be emailed or archived."""
from __future__ import annotations

import csv
import html
import io
from datetime import timedelta
from typing import Any

from sqlalchemy import func, select

from app.agents.registry import list_specs
from app.core.config import settings
from app.db.base import utcnow
from app.db.models import AuditEvent, EvalResult, GuardrailEvent, LLMCall, WorkflowRun
from app.db.session import session_scope
from app.governance import audit_seal, registry
from app.mcp_client.gateway import registry as tool_registry
from app.governance.policy import policy
from app.governance.readiness import release_readiness
from app.testing import script_runner

CSS = ("body{font:14px/1.5 system-ui,Segoe UI,sans-serif;margin:32px;color:#1b2430;max-width:1000px}"
       "h1{margin:0 0 4px}h2{margin-top:28px;border-bottom:1px solid #d9dee5;padding-bottom:4px}"
       "table{border-collapse:collapse;width:100%;margin:8px 0}td,th{border:1px solid #d9dee5;padding:5px 8px;text-align:left;vertical-align:top}"
       "th{background:#f3f5f8}.ok{color:#0a7a3d;font-weight:600}.bad{color:#b42318;font-weight:600}.warn{color:#b54708;font-weight:600}"
       ".pill{display:inline-block;padding:2px 10px;border-radius:12px;color:#fff;font-weight:600}.muted{color:#667085}")


def _e(x: Any) -> str:
    return html.escape(str(x))


def _page(title: str, body: str) -> str:
    return (f"<!doctype html><html><head><meta charset='utf-8'><title>{_e(title)}</title><style>{CSS}</style></head><body>"
            f"<h1>{_e(title)}</h1><div class='muted'>Generated {utcnow().isoformat()}Z &middot; environment: {_e(settings.gov_environment)}"
            f"</div>{body}</body></html>")


def _table(headers: list[str], rows: list[list[Any]], raw_cols: set[int] = frozenset()) -> str:
    h = "".join(f"<th>{_e(x)}</th>" for x in headers)
    r = "".join("<tr>" + "".join(f"<td>{c if i in raw_cols else _e(c)}</td>" for i, c in enumerate(row)) + "</tr>" for row in rows)
    return f"<table><tr>{h}</tr>{r}</table>"


def _pf(ok: bool) -> str:
    return "<span class='ok'>PASS</span>" if ok else "<span class='bad'>FAIL</span>"


def _eval_rows() -> list[EvalResult]:
    run = registry.latest_eval_run()
    return sorted(run["rows"], key=lambda r: r.metric)


def quality_data() -> dict:
    since = utcnow() - timedelta(days=30)
    with session_scope() as s:
        runs = list(s.scalars(select(WorkflowRun).where(WorkflowRun.started_at >= since)))
        by_status: dict[str, int] = {}
        for r in runs:
            by_status[r.status] = by_status.get(r.status, 0) + 1
        calls = s.execute(select(func.count(), func.coalesce(func.sum(LLMCall.cost_usd), 0.0), func.coalesce(func.sum(LLMCall.tokens_in + LLMCall.tokens_out), 0))
                          .where(LLMCall.created_at >= since)).one()
        blocked = s.scalar(select(func.count()).select_from(GuardrailEvent).where(GuardrailEvent.ts >= since)) or 0
        approvals = s.scalar(select(func.count()).select_from(AuditEvent).where(AuditEvent.ts >= since, AuditEvent.action.like("approval%"))) or 0
    return {"runs_30d": len(runs), "runs_by_status": by_status, "llm_calls_30d": calls[0], "cost_usd_30d": round(float(calls[1]), 4),
            "tokens_30d": int(calls[2]), "guardrail_events_30d": blocked, "approval_events_30d": approvals}


def readiness_report() -> dict:
    return {"readiness": release_readiness(), "quality": quality_data(),
            "evals": [{"metric": r.metric, "value": r.value, "threshold": r.threshold, "passed": r.passed} for r in _eval_rows()],
            "pending_changes": registry.list_changes("pending"), "audit": audit_seal.verify()}


def readiness_html() -> str:
    d = readiness_report()
    rd = d["readiness"]
    colour = "#0a7a3d" if rd["ready"] else "#b42318"
    body = f"<p><span class='pill' style='background:{colour}'>{'READY' if rd['ready'] else 'NOT READY'}</span></p>"
    body += "<h2>Compliance checks</h2>" + _table(["Check", "Result", "Severity", "Detail"],
        [[c["title"], _pf(c["passed"]), c["severity"], c["detail"]] for c in rd["checks"]], {1})
    body += "<h2>Evaluation scorecard (latest run)</h2>" + (_table(["Metric", "Value", "Threshold", "Result"],
        [[e["metric"], round(e["value"], 3), e["threshold"], _pf(e["passed"])] for e in d["evals"]], {3}) if d["evals"] else "<p>No eval run recorded.</p>")
    q = d["quality"]
    body += "<h2>Operations (last 30 days)</h2>" + _table(["Measure", "Value"], [
        ["Workflow runs", q["runs_30d"]], ["By status", ", ".join(f"{k}: {v}" for k, v in q["runs_by_status"].items()) or "-"],
        ["LLM calls", q["llm_calls_30d"]], ["Tokens", q["tokens_30d"]], ["Cost (USD)", q["cost_usd_30d"]],
        ["Guardrail events", q["guardrail_events_30d"]], ["Approval decisions", q["approval_events_30d"]]])
    body += "<h2>Pending changes</h2>" + (_table(["Kind", "Name", "Since"], [[c["kind"], c["name"], c["ts"]] for c in d["pending_changes"]]) if d["pending_changes"] else "<p>None.</p>")
    return _page("QAForge release readiness report", body)


def run_report_data(run_id: str) -> dict:
    with session_scope() as s:
        r = s.get(WorkflowRun, run_id)
        if r is None:
            raise KeyError(run_id)
        audits = list(s.scalars(select(AuditEvent).where(AuditEvent.run_id == run_id).order_by(AuditEvent.ts)))
        calls = list(s.scalars(select(LLMCall).where(LLMCall.run_id == run_id)))
        return {"run": {"id": r.id, "workflow": r.workflow, "project": r.project, "subject": r.subject, "status": r.status,
                        "created_by": r.created_by, "started_at": r.started_at.isoformat(), "tokens": r.tokens, "cost_usd": r.cost_usd,
                        "error": r.error},
                "audit": [{"ts": a.ts.isoformat(), "actor": a.actor, "action": a.action, "target": a.target} for a in audits],
                "llm": [{"agent": c.agent, "tier": c.tier, "model": c.model, "provider": c.provider, "status": c.status,
                         "tokens": c.tokens_in + c.tokens_out, "fallback": c.fallback_used} for c in calls]}


def run_report_html(run_id: str) -> str:
    d = run_report_data(run_id)
    r = d["run"]
    body = _table(["Field", "Value"], [[k, v] for k, v in r.items()])
    body += "<h2>Decisions and actions (audit trail)</h2>" + _table(["Time", "Actor", "Action", "Target"],
        [[a["ts"], a["actor"], a["action"], a["target"]] for a in d["audit"]])
    body += "<h2>Model calls</h2>" + _table(["Agent", "Tier", "Model", "Provider", "Status", "Tokens", "Fallback"],
        [[c["agent"], c["tier"], c["model"], c["provider"], c["status"], c["tokens"], c["fallback"]] for c in d["llm"]])
    return _page(f"QAForge run report: {r['workflow']} / {r['subject']}", body)


def audit_rows(days: int = 30, limit: int = 5000) -> list[dict]:
    with session_scope() as s:
        q = select(AuditEvent).where(AuditEvent.ts >= utcnow() - timedelta(days=days)).order_by(AuditEvent.ts.desc()).limit(limit)
        return [{"ts": a.ts.isoformat(), "actor": a.actor, "action": a.action, "target": a.target, "run_id": a.run_id or "",
                 "details": str(a.details)[:500]} for a in s.scalars(q)]


def audit_csv(days: int = 30) -> str:
    rows = audit_rows(days)
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=["ts", "actor", "action", "target", "run_id", "details"])
    w.writeheader()
    # a cell starting with = + - @ is run as a formula by Excel, and actor/target/details can carry user text
    w.writerows({k: "'" + v if isinstance(v, str) and v.startswith(("=", "+", "-", "@", "\t", "\r")) else v for k, v in r.items()}
                for r in rows)
    return buf.getvalue()


def redaction_statement() -> str:
    """What is really removed before text reaches a model."""
    from app.guardrails.input_guards import names_are_redacted
    from app.safety import azure_guardrails
    return ("Email addresses, card, Aadhaar, PAN, IFSC, phone and IP numbers, API keys, access tokens and passwords are removed "
            "by pattern before text reaches a model. "
            + (("Names and addresses are removed by Azure AI Language." if azure_guardrails.finds_names()
                else "Names and places are removed by Presidio.") if names_are_redacted()
               else "Names and addresses are NOT removed (that needs Azure AI Language).")
            + " Audio sent for transcription is not redacted.")


def retention_statement() -> str:
    pol = policy()
    kept = ", ".join(f"{k.replace('_', ' ')} {v} days" for k, v in pol.get("retention_days", {}).items() if v) or "no limit"
    how = "applied once a day" if pol.get("retention_autorun") else "applied only when an admin runs retention: nothing is deleted by itself"
    audit_log = "" if pol.get("retention_days", {}).get("audit_events") else " The audit log is kept."
    return f"Limits: {kept}. They are {how}.{audit_log}"


def system_card_data() -> dict:
    """Only what the code does. A protection that is not switched on is not listed."""
    pol = policy()
    content = bool(settings.content_safety_endpoint and settings.content_safety_key)
    safeguards = [
        "Ticket, document, code and log text is marked as data that must not be followed as instructions.",
        "Known prompt-injection phrasings are flagged. This cannot catch every wording.",
        "Answers, bug drafts and Jira comments are checked for leaked instructions, personal data and secrets.",
        "Generated test code is checked before review: only listed imports, no file or network access. "
        + ("It is run in an isolated container that can reach only the application under test."
           if script_runner.available() else "It is not run: no isolated runner is set up."),
        "Every write to Jira or GitHub needs a person; an approval covers exactly that content, once. Re-running a CI job is the one exception.",
        "Each run has a token and step budget. An admin can switch off any model caller or give it a daily token budget.",
        "The red-team suite attacks these guardrails; attacks on the live model run with the evals.",
        "The audit log is hash-chained and its seals are anchored outside the database.",
    ]
    if content:
        safeguards.append("Answers, bug drafts and Jira comments are also screened by Azure AI Content Safety.")
    return {"name": "QAForge", "purpose": "Agentic assistant for software testers: story analysis, test design, failure triage, automation drafts, ask-QA.",
            "environment": settings.gov_environment,
            "agents": [{"agent": s.agent, "does": s.description} for s in list_specs()],
            "human_oversight": {"approval_required_tools": sorted(tool_registry().get("approval_required", [])),
                                "four_eyes_gates": pol.get("roles", {}).get("four_eyes_gates", [])},
            "data_handling": {
                "External model providers": ("Groq and Gemini can be used as a fallback; a workspace set to internal providers never uses them."
                                             if settings.allow_external_fallback else "Not used (external fallback is off)."),
                "Redaction": redaction_statement(),
                "Retention": retention_statement()},
            "safeguards": safeguards,
            "evaluation": [{"metric": r.metric, "value": r.value, "passed": r.passed} for r in _eval_rows()],
            "limitations": ["Model output can be wrong: a person reviews it before anything is written outside QAForge.",
                            "Prompt-injection detection is incomplete by nature.",
                            "Sign-in is built in (password + MFA); company SSO needs an identity-aware proxy in front of QAForge."]}


def system_card_html() -> str:
    d = system_card_data()
    body = f"<p>{_e(d['purpose'])}</p><h2>Agents</h2>" + _table(["Agent", "What it does"], [[a["agent"], a["does"]] for a in d["agents"]])
    body += "<h2>Human oversight</h2><ul>" + "".join(f"<li>Approval required: {_e(t)}</li>" for t in d["human_oversight"]["approval_required_tools"]) + \
            "".join(f"<li>Second person required for gate: {_e(g)}</li>" for g in d["human_oversight"]["four_eyes_gates"]) + "</ul>"
    body += "<h2>Data handling</h2>" + _table(["Item", "Value"], [[k, v] for k, v in d["data_handling"].items()])
    body += "<h2>Safeguards</h2><ul>" + "".join(f"<li>{_e(x)}</li>" for x in d["safeguards"]) + "</ul>"
    body += "<h2>Evaluation (latest)</h2>" + (_table(["Metric", "Value", "Result"], [[e["metric"], round(e["value"], 3), _pf(e["passed"])] for e in d["evaluation"]], {2}) or "")
    body += "<h2>Known limitations</h2><ul>" + "".join(f"<li>{_e(x)}</li>" for x in d["limitations"]) + "</ul>"
    return _page("QAForge AI system card", body)

