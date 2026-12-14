"""Workspaces for tests. The product has no default workspace: an admin configures each one in Setup. Tests create
them directly, configured the way the test doubles expect (seeded Jira project PAY, Confluence space QA)."""
from __future__ import annotations

from pathlib import Path

SAMPLE_APP = Path(__file__).resolve().parents[3] / "sample-app"
DEFAULT = "PAY"          # the seeded Jira project in seed/atlassian.json


def make_workspace(key: str = DEFAULT, members: tuple[str, ...] = (), **fields) -> str:
    """Create (or reset) a configured workspace. A source folder is given so no clone is attempted."""
    from app.db.models import Workspace, WorkspaceMember
    from app.db.session import session_scope

    values = {"name": key, "confluence_space": "QA", "github_repo": "demo/shoppay", "github_branch": "main",
              "github_workflow": "", "source_path": str(SAMPLE_APP), **fields}
    with session_scope() as s:
        w = s.get(Workspace, key)
        if w is None:
            s.add(Workspace(key=key, created_by="system", **values))
        else:
            for k, v in values.items():
                setattr(w, k, v)
        for user in members:
            if s.get(WorkspaceMember, (key, user)) is None:
                s.add(WorkspaceMember(workspace_key=key, username=user, added_by="test"))
    return key


# what an admin picks in Setup for a new workspace (all required fields): pass to workspaces.create() in tests
MAPPING = {"confluence_space": "QA", "github_repo": "demo/shoppay", "github_branch": "main"}


def approved(tools: list[str], project: str = DEFAULT, payload: dict | None = None) -> str:
    """An approval a person has already given in `project` for `tools`, sealed like the gate seals it. Single use per tool."""
    import uuid

    from app.db.base import utcnow
    from app.db.models import Approval, WorkflowRun
    from app.db.session import session_scope
    from app.mcp_client import approvals

    body = {**(payload or {}), "tools": list(tools)}
    run_id, apr_id = f"run_test_{uuid.uuid4().hex[:10]}", f"apr_test_{uuid.uuid4().hex[:10]}"
    with session_scope() as s:
        s.add(WorkflowRun(id=run_id, workflow="test", project=project, subject="test", status="waiting_approval"))
        s.add(Approval(id=apr_id, run_id=run_id, gate="review", title="test approval", status="approved", payload=body,
                       decision={}, decided_by="lead1", decided_at=utcnow()))
    approvals.seal(apr_id, body, {})
    return apr_id
