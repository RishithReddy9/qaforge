from __future__ import annotations

from fastapi import APIRouter, HTTPException
from fastapi.responses import HTMLResponse, PlainTextResponse

from app.reporting import reports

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


@router.get("/ai-test/{run_id}.html", response_class=HTMLResponse)
def ai_test_html(run_id: str) -> str:
    try:
        return reports.ai_test_report_html(run_id)
    except KeyError:
        raise HTTPException(404, "run not found")
