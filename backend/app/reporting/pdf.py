"""One PDF layout for every report. A report is a title, a line of metadata and a list of sections:
{title, note, headers, rows, widths} where widths are relative column widths."""
from __future__ import annotations

import io
from typing import Any
from xml.sax.saxutils import escape


def pass_fail(ok: Any) -> str:
    return "PASS" if ok else "FAIL"


def section(title: str, headers: list[str], rows: list[list[Any]], widths: list[int], note: str = "", empty: str = "None.") -> dict:
    return {"title": title, "note": note if rows else (note or empty), "headers": headers, "rows": rows, "widths": widths}


def render(title: str, meta: str, sections: list[dict]) -> bytes:
    """Needs reportlab (in backend/requirements.txt). Every value is escaped."""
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
                            title=title[:120], author="QAForge")
    story: list = [para(title, styles["Title"]), para(meta, styles["Normal"])]
    for sec in sections:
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
