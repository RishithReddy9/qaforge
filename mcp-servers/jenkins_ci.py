"""Real Jenkins MCP server (Jenkins JSON API + JUnit test reports + archived artifacts).

Same tool names and shapes as ci_mock.py. Run ids look like 'shoppay-ui-tests#12'.
Evidence per failed test: JUnit error + stack trace, pass/fail history across builds, and the DOM snapshot the
sample-app conftest archives for every test (reports/dom/<test>.html) from this build and the last passing one.

Env: JENKINS_URL (http://localhost:8080), JENKINS_USER, JENKINS_API_TOKEN, JENKINS_JOB (shoppay-ui-tests)
"""
from __future__ import annotations

import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import STATE_DIR, workspace_tools, ws_is_default, ws_value  # noqa: E402
from _http import Api, ApiError, safe_tools  # noqa: E402
from mcp.server.mcpserver import MCPServer  # noqa: E402

app = MCPServer("jenkins")
safe_tools(app)
workspace_tools(app)
QUARANTINE = STATE_DIR / "quarantine.json"
_api: Api | None = None


def api() -> Api:
    global _api
    if _api is None:
        _api = Api(os.getenv("JENKINS_URL", "http://localhost:8080"), os.getenv("JENKINS_USER", ""),
                   os.getenv("JENKINS_API_TOKEN", ""))
    return _api


def _job_path(job: str) -> str:
    return "".join(f"/job/{p}" for p in job.split("/"))


def current_job() -> str:
    """The default workspace uses JENKINS_JOB; another workspace uses the job named in its 'workflow' field."""
    job = os.getenv("JENKINS_JOB", "shoppay-ui-tests") if ws_is_default() else ws_value("github_workflow", "")
    if not job:
        raise ApiError("this workspace has no Jenkins job (set it in the workspace's workflow field)")
    return job


def _split(run_id: str) -> tuple[str, int]:
    job, _, num = run_id.rpartition("#")
    if job and not ws_is_default() and job != current_job():
        raise ApiError(f"{run_id} belongs to another workspace's job")
    return (job or current_job()), int(num)


def _test_name(case: dict) -> str:
    return re.sub(r"\[.*\]$", "", case.get("name", ""))  # drop pytest-playwright's [chromium] suffix


def _status(s: str) -> str:
    return {"PASSED": "passed", "FIXED": "passed", "FAILED": "failed", "REGRESSION": "failed"}.get(s, "skipped")


def builds(job: str = "", limit: int = 10) -> list[dict]:
    job = job or current_job()
    res = api().get(f"{_job_path(job)}/api/json", params={"tree": f"builds[number,result,timestamp,building,url]{{0,{limit}}}"})
    return res.get("builds", [])


def report(job: str, num: int) -> list[dict]:
    try:
        rep = api().get(f"{_job_path(job)}/{num}/testReport/api/json")
    except ApiError:
        return []
    cases = []
    for suite in rep.get("suites", []):
        cases += suite.get("cases", [])
    return cases


