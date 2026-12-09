"""Mock Atlassian MCP server (Jira + Confluence). Mirrors the shape of the official Atlassian Rovo MCP
server so QAForge agents can switch to the real one with ATLASSIAN_MODE=real."""
from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import contains, load_state, save_state  # noqa: E402
from mcp.server.mcpserver import MCPServer  # noqa: E402

app = MCPServer("atlassian-mock")
NAME = "atlassian"


@app.tool()
def jira_get_issue(key: str) -> dict:
    """Get a Jira issue (story or bug) with acceptance criteria and comments."""
    s = load_state(NAME)
    issue = s["issues"].get(key.upper())
    return issue or {"error": f"Issue {key} not found"}


@app.tool()
def jira_search(query: str = "", type: str = "", module: str = "", status: str = "", limit: int = 50) -> dict:
    """Search issues by free text, type (Story/Bug), module prefix and status."""
    s = load_state(NAME)
    out = []
    for i in s["issues"].values():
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
def jira_list_all(project: str = "PAY") -> dict:
    """Return every issue in a project (used for RAG ingestion)."""
    s = load_state(NAME)
    return {"issues": [i for i in s["issues"].values() if i.get("project") == project]}


@app.tool()
def jira_add_comment(key: str, body: str, author: str = "qaforge-bot") -> dict:
    """Add a comment to an issue."""
    s = load_state(NAME)
    issue = s["issues"].get(key.upper())
    if not issue:
        return {"error": f"Issue {key} not found"}
    c = {"author": author, "body": body, "created": datetime.now().isoformat(timespec="seconds")}
    issue.setdefault("comments", []).append(c)
    s.setdefault("comments_added", []).append({"key": key, **c})
    save_state(NAME, s)
    return {"ok": True, "key": key, "comment_count": len(issue["comments"])}


@app.tool()
def jira_create_issue(summary: str, description: str, type: str = "Bug", priority: str = "P2",
                      module: str = "", labels: list[str] | None = None, project: str = "PAY") -> dict:
    """Create a Jira issue (used by the Bug Reporter after human approval)."""
    s = load_state(NAME)
    nums = [int(k.split("-")[1]) for k in s["issues"] if k.startswith("BUG-")]
    key = f"BUG-{max(nums) + 1 if nums else 1}" if type == "Bug" else f"{project}-{900 + len(s['issues'])}"
    s["issues"][key] = {"key": key, "type": type, "summary": summary, "description": description, "priority": priority,
                        "status": "Open", "module": module, "project": project, "labels": labels or [],
                        "comments": [], "acceptance_criteria": [], "links": {},
                        "created": datetime.now().isoformat(timespec="seconds")}
    save_state(NAME, s)
    return {"ok": True, "key": key}


@app.tool()
def jira_transition(key: str, status: str) -> dict:
    """Change an issue's status."""
    s = load_state(NAME)
    if key not in s["issues"]:
        return {"error": "not found"}
    s["issues"][key]["status"] = status
    save_state(NAME, s)
    return {"ok": True, "key": key, "status": status}


@app.tool()
def confluence_get_page(page_id: str) -> dict:
    """Get a Confluence page by id."""
    return load_state(NAME)["confluence"].get(page_id) or {"error": "not found"}


@app.tool()
def confluence_search(query: str = "") -> dict:
    """Search Confluence pages."""
    pages = load_state(NAME)["confluence"].values()
    return {"pages": [p for p in pages if not query or contains(p["title"] + " " + p["body"], query)]}


if __name__ == "__main__":
    app.run()
