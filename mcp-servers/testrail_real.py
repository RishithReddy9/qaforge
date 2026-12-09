"""Real TestRail MCP server (TestRail API v2).

Same tool names and shapes as testrail_mock.py. Sections are used as modules (e.g. 'payments.refunds').
Env: TESTRAIL_URL (https://<you>.testrail.io), TESTRAIL_USER (email), TESTRAIL_API_KEY,
     TESTRAIL_PROJECT (project name, default ShopPay)
Enable the API first: TestRail → Administration → Site Settings → API → "Enable API".
"""
from __future__ import annotations

import os
import sys
from functools import lru_cache
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _http import Api, ApiError, safe_tools  # noqa: E402
from mcp.server.mcpserver import MCPServer  # noqa: E402

app = MCPServer("testrail")
safe_tools(app)
PROJECT_NAME = os.getenv("TESTRAIL_PROJECT", "ShopPay")
P_NAMES = {"P1": "critical", "P2": "high", "P3": "medium"}
_api: Api | None = None


def api() -> Api:
    global _api
    if _api is None:
        _api = Api(os.getenv("TESTRAIL_URL", ""), os.getenv("TESTRAIL_USER", ""), os.getenv("TESTRAIL_API_KEY", ""))
    return _api


def call(method: str, endpoint: str, body: dict | None = None):
    path = f"/index.php?/api/v2/{endpoint}"
    return api().request(method, path, json=body, headers={"Content-Type": "application/json"})


def get_all(endpoint: str, key: str) -> list:
    """Handles both paginated ({key: [...], _links: {next}}) and legacy (plain list) responses."""
    out, ep = [], endpoint
    while ep:
        res = call("GET", ep)
        if isinstance(res, list):
            return out + res
        out += res.get(key, [])
        nxt = (res.get("_links") or {}).get("next")
        ep = nxt.split("/api/v2/", 1)[1] if nxt else None
    return out


@lru_cache(maxsize=1)
def project() -> dict:
    for p in get_all("get_projects", "projects"):
        if p["name"].lower() == PROJECT_NAME.lower():
            return p
    raise ApiError(f"TestRail project '{PROJECT_NAME}' not found (run: python scripts/dev.py seed-real)")


@lru_cache(maxsize=1)
def suite_id() -> int | None:
    p = project()
    if p.get("suite_mode", 1) == 1:
        suites = call("GET", f"get_suites/{p['id']}")
        return suites[0]["id"] if isinstance(suites, list) and suites else None
    suites = call("GET", f"get_suites/{p['id']}")
    return suites[0]["id"] if suites else None


def _cases_ep() -> str:
    sid = suite_id()
    return f"get_cases/{project()['id']}" + (f"&suite_id={sid}" if sid else "")


@lru_cache(maxsize=1)
def priorities() -> tuple[dict, dict]:
    pr = call("GET", "get_priorities")
    by_name = {p["name"].lower(): p["id"] for p in pr}
    by_id = {}
    for p in pr:
        n = p["name"].lower()
        by_id[p["id"]] = "P1" if "crit" in n else "P2" if "high" in n else "P3"
    return by_name, by_id


@lru_cache(maxsize=1)
def text_template_id() -> int | None:
    try:
        for t in call("GET", f"get_templates/{project()['id']}"):
            if "text" in t["name"].lower():
                return t["id"]
    except ApiError:
        pass
    return None


def sections() -> dict[int, str]:
    sid = suite_id()
    ep = f"get_sections/{project()['id']}" + (f"&suite_id={sid}" if sid else "")
    return {s["id"]: s["name"] for s in get_all(ep, "sections")}


def section_for(name: str) -> int:
    for sid, n in sections().items():
        if n == name:
            return sid
    body = {"name": name}
    if suite_id():
        body["suite_id"] = suite_id()
    return call("POST", f"add_section/{project()['id']}", body)["id"]


def _norm(c: dict, secs: dict) -> dict:
    steps = c.get("custom_steps") or ""
    if not steps and c.get("custom_steps_separated"):
        steps = "\n".join(s.get("content", "") for s in c["custom_steps_separated"])
    return {"id": f"C{c['id']}", "title": c["title"], "module": secs.get(c.get("section_id"), ""),
            "priority": priorities()[1].get(c.get("priority_id"), "P2"),
            "steps": [s for s in steps.splitlines() if s.strip()] or ["See title"],
            "expected": c.get("custom_expected") or "", "refs": c.get("refs") or "",
            "source": "ai-approved" if "QAForge" in (c.get("refs") or "") else "human"}


@app.tool()
def testrail_search_cases(query: str = "", module: str = "", suite: str = "", limit: int = 250) -> dict:
    """Search existing test cases (module = section name)."""
    try:
        secs = sections()
        cases = [_norm(c, secs) for c in get_all(_cases_ep(), "cases")]
    except ApiError as e:
        return {"error": str(e), "cases": []}
    words = [w for w in query.lower().split() if len(w) > 2]
    out = [c for c in cases if (not module or c["module"].startswith(module))
           and (not words or all(w in c["title"].lower() for w in words))]
    return {"cases": out[:limit], "total": len(out)}


@app.tool()
def testrail_get_case(case_id: str) -> dict:
    """Get one test case."""
    try:
        return _norm(call("GET", f"get_case/{case_id.lstrip('C')}"), sections())
    except ApiError as e:
        return {"error": str(e)}


@app.tool()
def testrail_add_cases(cases: list[dict], suite: str = "", refs: str = "") -> dict:
    """Add approved test cases (one section per module). Requires human approval in QAForge."""
    created = []
    try:
        by_name, _ = priorities()
        tid = text_template_id()
        for c in cases:
            sec = section_for(c.get("module") or "QAForge")
            body = {"title": c["title"][:250], "refs": ",".join(x for x in [refs, "QAForge"] if x)[:250],
                    "custom_preconds": "\n".join(c.get("preconditions") or []),
                    "custom_steps": "\n".join(f"{i}. {s}" for i, s in enumerate(c.get("steps") or [], 1)),
                    "custom_expected": c.get("expected", "")}
            pid = by_name.get(P_NAMES.get(c.get("priority", "P2"), "medium"))
            if pid:
                body["priority_id"] = pid
            if tid:
                body["template_id"] = tid
            res = call("POST", f"add_case/{sec}", body)
            created.append({"id": f"C{res['id']}", "key": c.get("key") or c.get("case_key"), "title": c["title"]})
    except ApiError as e:
        return {"error": str(e), "created": created}
    return {"ok": True, "created": created}


@app.tool()
def testrail_get_runs() -> dict:
    """List test runs (summary)."""
    try:
        runs = get_all(f"get_runs/{project()['id']}", "runs")
        return {"runs": [{"id": r["id"], "name": r["name"], "passed": r.get("passed_count"),
                          "failed": r.get("failed_count"), "url": r.get("url")} for r in runs]}
    except ApiError as e:
        return {"error": str(e), "runs": []}


if __name__ == "__main__":
    app.run()
