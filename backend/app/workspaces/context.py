"""Which workspace is active right now, and what it maps to.

Order of truth: a running workflow/job (its RunContext.project) > `use(key)` set by a request or background job.
There is no default. The browser only ever *asks* for a workspace; WorkspaceMiddleware checks membership first."""
from __future__ import annotations

import contextvars
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Iterator, Optional

from fastapi import HTTPException

from app.core.observability import current_run

_active: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar("qaforge_workspace", default=None)
_access: contextvars.ContextVar[Optional["Access"]] = contextvars.ContextVar("qaforge_access", default=None)

MAPPING_FIELDS = ("confluence_space", "github_repo", "github_workflow", "github_branch", "source_path")


@dataclass(frozen=True)
class Access:
    """What the current request may see. `everything` = admin, or sign-in off."""
    user: str
    keys: frozenset
    everything: bool
    active: Optional[str]

    def allows(self, key: str) -> bool:
        return self.everything or key in self.keys


@contextmanager
def use(key: str) -> Iterator[str]:
    """Run a block (background job, poller, CLI) against one workspace."""
    tok = _active.set(key)
    try:
        yield key
    finally:
        _active.reset(tok)


@contextmanager
def request_access(access: Access) -> Iterator[None]:
    a, k = _access.set(access), _active.set(access.active)
    try:
        yield
    finally:
        _access.reset(a)
        _active.reset(k)


def active_key() -> str:
    run = current_run.get()
    if run and run.project:
        return run.project
    return _active.get() or ""


def access() -> Optional[Access]:
    return _access.get()


def current() -> str:
    """The workspace of this request. 403 when the signed-in person is not a member of any; 409 when none exists yet."""
    a = _access.get()
    if a is None:                      # not an HTTP request (tests calling functions, background jobs)
        return active_key()
    if not a.active:
        if a.everything:
            raise HTTPException(409, "There is no workspace yet. Create one on the Setup page.")
        raise HTTPException(403, "You are not a member of any workspace yet. Ask an admin to add you.")
    return a.active


def check(key: str, what: str = "Not found") -> str:
    """Object-level check: the thing being read or changed must belong to a workspace the caller may see.
    404, not 403, so ids from other workspaces cannot be probed."""
    a = _access.get()
    if a is not None and not a.allows(key):
        raise HTTPException(404, what)
    return key


def mapping(key: Optional[str] = None) -> dict:
    """Everything an MCP tool needs to know about a workspace. Sent with EVERY tool call. Every workspace holds its own
    values: nothing is borrowed from .env or from another workspace.

    A workspace with a repository and no folder of its own uses the copy QAForge clones (`managed_source`)."""
    from app.db.models import Workspace, WorkspaceSettings
    from app.db.session import session_scope

    key = key or active_key()
    out = {"key": key, "jira_project": key, **{f: "" for f in MAPPING_FIELDS}, "managed_source": False,
           "app_url": "", "critical_modules": []}
    try:
        with session_scope() as s:
            w = s.get(Workspace, key)
            if w is not None:
                out.update({f: getattr(w, f) or "" for f in MAPPING_FIELDS})
            extra = s.get(WorkspaceSettings, key)
            if extra is not None:
                out.update(app_url=extra.app_url or "", critical_modules=list(extra.critical_modules or []))
    except Exception:  # noqa: BLE001  (table not created yet: first start)
        pass
    if out["github_repo"] and not out["source_path"]:
        from app.workspaces.repo import managed_dir
        out["source_path"], out["managed_source"] = str(managed_dir(key, out["github_repo"])), True
    return out


def internal_only(key: Optional[str] = None) -> bool:
    """Whether the workspace's text must stay with the internal model providers."""
    from app.db.models import WorkspaceDataPolicy
    from app.db.session import session_scope

    key = key or active_key()
    if not key:
        return False
    with session_scope() as s:
        row = s.get(WorkspaceDataPolicy, key)
        return bool(row and row.internal_only)


def source_dir(key: Optional[str] = None):
    """The folder holding the workspace's source code, or None when it has none."""
    from pathlib import Path

    path = mapping(key)["source_path"]
    return Path(path) if path else None


def repo_setting(field: str, default: str = "", key: Optional[str] = None) -> str:
    return mapping(key)[field] or default
