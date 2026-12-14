"""Real cloud CI MCP server: GitHub Actions (REST API + the 'reports' artifact of each run).

New run IDs identify a GitHub run and attempt. Legacy workflow-name IDs still resolve within the repository.
Nothing has to be installed or reachable from the internet: the pipeline runs on GitHub's machines and QAForge *polls*
this API. Evidence per failed test comes from the artifact the workflow uploads: junit.xml + reports/dom/<test>.html
(a DOM snapshot of every test) for this run and the last passing run.

Quarantine: the quarantine list is committed to the repo as quarantine.json (the cloud runner cannot see local files).

Env: GITHUB_REPO (owner/name), GITHUB_ACTIONS_TOKEN (fine-grained PAT: Actions + Contents read/write),
     GITHUB_WORKFLOW (ui-tests.yml), GITHUB_BRANCH (main), GITHUB_API_URL (https://api.github.com; GitHub Enterprise ok)
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import re
import sys
import time
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime
from pathlib import Path
from collections import Counter

sys.path.insert(0, str(Path(__file__).parent))
from _common import STATE_DIR, workspace_tools, ws, ws_value  # noqa: E402
from _http import Api, ApiError, safe_tools  # noqa: E402
from mcp.server.mcpserver import MCPServer  # noqa: E402

app = MCPServer("github-actions")
safe_tools(app)
workspace_tools(app)
CACHE = STATE_DIR / "gha_cache"
GH_HEADERS = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
_api: Api | None = None
REPORT_LIMIT = 25_000_000
RUN_ARTIFACT_LIMIT = 100_000_000


def repo_slug() -> str:
    repo = ws_value("github_repo", "GITHUB_REPO").strip()
    key = (ws() or {}).get("key")
    workspace = f"workspace {key}" if key else "this workspace"
    if not repo:
        raise ApiError(f"Setup → Workspace: choose a GitHub repository for {workspace}.")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9._-]+", repo):
        raise ApiError(f"The GitHub repository for {workspace} must be in owner/name format.")
    return repo


def branch_name() -> str:
    branch = ws_value("github_branch", "GITHUB_BRANCH").strip()
    if not branch:
        raise ApiError("Setup → Workspace: choose the GitHub branch.")
    return branch


def api() -> Api:
    global _api
    if _api is None:
        _api = Api(os.getenv("GITHUB_API_URL", "https://api.github.com"), bearer=os.getenv("GITHUB_ACTIONS_TOKEN", ""))
    return _api


def gh(path: str, **kw):
    repo = repo_slug()
    return api().request(kw.pop("method", "GET"), f"/repos/{repo}{path}", headers={**GH_HEADERS, **kw.pop("headers", {})}, **kw)


def _test_name(name: str) -> str:
    return re.sub(r"\[.*\]$", "", name)  # drop pytest-playwright's [chromium] suffix


def _status(run: dict) -> str:
    if run.get("status") != "completed":
        return "running"
    return {"success": "passed", "failure": "failed", "timed_out": "failed", "cancelled": "cancelled"}.get(
        run.get("conclusion") or "", (run.get("conclusion") or "unknown"))


def _started(run: dict) -> str:
    return (run.get("run_started_at") or run.get("created_at") or "").replace("Z", "")


_runs_caches: dict = {}
_workflow_cache: dict = {}


def _pages(path: str, field: str) -> list[dict]:
    out = []
    for page in range(1, 101):
        items = gh(path, params={"per_page": 100, "page": page}).get(field, [])
        out.extend(items)
        if len(items) < 100:
            return out
    raise ApiError("GitHub pagination exceeded the supported limit")


def workflows() -> list[dict]:
    repo = repo_slug()
    at, items = _workflow_cache.get(repo, (0.0, []))
    if time.monotonic() - at >= 15 or repo not in _workflow_cache:
        items = _pages("/actions/workflows", "workflows")
        _workflow_cache[repo] = time.monotonic(), items
    return items


def runs(workflow: int, limit: int = 10) -> list[dict]:
    """Recent runs for one workflow, including PR branches."""
    c = _runs_caches.setdefault((repo_slug(), workflow), {"at": 0.0, "limit": 0, "runs": []})
    if time.time() - c["at"] < 15 and c["limit"] >= limit:
        return c["runs"][:limit]
    res = gh(f"/actions/workflows/{workflow}/runs", params={"per_page": limit})
    c.update(at=time.time(), limit=limit, runs=res.get("workflow_runs", []))
    return c["runs"][:limit]


def _find(run_id: str) -> dict | None:
    if m := re.fullmatch(r"gha:(\d+):(\d+)", run_id):
        return gh(f"/actions/runs/{m[1]}/attempts/{m[2]}")
    pipeline, _, number = run_id.rpartition("#")
    if not number.isdecimal():
        return None
    matches = [w for w in workflows() if Path(w["path"]).stem == pipeline]
    if len(matches) != 1:
        return None
    return next((r for r in runs(matches[0]["id"], 100) if r["run_number"] == int(number)), None)


def _run_info(run: dict) -> dict:
    path = (run.get("path") or "").partition("@")[0]
    return {"id": f"gha:{run['id']}:{run.get('run_attempt', 1)}", "workflow_id": run.get("workflow_id"),
            "pipeline": run.get("name") or Path(path).stem or "GitHub Actions", "workflow_path": path,
            "number": run.get("run_number"), "attempt": run.get("run_attempt", 1), "branch": run.get("head_branch") or "",
            "status": _status(run), "commit": run.get("head_sha") or "", "started_at": _started(run), "url": run.get("html_url")}


# ------------------------------------------------------------------ artifact (junit + DOM snapshots), cached
def _parse_junit(xml_text: str, artifact: str = "", report: str = "") -> list[dict]:
    out = []
    instances: Counter = Counter()
    root = ET.fromstring(xml_text)
    for element in root.iter():
        element.tag = element.tag.rsplit("}", 1)[-1]
    if root.tag not in ("testsuite", "testsuites"):
        return out
    for tc in root.iter("testcase"):
        fail = tc.find("failure") if tc.find("failure") is not None else tc.find("error")
        status = "failed" if fail is not None else "skipped" if tc.find("skipped") is not None else "passed"
        text = (fail.text or "") if fail is not None else ""
        name = tc.get("name", "Unnamed test")
        classname = tc.get("classname", "")
        signature = (artifact, report, classname, tc.get("file", ""), name)
        instances[signature] += 1
        identity = hashlib.sha256(json.dumps([*signature, instances[signature]]).encode()).hexdigest()[:16]
        try:
            duration = max(0, int(float(tc.get("time") or 0) * 1000))
        except (ValueError, OverflowError):
            duration = 0
        refs = set(re.findall(r"\[case:([\w-]+)\]", name, flags=re.I))
        refs.update(p.get("value", "") for p in tc.findall("./properties/property") if p.get("name") == "qaforge_case")
        out.append({"test": f"{_test_name(name)[:150]}::{identity}", "name": name[:300], "classname": classname[:200],
                    "artifact": artifact, "report": report, "file": tc.get("file", "")[:300], "case_refs": sorted(refs - {""}),
                    "status": status, "duration_ms": duration, "error": ((fail.get("message") if fail is not None else "") or text)[:1000], "trace": text[-2500:]})
    return out


def _cache_dir(run: dict) -> Path:
    scope = hashlib.sha256((os.getenv("GITHUB_API_URL", "https://api.github.com") + "/" + repo_slug().lower()).encode()).hexdigest()[:16]
    return CACHE / scope / f"{run['id']}-{run.get('run_attempt', 1)}"


def _attempt_artifacts(run: dict) -> list[dict]:
    start = _started(run)
    return [a for a in _pages(f"/actions/runs/{run['id']}/artifacts", "artifacts")
            if run.get("run_attempt", 1) == 1 or (start and a.get("created_at", "").removesuffix("Z") >= start)]


def _artifacts(run: dict) -> list[dict]:
    return [a for a in _attempt_artifacts(run) if not a.get("expired")]


def _no_results_reason(run: dict) -> str:
    """Why a finished run has no results: 'expired' when GitHub deleted every artifact it uploaded."""
    arts = _attempt_artifacts(run)
    return "expired" if arts and all(a.get("expired") for a in arts) else "no_report"


def _results(run: dict) -> list[dict]:
    """Test results of a finished run (downloaded once, then cached on disk). Empty when no artifact exists."""
    if run.get("status") != "completed":
        return []
    d = _cache_dir(run)
    done = d / "results.json"
    if done.exists() and (time.time() - done.stat().st_mtime < 120 or done.stat().st_size > 2):
        return json.loads(done.read_text(encoding="utf-8"))
    results: list[dict] = []
    total = 0
    for art in sorted(_artifacts(run), key=lambda item: not item["name"].lower().startswith(("report", "junit", "test-result"))):
        artifact = art["name"]
        size = art.get("size_in_bytes", 0) or 0
        if size > REPORT_LIMIT or total + size > RUN_ARTIFACT_LIMIT:
            continue
        total += size
        try:
            with zipfile.ZipFile(io.BytesIO(gh(f"/actions/artifacts/{int(art['id'])}/zip", raw=True).content)) as z:
                for info in z.infolist():
                    name = info.filename
                    if info.file_size > 8_000_000 or not name.lower().endswith((".xml", ".html")):
                        continue
                    if name.lower().endswith(".xml"):
                        try:
                            results.extend(_parse_junit(z.read(info).decode("utf-8", "replace"), artifact, name))
                        except ET.ParseError:
                            if Path(name).stem.lower().startswith(("junit", "test-results", "test-report")):
                                raise
                    elif "/dom/" in "/" + name and name.endswith(".html"):
                        dom = d / _dom_key(artifact)
                        dom.mkdir(parents=True, exist_ok=True)
                        (dom / Path(name).name).write_bytes(z.read(info))
        except (zipfile.BadZipFile, ET.ParseError, OSError) as error:
            raise ApiError(f"Could not read test artifact {artifact}: {type(error).__name__}") from None
    d.mkdir(parents=True, exist_ok=True)
    pending = done.with_suffix(".tmp")
    pending.write_text(json.dumps(results), encoding="utf-8")
    pending.replace(done)
    return results


def _dom_key(artifact: str) -> str:
    return hashlib.sha256(artifact.encode()).hexdigest()[:16]


def _dom(run: dict, test: dict) -> str | None:
    name = _test_name(test["name"])
    if not re.fullmatch(r"[\w.-]{1,200}", name):
        return None
    p = _cache_dir(run) / _dom_key(test["artifact"]) / f"{name}.html"
    return p.read_text(encoding="utf-8", errors="replace") if p.exists() else None


# ------------------------------------------------------------------------------------------------- tools
@app.tool()
def ci_list_runs(pipeline: str = "") -> dict:
    """Discover every workflow and list recent runs, even when they publish no test results."""
    try:
        out, inventory, errors = [], [], []
        for workflow in workflows():
            path = workflow["path"]
            if pipeline and pipeline not in (workflow.get("name"), path, Path(path).stem, str(workflow["id"])):
                continue
            row = {"id": workflow["id"], "name": workflow.get("name") or Path(path).stem, "path": path,
                   "state": workflow.get("state"), "url": workflow.get("html_url"), "latest": None}
            inventory.append(row)
            try:
                recent = [_run_info(run) for run in runs(workflow["id"], 8)]
            except ApiError as error:
                errors.append(f"{path}: {error}")
                continue
            if recent:
                row["latest"] = recent[0]
            out.extend(recent)
        return {"runs": sorted(out, key=lambda row: row["started_at"], reverse=True), "workflows": inventory, "errors": errors}
    except ApiError as e:
        return {"error": str(e), "runs": []}


@app.tool()
def ci_get_run(run_id: str) -> dict:
    """Get a run with every test result."""
    try:
        r = _find(run_id)
        if r is None:
            return {"error": f"{run_id} was not found in this repository"}
        results = [{k: v for k, v in t.items() if k != "trace"} for t in _results(r)]
        return {**_run_info(r), "id": run_id, "results": results,
                "evidence": "reported" if results else "pending" if _status(r) == "running" else _no_results_reason(r)}
    except ApiError as e:
        return {"error": str(e)}


def _matches(test: str, row: dict) -> bool:
    return row["test"] == test or ("::" not in test and _test_name(row["name"]) == test)


def _history(workflow_id: int, test: str, upto: int, limit: int = 6) -> list[str]:
    hist = []
    for r in sorted(runs(workflow_id, 20), key=lambda x: x["run_number"]):
        if r["run_number"] > upto:
            continue
        t = next((t for t in _results(r) if _matches(test, t)), None)
        if t:
            hist.append(t["status"])
    return hist[-limit:]


@app.tool()
def ci_get_test_evidence(run_id: str, test: str) -> dict:
    """Error, stack trace, history and DOM snapshots (this run + last passing run) for one test."""
    try:
        r = _find(run_id)
        if r is None:
            return {"error": f"{run_id} not found"}
        t = next((t for t in _results(r) if _matches(test, t)), None)
        if t is None:
            return {"error": f"{test} not found in {run_id} (artifact missing or expired — GitHub keeps it 7 days here)"}
        dom_before = None
        for prev in sorted(runs(r["workflow_id"], 20), key=lambda x: -x["run_number"]):
            if prev["run_number"] >= r["run_number"]:
                continue
            pt = next((x for x in _results(prev) if _matches(test, x)), None)
            if pt and pt["status"] == "passed":
                dom_before = _dom(prev, pt)
                break
        return {"test": t["name"], "commit": r.get("head_sha", ""), "status": t["status"], "error": t["error"], "log_tail": t["trace"],
                "history": _history(r["workflow_id"], test, r["run_number"]), "retries": r.get("run_attempt", 1) - 1, "dom_before": dom_before,
                "dom_after": _dom(r, t), "screenshot": r.get("html_url")}
    except ApiError as e:
        return {"error": str(e)}


@app.tool()
def ci_get_test_history(test: str, limit: int = 10, run_id: str = "") -> dict:
    """Pass/fail history from the test's workflow (oldest first)."""
    try:
        run = _find(run_id) if run_id else None
        return {"test": test, "history": _history(run["workflow_id"], test, run["run_number"], limit) if run else []}
    except ApiError as e:
        return {"error": str(e), "history": []}