def _iso(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds")


def _run_status(result: str | None, building: bool) -> str:
    if building:
        return "running"
    return {"SUCCESS": "passed", "UNSTABLE": "failed", "FAILURE": "failed"}.get(result or "", (result or "unknown").lower())


def _artifact(job: str, num: int, path: str) -> str | None:
    try:
        r = api().request("GET", f"{_job_path(job)}/{num}/artifact/{path}", raw=True)
        return r.text
    except ApiError:
        return None


@app.tool()
def ci_list_runs(pipeline: str = "") -> dict:
    """List recent builds with pass/fail counts."""
    try:
        job = (pipeline or current_job()) if ws_is_default() else current_job()
        out = []
        for b in builds(job):
            cases = report(job, b["number"]) if not b.get("building") else []
            out.append({"id": f"{job}#{b['number']}", "pipeline": job, "status": _run_status(b.get("result"), b.get("building")),
                        "commit": "", "started_at": _iso(b["timestamp"]), "total": len(cases),
                        "failed": [_test_name(c) for c in cases if _status(c.get("status")) == "failed"]})
        return {"runs": out}
    except ApiError as e:
        return {"error": str(e), "runs": []}


@app.tool()
def ci_get_run(run_id: str) -> dict:
    """Get a build with every test result."""
    job, num = _split(run_id)
    try:
        b = api().get(f"{_job_path(job)}/{num}/api/json", params={"tree": "number,result,timestamp,building,url"})
    except ApiError as e:
        return {"error": str(e)}
    results = [{"test": _test_name(c), "status": _status(c.get("status")), "duration_ms": int((c.get("duration") or 0) * 1000),
                "error": (c.get("errorDetails") or "")[:1000]} for c in report(job, num)]
    return {"id": run_id, "pipeline": job, "status": _run_status(b.get("result"), b.get("building")), "commit": "",
            "started_at": _iso(b["timestamp"]), "url": b.get("url"), "results": results}


def _history(job: str, test: str, upto: int, limit: int = 6) -> list[str]:
    hist = []
    for b in sorted(builds(job, 20), key=lambda x: x["number"]):
        if b["number"] > upto or (b.get("building") and b["number"] != upto):
            continue
        for c in report(job, b["number"]):
            if _test_name(c) == test:
                hist.append(_status(c.get("status")))
    return hist[-limit:]


@app.tool()
def ci_get_test_evidence(run_id: str, test: str) -> dict:
    """Error, stack trace, history and DOM snapshots (this build + last passing build) for one test."""
    job, num = _split(run_id)
    case = next((c for c in report(job, num) if _test_name(c) == test), None)
    if case is None:
        return {"error": f"{test} not found in {run_id}"}
    dom_after = _artifact(job, num, f"reports/dom/{test}.html")
    dom_before = None
    for b in sorted(builds(job, 20), key=lambda x: -x["number"]):
        if b["number"] >= num:
            continue
        prev = next((c for c in report(job, b["number"]) if _test_name(c) == test), None)
        if prev and _status(prev.get("status")) == "passed":
            dom_before = _artifact(job, b["number"], f"reports/dom/{test}.html")
            break
    trace = case.get("errorStackTrace") or ""
    return {"test": test, "status": _status(case.get("status")), "error": case.get("errorDetails") or trace[:300],
            "log_tail": trace[-2000:], "history": _history(job, test, num), "retries": 1,
            "dom_before": dom_before, "dom_after": dom_after,
            "screenshot": f"{api().base}{_job_path(job)}/{num}/artifact/reports/"}


@app.tool()
def ci_get_test_history(test: str, limit: int = 10) -> dict:
    """Pass/fail history of a test across builds (oldest first)."""
    try:
        latest = max((b["number"] for b in builds()), default=0)
        return {"test": test, "history": _history(current_job(), test, latest, limit)}
    except ApiError as e:
        return {"error": str(e), "history": []}


@app.tool()
def ci_rerun_job(run_id: str, reason: str = "") -> dict:
    """Trigger a new build of the job (reversible, autonomy L3)."""
    job, _ = _split(run_id) if "#" in run_id else (current_job(), 0)
    try:
        api().post(f"{_job_path(job)}/build")
        return {"ok": True, "queued": job, "reason": reason}
    except ApiError as e:
        return {"error": str(e)}


@app.tool()
def ci_get_coverage(run_id: str) -> dict:
    """The coverage file a build archived (reports/coverage.xml or reports/lcov.info). Empty content = none."""
    job, num = _split(run_id)
    for path, fmt in (("reports/coverage.xml", "cobertura"), ("reports/lcov.info", "lcov")):
        text = _artifact(job, num, path)
        if text and len(text) <= 8_000_000:
            return {"format": fmt, "content": text}
    return {"format": "", "content": ""}


@app.tool()
def ci_quarantine_test(test: str, reason: str = "") -> dict:
    """Quarantine a flaky test: recorded in data/mock_state/quarantine.json; the sample app's conftest skips
    tests listed there (QAFORGE_QUARANTINE_FILE) so they no longer block the pipeline."""
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    items = json.loads(QUARANTINE.read_text(encoding="utf-8")) if QUARANTINE.exists() else {}
    items[test] = {"reason": reason, "since": datetime.now().isoformat(timespec="seconds")}
    QUARANTINE.write_text(json.dumps(items, indent=2), encoding="utf-8")
    return {"ok": True, "quarantined": sorted(items)}


if __name__ == "__main__":
    app.run()
