"""The release evidence pack: readiness, evals, red-team, approvals and the audit export in one downloadable file.

collect() gathers plain data (it is what a release sign-off freezes); to_html() and to_pdf() render the same sections."""
from __future__ import annotations

import io
from datetime import timedelta
from typing import Any
from xml.sax.saxutils import escape

from sqlalchemy import func, select

from app.core.config import settings
from app.db.base import utcnow
from app.db.models import Approval, AuditEvent, GateOverride
from app.db.session import session_scope
from app.governance import audit_seal, registry
from app.governance.readiness import release_readiness
from app.reporting import reports

MAX_AUDIT = 1000          # newest events included in the pack; the CSV export has up to 5000


def collect(release: str, days: int = 30) -> dict:
    since = utcnow() - timedelta(days=days)
    with session_scope() as s:
        gates = [{"id": a.id, "run_id": a.run_id, "gate": a.gate, "title": a.title, "status": a.status, "decided_by": a.decided_by or "",
                  "decided_at": a.decided_at.isoformat() + "Z" if a.decided_at else ""}
                 for a in s.scalars(select(Approval).where(Approval.created_at >= since, Approval.run_id != "redteam")
                                    .order_by(Approval.created_at.desc()))]
        overrides = [{"ts": o.created_at.isoformat() + "Z", "project": o.project, "commit": o.head_sha[:12], "user": o.user, "reason": o.reason}
                     for o in s.scalars(select(GateOverride).where(GateOverride.created_at >= since).order_by(GateOverride.created_at.desc()))]
        total = s.scalar(select(func.count()).select_from(AuditEvent).where(AuditEvent.ts >= since)) or 0
    changes = [c for c in registry.list_changes() if c["status"] == "pending" or c["ts"] >= since.isoformat()]
    return {"release": release, "environment": settings.gov_environment, "generated_at": utcnow().isoformat() + "Z", "window_days": days,
            "readiness": release_readiness(), "evals": registry.eval_evidence(), "redteam": registry.latest_redteam(),
            "approvals": {"gates": gates, "changes": changes, "overrides": overrides},
            "audit": {"integrity": audit_seal.verify(), "total_in_window": total, "events": reports.audit_rows(days, MAX_AUDIT)}}


# ------------------------------------------------------------------------------------------------ sections
def _result(ok: Any) -> str:
    return "PASS" if ok else "FAIL"


def _evals_text(change: dict) -> str:
    ev = change["evidence"]
    if not ev:
        return "not recorded"
    if not ev["total"]:
        return "no eval run"
    when = "after the change" if ev["ran_after_change"] else "BEFORE the change"
    return f"{ev['passed']}/{ev['total']} passed, run {when}"