@app.tool()
def ci_rerun_job(run_id: str, reason: str = "", tests: list[str] | None = None, latest_revision: bool = False) -> dict:
    """Rerun the originating workflow. A fixed-bug retest can dispatch that workflow on the configured branch."""
    try:
        run = _find(run_id)
        if not run:
            return {"error": f"{run_id} was not found in this repository"}
        if not _results(run):
            return {"error": "This run has no test report. QAForge only reruns workflows with test evidence."}
        if latest_revision:
            gh(f"/actions/workflows/{run['workflow_id']}/dispatches", method="POST", json={"ref": branch_name()}, raw=True)
            note = f"Queued {run['name']} on {branch_name()}. The workflow controls which tests run."
        else:
            receipt = _cache_dir(run) / "rerun-requested"
            if receipt.exists():
                return {"ok": True, "queued": run["name"], "note": "A rerun was already queued for this attempt."}
            head = gh(f"/actions/runs/{run['id']}")
            if head.get("run_attempt", 1) != run.get("run_attempt", 1):
                return {"error": "A newer attempt already exists for this workflow run."}
            gh(f"/actions/runs/{run['id']}/rerun-failed-jobs", method="POST", raw=True)
            receipt.touch()
            note = f"Queued failed jobs from {run['name']} at the same revision."
        _runs_caches.clear()
        return {"ok": True, "queued": run["name"], "reason": reason, "ran_everything": latest_revision, "note": note}
    except ApiError as e:
        return {"error": str(e)}


