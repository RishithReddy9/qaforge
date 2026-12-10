from __future__ import annotations

from fastapi import APIRouter, HTTPException
from fastapi.responses import HTMLResponse, PlainTextResponse, Response

from app.governance import release as releases
from app.reporting import evidence_pack, reports

router = APIRouter(prefix="/api/reports")


@router.get("/readiness")
def readiness_json() -> dict:
    return reports.readiness_report()


@router.get("/readiness.html", response_class=HTMLResponse)
def readiness_html() -> str:
    return reports.readiness_html()


@router.get("/system-card")
def card_json() -> dict:
    return reports.system_card_data()


@router.get("/system-card.html", response_class=HTMLResponse)
def card_html() -> str:
    return reports.system_card_html()


@router.get("/audit.csv", response_class=PlainTextResponse)
def audit_csv(days: int = 30) -> PlainTextResponse:
    return PlainTextResponse(reports.audit_csv(days), media_type="text/csv",
                             headers={"Content-Disposition": "attachment; filename=qaforge-audit.csv"})


def _pack(signoff: str, release: str, days: int) -> dict:
    """A signed-off pack is the frozen copy taken at sign-off. Without `signoff` it is built from the data as it is now."""
    if not signoff:
        return evidence_pack.collect(release.strip()[:80] or "unreleased", max(1, min(days, 365)))
    try:
        record = releases.get_signoff(signoff)
    except KeyError:
        raise HTTPException(404, "sign-off not found")
    return {**record["evidence"], "signoff": {k: v for k, v in record.items() if k != "evidence"}}


def _download(pack: dict, ext: str) -> dict:
    name = "".join(ch if ch.isascii() and (ch.isalnum() or ch in "._-") else "-" for ch in pack["release"])[:60]
    return {"Content-Disposition": f"attachment; filename=qaforge-evidence-{name}.{ext}"}


@router.get("/evidence.html", response_class=HTMLResponse)
def evidence_html(signoff: str = "", release: str = "", days: int = 30) -> HTMLResponse:
    pack = _pack(signoff, release, days)
    return HTMLResponse(evidence_pack.to_html(pack), headers=_download(pack, "html"))


@router.get("/evidence.pdf")
def evidence_pdf(signoff: str = "", release: str = "", days: int = 30) -> Response:
    pack = _pack(signoff, release, days)
    try:
        data = evidence_pack.to_pdf(pack)
    except ImportError:
        raise HTTPException(501, "PDF export needs reportlab: pip install -r backend/requirements.txt")
    return Response(data, media_type="application/pdf", headers=_download(pack, "pdf"))


@router.get("/run/{run_id}")
def run_json(run_id: str) -> dict:
    try:
        return reports.run_report_data(run_id)
    except KeyError:
        raise HTTPException(404, "run not found")


@router.get("/run/{run_id}.html", response_class=HTMLResponse)
def run_html(run_id: str) -> str:
    try:
        return reports.run_report_html(run_id)
    except KeyError:
        raise HTTPException(404, "run not found")

