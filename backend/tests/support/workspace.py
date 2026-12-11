"""The sample workspace the tests (and the evals) work in. The product itself has no default workspace."""
from __future__ import annotations

import os


def ensure(key: str = "PAY", **fields: str) -> None:
    """Create the workspace if needed and set the given fields on it."""
    from app.db.models import Workspace
    from app.db.session import session_scope
    with session_scope() as s:
        w = s.get(Workspace, key)
        if w is None:
            w = Workspace(key=key, name=key, created_by="test")
            s.add(w)
        for name, value in fields.items():
            setattr(w, name, value)


def settings(key: str, app_url: str = "", critical_modules: tuple = ()) -> None:
    from app.db.models import WorkspaceSettings
    from app.db.session import session_scope
    with session_scope() as s:
        s.merge(WorkspaceSettings(workspace_key=key, app_url=app_url, critical_modules=list(critical_modules)))


def standard() -> None:
    """PAY as it should be at the start of a test: the sample repository, Confluence space and settings."""
    ensure("PAY", source_path=os.environ["CODE_REPO_PATH"], confluence_space="QA", github_repo="", github_workflow="", github_branch="")
    settings("PAY", app_url="https://pay.example.test", critical_modules=("payments.refunds",))


def remove(key: str) -> None:
    from app.db.models import Workspace
    from app.db.session import session_scope
    with session_scope() as s:
        if (w := s.get(Workspace, key)) is not None:
            s.delete(w)
