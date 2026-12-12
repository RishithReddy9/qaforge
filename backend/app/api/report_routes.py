from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, Response

from app.evaluation import online
from app.governance import release as releases
from app.governance.roles import has_permission, require_role
from app.reporting import coverage_report, detail, evidence_pack, metrics, pdf, report_pdfs, reports
from app.workspaces import context as wsx
from app.workspaces import service as workspaces

router = APIRouter(prefix="/api/reports")


def _pdf(name: str, build, *args) -> Response:
    try:
        data = build(*args)
    except ImportError:
        raise HTTPException(501, "PDF export needs reportlab: pip install -r backend/requirements.txt")
    safe = "".join(ch if ch.isascii() and (ch.isalnum() or ch in "._-") else "-" for ch in name)[:80]
    return Response(data, media_type="application/pdf", headers={"Content-Disposition": f"attachment; filename={safe}.pdf"})


def _coverage(ws: str) -> dict:
    """A download link cannot send the workspace header, so it names the workspace; membership is checked either way."""
    return coverage_report.data(wsx.check(ws.strip().upper(), "No such workspace") if ws else wsx.current())


@router.get("/online-evals.pdf")
def online_evals_pdf(request: Request, ws: str = "", days: int = 30) -> Response:
    require_role(request, "admin_actions")
    project = wsx.check(ws.strip().upper(), "No such workspace") if ws else wsx.current()
    data = online.summary(project, max(1, min(days, 90)))
    judge = data["judge"]
    average = judge["average_relevancy"]
    sections = [
        pdf.section("Ask activity", ["Signal", "Count"], [[key.replace("_", " "), value] for key, value in data["ask"].items()], [3, 1]),
        pdf.section("Sampled quality", ["Status", "Samples"], [[key, value] for key, value in sorted(judge["counts"].items())], [3, 1],
                    note=f"Average answer relevancy {average:.1%}." if average is not None else "No answers scored for relevancy."),
        pdf.section("Agent workflows", ["Workflow", "Status", "Runs"],
                    [[row["workflow"], row["status"], row["count"]] for row in data["workflows"]], [3, 2, 1]),
        pdf.section("Test case draft decisions", ["Decision", "Count"], [list(row) for row in data["test_case_feedback"].items()], [3, 1]),
    ]
    return _pdf(f"qaforge-online-evals-{project}", pdf.render, "Online evaluations", f"Workspace {project} · last {data['days']} days", sections)


@router.get("/test-coverage")
def coverage_json(ws: str = "") -> dict:
    return _coverage(ws)


@router.get("/test-coverage.html", response_class=HTMLResponse)
def coverage_html(ws: str = "") -> str:
    return coverage_report.to_html(_coverage(ws))


@router.get("/test-coverage.pdf")
def coverage_pdf(ws: str = "") -> Response:
    d = _coverage(ws)
    return _pdf(f"qaforge-test-coverage-{d['project']}", coverage_report.to_pdf, d)


@router.get("/metrics")
def metrics_page(request: Request, days: int = 30) -> dict:
    """Everything the Metrics page shows. Cost, security and the Azure setup view are only included for an admin."""
    return metrics.build(wsx.current(), max(1, min(days, 90)), has_permission(request, "admin_actions"))


def _detail(name: str, request: Request, ws: str, story: str, ci_run: str, days: int) -> dict:
    """The detailed reports. Workspace ones need membership; security and cost need an admin."""
    if name not in detail.CATALOGUE:
        raise HTTPException(404, "no such report")
    _, _, permission, scoped = detail.CATALOGUE[name]
    if permission:
        require_role(request, permission)
    project = ""
    if scoped:
        project = wsx.check(ws.strip().upper(), "No such workspace") if ws else wsx.current()
    return detail.build(name, project=project, story=story[:40], ci_run=ci_run[:80], days=max(1, min(days, 365)))


@router.get("/detail/{name}.html", response_class=HTMLResponse)
def detail_html(name: str, request: Request, ws: str = "", story: str = "", ci_run: str = "", days: int = 30) -> str:
    return detail.to_html(_detail(name, request, ws, story, ci_run, days))


@router.get("/detail/{name}.pdf")
def detail_pdf(name: str, request: Request, ws: str = "", story: str = "", ci_run: str = "", days: int = 30) -> Response:
    r = _detail(name, request, ws, story, ci_run, days)
    return _pdf(f"qaforge-{name}-report", detail.to_pdf, r)


@router.get("/detail/{name}")
def detail_json(name: str, request: Request, ws: str = "", story: str = "", ci_run: str = "", days: int = 30) -> dict:
    r = _detail(name, request, ws, story, ci_run, days)
    scoped = detail.CATALOGUE[name][3]
    return {**r, "workspace": (ws.strip().upper() or wsx.current()) if scoped else ""}


@router.get("/readiness.pdf")
def readiness_pdf() -> Response:
    return _pdf("qaforge-readiness", report_pdfs.readiness)


@router.get("/system-card.pdf")
def card_pdf() -> Response:
    return _pdf("qaforge-system-card", report_pdfs.system_card)


@router.get("/audit.pdf")
def audit_pdf(request: Request, days: int = 30) -> Response:
    require_role(request, "admin_actions")
    return _pdf("qaforge-audit", report_pdfs.audit, max(1, min(days, 365)))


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
def audit_csv(request: Request, days: int = 30) -> PlainTextResponse:
    require_role(request, "admin_actions")
    return PlainTextResponse(reports.audit_csv(days), media_type="text/csv",
                             headers={"Content-Disposition": "attachment; filename=qaforge-audit.csv"})


def require_all_workspaces() -> None:
    """The evidence pack and the sign-off cover the whole installation, so they need access to every workspace."""
    acc = wsx.access()
    if acc is not None and not acc.everything and not set(workspaces.all_keys()) <= acc.keys:
        raise HTTPException(403, "The evidence pack covers every workspace; ask an admin, or be added to all of them.")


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
def evidence_html(request: Request, signoff: str = "", release: str = "", days: int = 30) -> HTMLResponse:
    require_role(request, "release_approvers")                # the pack includes the audit export
    require_all_workspaces()
    pack = _pack(signoff, release, days)
    return HTMLResponse(evidence_pack.to_html(pack), headers=_download(pack, "html"))


@router.get("/evidence.pdf")
def evidence_pdf(request: Request, signoff: str = "", release: str = "", days: int = 30) -> Response:
    require_role(request, "release_approvers")
    require_all_workspaces()
    pack = _pack(signoff, release, days)
    try:
        data = evidence_pack.to_pdf(pack)
    except ImportError:
        raise HTTPException(501, "PDF export needs reportlab: pip install -r backend/requirements.txt")
    return Response(data, media_type="application/pdf", headers=_download(pack, "pdf"))


@router.get("/run/{run_id}.html", response_class=HTMLResponse)
def run_html(run_id: str) -> str:
    run_json(run_id)                                          # membership check
    try:
        return reports.run_report_html(run_id)
    except KeyError:
        raise HTTPException(404, "run not found")


@router.get("/run/{run_id}.pdf")
def run_pdf(run_id: str) -> Response:
    run_json(run_id)                                          # membership check
    return _pdf(f"qaforge-run-{run_id}", report_pdfs.run, run_id)


@router.get("/run/{run_id}")
def run_json(run_id: str) -> dict:
    try:
        data = reports.run_report_data(run_id)
    except KeyError:
        raise HTTPException(404, "run not found")
    wsx.check(data["run"]["project"], "run not found")
    return data
