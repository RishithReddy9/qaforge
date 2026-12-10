"""PDF versions of the readiness report, the AI system card, a run report and the audit export (same data as the HTML)."""
from __future__ import annotations

from app.db.base import utcnow
from app.reporting import pdf, reports


def _meta() -> str:
    return f"Generated {utcnow().isoformat()}Z"


def _result(ok: bool) -> str:
    return "PASS" if ok else "FAIL"


def readiness() -> bytes:
    d = reports.readiness_report()
    rd, q = d["readiness"], d["quality"]
    return pdf.render("QAForge release readiness report", _meta(), [
        pdf.section("Compliance checks", ["Check", "Result", "Severity", "Detail"],
                    [[c["title"], _result(c["passed"]), c["severity"], c["detail"]] for c in rd["checks"]], [4, 1, 1, 5],
                    note=f"Verdict: {'READY' if rd['ready'] else 'NOT READY'}"),
        pdf.section("Evaluation scorecard (latest run)", ["Metric", "Value", "Threshold", "Result"],
                    [[e["metric"], round(e["value"], 3), e["threshold"], _result(e["passed"])] for e in d["evals"]], [5, 1, 1, 1],
                    empty="No eval run recorded."),
        pdf.section("Operations (last 30 days)", ["Measure", "Value"], [
            ["Workflow runs", q["runs_30d"]], ["By status", ", ".join(f"{k}: {v}" for k, v in q["runs_by_status"].items()) or "-"],
            ["LLM calls", q["llm_calls_30d"]], ["Tokens", q["tokens_30d"]], ["Cost (USD)", q["cost_usd_30d"]],
            ["Guardrail events", q["guardrail_events_30d"]], ["Approval decisions", q["approval_events_30d"]]], [3, 6]),
        pdf.section("Pending changes", ["Kind", "Name", "Since"], [[c["kind"], c["name"], c["ts"]] for c in d["pending_changes"]], [2, 5, 3]),
    ])


def system_card() -> bytes:
    d = reports.system_card_data()
    oversight = [["Approval required", t] for t in d["human_oversight"]["approval_required_tools"]] + \
                [["Second person required", g] for g in d["human_oversight"]["four_eyes_gates"]]
    return pdf.render("QAForge AI system card", _meta(), [
        pdf.section("Purpose", ["", ""], [["What it is for", d["purpose"]]], [2, 8]),
        pdf.section("Agents and autonomy", ["Agent", "Autonomy", "Policy maximum"],
                    [[a["agent"], a["autonomy"], a["max_allowed"]] for a in d["agents"]], [4, 2, 2]),
        pdf.section("Human oversight", ["Control", "Applies to"], oversight, [3, 7]),
        pdf.section("Data handling", ["Item", "Value"], [[k, v] for k, v in d["data_handling"].items()], [3, 7]),
        pdf.section("Safeguards", ["Safeguard"], [[x] for x in d["safeguards"]], [1]),
        pdf.section("Evaluation (latest)", ["Metric", "Value", "Result"],
                    [[e["metric"], round(e["value"], 3), _result(e["passed"])] for e in d["evaluation"]], [5, 1, 1], empty="No eval run recorded."),
        pdf.section("Known limitations", ["Limitation"], [[x] for x in d["limitations"]], [1]),
    ])


def run(run_id: str) -> bytes:
    d = reports.run_report_data(run_id)
    r = d["run"]
    return pdf.render(f"QAForge run report: {r['workflow']} / {r['subject']}", _meta(), [
        pdf.section("Run", ["Field", "Value"], [[k, v] for k, v in r.items()], [2, 7]),
        pdf.section("Decisions and actions (audit trail)", ["Time", "Actor", "Action", "Target"],
                    [[a["ts"][:19], a["actor"], a["action"], a["target"]] for a in d["audit"]], [3, 2, 3, 4]),
        pdf.section("Model calls", ["Agent", "Tier", "Model", "Provider", "Status", "Tokens", "Fallback"],
                    [[c["agent"], c["tier"], c["model"], c["provider"], c["status"], c["tokens"], c["fallback"]] for c in d["llm"]],
                    [3, 2, 4, 2, 1, 1, 1]),
    ])


def audit(days: int) -> bytes:
    rows = reports.audit_rows(days, 1000)
    return pdf.render("QAForge audit log", _meta(), [
        pdf.section("Audit events", ["Time (UTC)", "Actor", "Action", "Target", "Details"],
                    [[e["ts"][:19], e["actor"], e["action"], e["target"], e["details"][:200]] for e in rows], [3, 2, 3, 3, 6],
                    note=f"The newest {len(rows)} events of the last {days} days. The CSV export holds up to 5000.", empty="No events."),
    ])