@app.tool()
def ci_quarantine_test(test: str, reason: str = "") -> dict:
    """Quarantine a flaky test: commits it to quarantine.json in the repo; the sample app's conftest skips listed tests,
    so the next run no longer fails because of it. Reversible: delete the entry (or the file) in GitHub. Needs approval."""
    try:
        path, sha, items = "quarantine.json", None, {}
        try:
            cur = gh(f"/contents/{path}", params={"ref": branch_name()})
            sha, items = cur["sha"], json.loads(base64.b64decode(cur["content"]).decode("utf-8") or "{}")
        except ApiError as e:
            if "404" not in str(e):
                raise
        items[test] = {"reason": reason[:200], "since": datetime.now().isoformat(timespec="seconds")}
        body = {"message": f"QAForge: quarantine flaky test {test}", "branch": branch_name(),
                "content": base64.b64encode(json.dumps(items, indent=2).encode()).decode()}
        if sha:
            body["sha"] = sha
        gh(f"/contents/{path}", method="PUT", json=body, raw=True)
        return {"ok": True, "quarantined": sorted(items), "file": path, "branch": branch_name()}
    except ApiError as e:
        return {"error": str(e)}


MAX_COVERAGE_BYTES = 8_000_000


@app.tool()
def ci_get_coverage(run_id: str) -> dict:
    """Download the coverage file a run published: coverage.xml (Cobertura) or lcov.info, from the 'reports' or
    'coverage' artifact. Empty content = the run published none."""
    try:
        r = _find(run_id)
        if r is None or r.get("status") != "completed":
            return {"format": "", "content": ""}
        arts = _artifacts(r)
        for art in [a for a in arts if a["name"].lower().startswith(("coverage", "report")) and a.get("size_in_bytes", 0) <= 25_000_000]:
            z = zipfile.ZipFile(io.BytesIO(gh(f"/actions/artifacts/{int(art['id'])}/zip", raw=True).content))
            for info in z.infolist():
                base = info.filename.rsplit("/", 1)[-1].lower()
                fmt = "cobertura" if base in ("coverage.xml", "cobertura.xml", "cobertura-coverage.xml") else "lcov" if base in ("lcov.info", "coverage.lcov") else ""
                if fmt and info.file_size <= MAX_COVERAGE_BYTES:
                    return {"format": fmt, "content": z.read(info).decode("utf-8", "replace")}
        return {"format": "", "content": ""}
    except (ApiError, zipfile.BadZipFile) as e:
        return {"error": str(e)}


if __name__ == "__main__":
    app.run()
