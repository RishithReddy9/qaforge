"""Second human gate: push an approved local branch to GitHub and open a pull request.

Used after the automation gate (automate_story) and the heal gate (failure_triage). The local branch already exists; this
step only runs when GitHub is configured, needs its own approval ('publish_pr': lead/admin, four-eyes) and goes through
the MCP gateway, which refuses the call without an approval that names code.publish_branch_pr."""
from __future__ import annotations

import os
from typing import Any

from app.core.observability import audit
from app.mcp_client.gateway import mcp_gateway
from app.workflows.engine import approved, bump, gate, save_result, set_step
from app.workspaces.context import repo_setting

TOOL = "code.publish_branch_pr"


def configured(project: str) -> list[str]:
    """What is missing for a real push (empty = ready). Without GitHub the gate is simply not offered."""
    missing = []
    if "/" not in repo_setting("github_repo", key=project):
        missing.append("a repository on the workspace")
    if not os.getenv("GITHUB_ACTIONS_TOKEN"):
        missing.append("GITHUB_ACTIONS_TOKEN")
    return missing


def _pull_request(payload: dict, decision: dict) -> dict:
    """The pull request a person approved. They may have edited the title and text; branch and base never change."""
    title = (decision.get("title") or payload["title"]).strip() or payload["title"]
    body = decision.get("body") or payload["body"]
    body += (f"\n\n---\nOpened by QAForge after approval by {decision.get('decided_by', 'a reviewer')}. "
             "Review the change; the release gate still applies before production.")
    return {"branch": payload["branch"], "title": title, "body": body, "base": payload["base"]}


def publish_pr(state: dict, actor: str, branch: str, files: list[str], title: str, body: str, subject_title: str) -> dict:
    """Open the 'publish_pr' gate and, only if approved, push + open the PR. Returns state updates."""
    base = repo_setting("github_branch", "main", key=state["project"])
    missing = configured(state["project"])
    if missing:
        save_result(state["run_id"], pull_request={"status": "not_configured", "branch": branch,
                                                   "detail": "GitHub is not configured (" + ", ".join(missing) + "); the branch stays local."})
        return {}
    set_step(state["run_id"], "publish_pr")
    payload = {"branch": branch, "files": files, "title": title, "body": body, "base": base,
               "repo": repo_setting("github_repo", key=state["project"])}
    decision, apr_id = gate(state, "publish_pr", subject_title, payload, tools=[TOOL],
                            writes=lambda p, d: [(TOOL, _pull_request(p, d))])
    out: dict[str, Any] = {"gate_counts": bump(state, "publish_pr")}
    if not approved(decision):
        save_result(state["run_id"], pull_request={"status": "rejected", "branch": branch})
        audit(actor, "pr_rejected", branch, {"approval": apr_id}, run_id=state["run_id"])
        return out
    res = mcp_gateway.call(actor, TOOL, _pull_request(payload, decision), approval_id=apr_id, timeout=150)
    if res.get("ok"):
        pr = {"status": "opened" if not res.get("existing") else "existing", "branch": branch, "pr_url": res["pr_url"],
              "pr_number": res["pr_number"], "approval": apr_id}
        audit(actor, "pr_opened" if not res.get("existing") else "pr_found", branch,
              {"pr_url": res["pr_url"], "pr_number": res["pr_number"], "pushed": res.get("pushed")}, run_id=state["run_id"])
    else:
        pr = {"status": "failed", "branch": branch, "error": res.get("error", "unknown error"), "approval": apr_id}
        audit(actor, "pr_failed", branch, {"error": str(res.get("error"))[:300]}, run_id=state["run_id"])
    save_result(state["run_id"], pull_request=pr)
    out["pull_request"] = pr
    return out
