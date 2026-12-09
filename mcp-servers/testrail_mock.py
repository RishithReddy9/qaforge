"""Mock TestRail MCP server (system of record for test cases)."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import contains, load_state, save_state  # noqa: E402
from mcp.server.mcpserver import MCPServer  # noqa: E402

app = MCPServer("testrail-mock")
NAME = "testrail"


@app.tool()
def testrail_search_cases(query: str = "", module: str = "", suite: str = "Payments", limit: int = 100) -> dict:
    """Search existing test cases."""
    cases = load_state(NAME)["suites"].get(suite, [])
    out = [c for c in cases if (not module or c.get("module", "").startswith(module))
           and (not query or contains(c["title"], query))]
    return {"cases": out[:limit], "total": len(out)}


@app.tool()
def testrail_get_case(case_id: str) -> dict:
    """Get one test case."""
    for suite in load_state(NAME)["suites"].values():
        for c in suite:
            if c["id"] == case_id:
                return c
    return {"error": "not found"}


@app.tool()
def testrail_add_cases(cases: list[dict], suite: str = "Payments", refs: str = "") -> dict:
    """Add approved test cases. Requires human approval (enforced by the QAForge MCP gateway)."""
    s = load_state(NAME)
    created = []
    for c in cases:
        cid = f"C{s['next_id']}"
        s["next_id"] += 1
        s["suites"].setdefault(suite, []).append({**c, "id": cid, "refs": refs or c.get("refs", ""), "source": "ai-approved"})
        created.append({"id": cid, "key": c.get("key") or c.get("case_key"), "title": c.get("title")})
    save_state(NAME, s)
    return {"ok": True, "created": created}


@app.tool()
def testrail_get_runs() -> dict:
    """List test runs (summary)."""
    return {"runs": load_state(NAME).get("runs", [])}


if __name__ == "__main__":
    app.run()
