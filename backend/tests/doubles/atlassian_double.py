"""Jira + Confluence stand-in for the tests and evals: same tool names and shapes as mcp-servers/atlassian_cloud.py."""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "mcp-servers"))
from _common import workspace_tools, ws, ws_value  # noqa: E402
from _state import contains, load_state, save_state  # noqa: E402
from mcp.server.mcpserver import MCPServer  # noqa: E402

app = MCPServer("atlassian-mock")
workspace_tools(app)
NAME = "atlassian"


def _now() -> str:
    return datetime.now(timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds")


def _visible(issue: dict) -> bool:
    c = ws()
    return c is None or issue.get("project") == c.get("jira_project")


def _issue(s: dict, key: str) -> dict | None:
    i = s["issues"].get(key.upper())
    return i if i and _visible(i) else None


def _space() -> str:
    return ws_value("confluence_space", "CONFLUENCE_SPACE_KEY", "QA")


def _page_visible(page: dict) -> bool:
    return ws() is None or page.get("space", "QA") == _space()


def _since(item: dict, minutes: int) -> bool:
    """Incremental sync: only what changed in the last `minutes` (0 = everything)."""
    if not minutes:
        return True
    cutoff = (datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(minutes=minutes)).isoformat(timespec="seconds")
    return item.get("updated", "") >= cutoff


@app.tool()
def jira_get_issue(key: str) -> dict:
    """Get a Jira issue (story or bug) with acceptance criteria and comments."""
    return _issue(load_state(NAME), key) or {"error": f"Issue {key} not found"}


@app.tool()
def jira_search(query: str = "", type: str = "", module: str = "", status: str = "", limit: int = 50) -> dict:
    """Search issues by free text, type (Story/Bug), module prefix and status."""
    s = load_state(NAME)
    out = []
    for i in s["issues"].values():
        if not _visible(i):
            continue
        if type and i["type"].lower() != type.lower():
            continue
        if module and not i.get("module", "").startswith(module):
            continue
        if status and i.get("status", "").lower() != status.lower():
            continue
        if query and not contains(f"{i['key']} {i['summary']} {i.get('description', '')}", query):
            continue
        out.append({k: i.get(k) for k in ("key", "type", "summary", "status", "module", "priority")})
    return {"issues": out[:limit], "total": len(out)}


@app.tool()
def jira_list_all(project: str = "PAY", updated_since_minutes: int = 0) -> dict:
    """Issues in a project (used for sync). updated_since_minutes > 0 returns only recent changes."""
    s = load_state(NAME)
    project = (ws() or {}).get("jira_project") or project
    return {"issues": [{**i, "done": i.get("status") in ("Done", "Closed", "Resolved")} for i in s["issues"].values()
                       if i.get("project") == project and _since(i, updated_since_minutes)]}


@app.tool()
def jira_add_comment(key: str, body: str, author: str = "qaforge-bot") -> dict:
    """Add a comment to an issue."""
    s = load_state(NAME)
    issue = _issue(s, key)
    if not issue:
        return {"error": f"Issue {key} not found"}
    c = {"author": author, "body": body, "created": _now()}
    issue.setdefault("comments", []).append(c)
    issue["updated"] = _now()
    s.setdefault("comments_added", []).append({"key": key, **c})
    save_state(NAME, s)
    return {"ok": True, "key": key, "comment_count": len(issue["comments"])}


@app.tool()
def jira_create_issue(summary: str, description: str, type: str = "Bug", priority: str = "P2",
                      module: str = "", labels: list[str] | None = None, project: str = "PAY") -> dict:
    """Create a Jira issue (used by the Bug Reporter after human approval)."""
    s = load_state(NAME)
    project = (ws() or {}).get("jira_project") or project
    nums = [int(k.split("-")[1]) for k in s["issues"] if k.startswith("BUG-")]
    key = f"BUG-{max(nums) + 1 if nums else 1}" if type == "Bug" else f"{project}-{900 + len(s['issues'])}"
    s["issues"][key] = {"key": key, "type": type, "summary": summary, "description": description, "priority": priority,
                        "status": "Open", "module": module, "project": project, "labels": labels or [],
                        "comments": [], "acceptance_criteria": [], "links": {},
                        "created": _now(), "updated": _now()}
    save_state(NAME, s)
    return {"ok": True, "key": key}


@app.tool()
def jira_transition(key: str, status: str) -> dict:
    """Change an issue's status."""
    s = load_state(NAME)
    issue = _issue(s, key)
    if not issue:
        return {"error": "not found"}
    issue["status"], issue["updated"] = status, _now()
    save_state(NAME, s)
    return {"ok": True, "key": key, "status": status}


@app.tool()
def confluence_get_page(page_id: str) -> dict:
    """Get a Confluence page by id."""
    page = load_state(NAME)["confluence"].get(page_id)
    return page if page and _page_visible(page) else {"error": "not found"}


@app.tool()
def confluence_search(query: str = "", updated_since_minutes: int = 0) -> dict:
    """Search Confluence pages. updated_since_minutes > 0 returns only recently changed pages."""
    pages = load_state(NAME)["confluence"].values()
    if ws() is not None and not _space():
        return {"pages": []}
    return {"pages": [p for p in pages if _page_visible(p) and _since(p, updated_since_minutes)
                      and (not query or contains(p["title"] + " " + p["body"], query))]}


if __name__ == "__main__":
    app.run()
