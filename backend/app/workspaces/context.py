"""Which workspace is active right now, and what it maps to.

The workspace comes from the running task or an explicit selection checked by WorkspaceMiddleware."""
from __future__ import annotations

import contextvars
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Iterator, Optional

from fastapi import HTTPException

from app.core.config import settings
from app.core.observability import current_run

_active: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar("qaforge_workspace", default=None)
_access: contextvars.ContextVar[Optional["Access"]] = contextvars.ContextVar("qaforge_access", default=None)

MAPPING_FIELDS = ("confluence_space", "github_repo", "github_workflow", "github_branch", "source_path")


@dataclass(frozen=True)
class Access:
    """What the current request may see. `everything` = admin, trusted machine caller, or sign-in off."""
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
    """The workspace of this request. 403 when the signed-in person is not a member of any."""
    a = _access.get()
    key = active_key() if a is None else a.active
    if not key:
        raise HTTPException(409, "Choose a configured workspace. An admin can configure projects in Setup.")
    return key


def check(key: str, what: str = "Not found") -> str:
    """Object-level check: the thing being read or changed must belong to a workspace the caller may see.
    404, not 403, so ids from other workspaces cannot be probed."""
    a = _access.get()
    if a is not None and not a.allows(key):
        raise HTTPException(404, what)
    return key


def mapping(key: Optional[str] = None) -> dict:
    """Read the selected workspace's saved mapping. Use a managed clone when no source folder was provided."""

    from app.db.models import Workspace
    from app.db.session import session_scope

    key = key or active_key()
    out = {"key": key, "jira_project": key, **{f: "" for f in MAPPING_FIELDS},
           "managed_source": False}
    try:
        with session_scope() as s:
            w = s.get(Workspace, key)
            if w is not None:
                out.update({f: getattr(w, f) or "" for f in MAPPING_FIELDS})
    except Exception:  # noqa: BLE001  (table not created yet: first start)
        pass
    if out["github_repo"] and not out["source_path"]:
        from app.workspaces.repo import managed_dir
        out["source_path"], out["managed_source"] = str(managed_dir(key, out["github_repo"])), True
    return out


def source_dir(key: Optional[str] = None):
    """The folder holding the workspace's source code, or None when it has none."""
    from pathlib import Path

    m = mapping(key)
    if m["source_path"]:
        return Path(m["source_path"])
    return None


def _urls_file():
    return settings.data_dir / "workspace_app_urls.json"


def app_url(key: Optional[str] = None) -> str:
    """The address of the application this workspace tests. '' when nobody has set it: there is no fallback app."""
    import json
    key = key or active_key()
    try:
        saved = json.loads(_urls_file().read_text(encoding="utf-8")).get(key, "")
    except (OSError, ValueError):
        saved = ""
    return saved


def set_app_url(key: str, url: str) -> None:
    import json
    try:
        data = json.loads(_urls_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    data[key] = url
    _urls_file().write_text(json.dumps(data, indent=1), encoding="utf-8")


def repo_setting(field: str, key: Optional[str] = None) -> str:
    return mapping(key)[field]