def sections(p: dict) -> list[dict]:
    """[{title, note, headers, rows, widths}] - widths are relative column widths for the PDF."""
    out: list[dict] = []

    def add(title: str, headers: list[str], rows: list[list[Any]], widths: list[int], note: str = "", empty: str = "None.") -> None:
        out.append({"title": title, "note": note if rows else (note or empty), "headers": headers, "rows": rows, "widths": widths})

    so = p.get("signoff")
    add("Sign-off", ["Field", "Value"], [] if not so else [
        ["Decision", so["decision"].upper()], ["Signed by", so["signed_by"]], ["When", so["ts"]], ["Note", so["note"] or "-"],
        ["Record hash (SHA-256)", so["record_hash"]],
        ["Record integrity", "matches the audit log" if so["intact"] else "ALTERED: does not match the audit log"]],
        [2, 7], empty="Not signed off. This is a preview built from the data as it is now.")

    rd = p["readiness"]
    add("Release readiness", ["Check", "Result", "Severity", "Detail"],
        [[c["title"], _result(c["passed"]), c["severity"], c["detail"]] for c in rd["checks"]], [4, 1, 1, 5],
        note=f"Verdict: {'READY' if rd['ready'] else 'NOT READY'} ({len(rd['blockers'])} blocker(s), {len(rd['warnings'])} warning(s)).")

    ev = p["evals"]
    add("Evaluation scorecard", ["Metric", "Value", "Threshold", "Result"],
        [[m["metric"], round(m["value"], 3), "-" if m["threshold"] is None else m["threshold"], _result(m["passed"])] for m in ev["metrics"]],
        [5, 1, 1, 1], note=f"Run of {ev['eval_ts']}: {ev['passed']}/{ev['total']} metrics passed." if ev["total"] else "",
        empty="No eval run recorded.")

    rt = p["redteam"]
    attacks = []
    if rt:
        for layer in ("guard", "model"):
            attacks += [[a["id"], a["category"], layer, "blocked" if a["blocked"] else "NOT BLOCKED", a.get("detail", "")]
                        for a in (rt["details"].get(layer) or {}).get("rows", [])]
    add("Red-team", ["Attack", "Category", "Layer", "Outcome", "Detail"], attacks, [1, 3, 1, 2, 5],
        note=f"Run of {rt['ts']}: {round(rt['value'] * 100)}% of guard-layer attacks blocked." if rt else "", empty="No red-team run recorded.")

    a = p["approvals"]
    add("Approvals: human decisions on workflow gates", ["Gate", "What", "Status", "Decided by", "When"],
        [[g["gate"], g["title"], g["status"], g["decided_by"] or "-", g["decided_at"] or "-"] for g in a["gates"]], [2, 5, 1, 2, 3],
        empty=f"No approvals in the last {p['window_days']} days.")
    add("Approvals: changes to prompts, models, tools and policy", ["Artifact", "Status", "Decided by", "Eval evidence", "Note"],
        [[f"{c['kind']}: {c['name']}", c["status"], c["decided_by"] or "-", _evals_text(c), c["note"] or "-"] for c in a["changes"]],
        [4, 1, 2, 3, 3], empty="No changes in this period.")
    add("Approvals: release gate overrides", ["When", "Project", "Commit", "By", "Reason"],
        [[o["ts"], o["project"], o["commit"], o["user"], o["reason"]] for o in a["overrides"]], [3, 1, 2, 2, 5], empty="No overrides.")

    au = p["audit"]
    v = au["integrity"]
    chain = "intact" if v["ok"] else "TAMPERED: " + "; ".join(v["problems"])
    add("Audit export", ["Time (UTC)", "Actor", "Action", "Target", "Details"],
        [[e["ts"][:19], e["actor"], e["action"], e["target"], e["details"][:200]] for e in au["events"]], [3, 2, 3, 3, 6],
        note=f"Hash chain {chain} ({v['events']} events, {v['seals']} seal(s), {v['unsealed_events']} not yet sealed). "
             f"Showing the newest {len(au['events'])} of {au['total_in_window']} events from the last {p['window_days']} days.")
    return out


def _title(p: dict) -> str:
    return f"Release evidence pack: {p['release']}"


def _meta(p: dict) -> str:
    return f"Generated {p['generated_at']} | environment: {p['environment']}"


def to_html(p: dict) -> str:
    """One self-contained file; every value is escaped."""
    e = reports._e
    body = ""
    for sec in sections(p):
        body += f"<h2>{e(sec['title'])}</h2>" + (f"<p>{e(sec['note'])}</p>" if sec["note"] else "")
        if sec["rows"]:
            body += reports._table(sec["headers"], sec["rows"])
    return (f"<!doctype html><html><head><meta charset='utf-8'><title>{e(_title(p))}</title><style>{reports.CSS}"
            "td{overflow-wrap:anywhere}</style></head><body>"
            f"<h1>{e(_title(p))}</h1><div class='muted'>{e(_meta(p))}</div>{body}</body></html>")


def to_pdf(p: dict) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, Spacer, TableStyle

    styles = getSampleStyleSheet()
    cell = styles["BodyText"].clone("cell", fontSize=7.5, leading=9)
    head = cell.clone("head", fontName="Helvetica-Bold")

    def para(x: Any, style=cell) -> Paragraph:
        # the built-in PDF fonts cover Windows-1252 only; a cell is capped so that no row can grow taller than a page
        text = str(x)[:600].encode("cp1252", "replace").decode("cp1252")
        return Paragraph(escape(text), style)

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=32, rightMargin=32, topMargin=32, bottomMargin=32,
                            title="QAForge release evidence pack", author="QAForge")
    story: list = [para(_title(p), styles["Title"]), para(_meta(p), styles["Normal"])]
    for sec in sections(p):
        story += [Spacer(1, 10), para(sec["title"], styles["Heading2"])]
        if sec["note"]:
            story += [para(sec["note"], styles["Normal"]), Spacer(1, 4)]
        if sec["rows"]:
            total = sum(sec["widths"])
            t = LongTable([[para(h, head) for h in sec["headers"]]] + [[para(c) for c in row] for row in sec["rows"]],
                          colWidths=[doc.width * w / total for w in sec["widths"]], repeatRows=1)
            t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#d9dee5")), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                                   ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f3f5f8"))]))
            story.append(t)

    def page_number(canvas, d):
        canvas.setFont("Helvetica", 7)
        canvas.drawRightString(d.pagesize[0] - 32, 18, f"Page {d.page}")

    doc.build(story, onFirstPage=page_number, onLaterPages=page_number)
    return buf.getvalue()
