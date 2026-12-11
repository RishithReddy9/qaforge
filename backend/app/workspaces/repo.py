"""QAForge's own copy of a workspace's repository: cloned when the workspace gets a repository, updated on every sync.

* Only for workspaces with a GitHub repository and no source folder of their own. A folder a person chose is never touched.
* The token is passed to git through the environment, so it is never in the command line or in .git/config.
* Repository content is untrusted: symlinks are checked out as plain files, so a repo cannot point at files on this server."""
from __future__ import annotations

import base64
import logging
import os
import re
import shutil
import stat
import subprocess
from pathlib import Path
from urllib.parse import urlparse

from app.core.config import settings
from app.core.observability import audit

log = logging.getLogger("qaforge.repo")
TIMEOUT_S = 600


class RepoError(Exception):
    pass


def root() -> Path:
    return settings.data_dir / "repos"


def managed_dir(key: str, repo: str) -> Path:
    """The folder includes the repository name, so changing a workspace's repository can never show the old one's code."""
    return (root() / key / repo.replace("/", "__")).resolve()


def clone_url(repo: str) -> str:
    base = os.getenv("GITHUB_CLONE_URL", "").rstrip("/")
    if not base:
        api = os.getenv("GITHUB_API_URL", "https://api.github.com").rstrip("/")
        base = "https://github.com" if urlparse(api).hostname == "api.github.com" else api.removesuffix("/api/v3")
    return f"{base}/{repo}.git"


def _env(url: str) -> dict:
    entries = [("credential.helper", ""), ("core.symlinks", "false")]
    token = os.getenv("GITHUB_ACTIONS_TOKEN", "")
    parts = urlparse(url)
    if token and parts.scheme in ("http", "https"):
        basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
        entries.append((f"http.{parts.scheme}://{parts.netloc}/.extraHeader", f"Authorization: Basic {basic}"))
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never", "GIT_CONFIG_COUNT": str(len(entries))}
    for i, (k, v) in enumerate(entries):
        env[f"GIT_CONFIG_KEY_{i}"], env[f"GIT_CONFIG_VALUE_{i}"] = k, v
    return env


def _scrub(text: str) -> str:
    token = os.getenv("GITHUB_ACTIONS_TOKEN", "")
    if token:
        text = text.replace(token, "***")
    return re.sub(r"(https?://)[^/@\s]+@", r"\1***@", text)


def _git(args: list[str], url: str, cwd: Path | None = None) -> str:
    try:
        r = subprocess.run(["git", *args], cwd=cwd, env=_env(url), capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=TIMEOUT_S)
    except subprocess.TimeoutExpired as e:
        raise RepoError(f"git took longer than {TIMEOUT_S}s") from e
    except OSError as e:
        raise RepoError(f"git could not be started: {e}") from e
    if r.returncode != 0:
        lines = _scrub(r.stderr).strip().splitlines()
        reason = next((x for x in lines if x.startswith(("fatal:", "error:"))), lines[-1] if lines else "git failed")
        raise RepoError(reason[:300])
    return r.stdout


def _remove(path: Path) -> None:
    """Delete a folder, only ever inside data/repos (git marks its files read-only on Windows)."""
    if root().resolve() not in path.resolve().parents:
        raise RepoError("refusing to delete a folder outside data/repos")

    def writable(func, p, _):
        os.chmod(p, stat.S_IWRITE)
        func(p)

    shutil.rmtree(path, onerror=writable)


def fetch(key: str) -> None:
    """Get new commits into QAForge's own copy without moving any branch. A folder a person chose is left alone."""
    from app.workspaces import context as wsx

    m = wsx.mapping(key)
    if not m["github_repo"] or not m["managed_source"]:
        return
    target = managed_dir(key, m["github_repo"])
    if (target / ".git").is_dir():
        _git(["fetch", "--prune", "origin"], clone_url(m["github_repo"]), target)


def ensure(key: str) -> dict:
    """Clone or update the workspace's repository. Returns {managed, path, detail}; raises RepoError when it cannot."""
    from app.workspaces import context as wsx

    m = wsx.mapping(key)
    repo = m["github_repo"]
    if not repo or not m["managed_source"]:
        return {"managed": False, "path": m["source_path"], "detail": "no repository to download" if not repo else "uses its own folder"}
    url = clone_url(repo)
    target = managed_dir(key, repo)
    branch = m["github_branch"]
    if (target / ".git").is_dir():
        _git(["fetch", "--prune", "origin"], url, target)
        action = "updated"
    else:
        if target.exists():
            _remove(target)                      # a clone that was interrupted
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            _git(["clone", "--config", "core.symlinks=false", url, str(target)], url)
        except RepoError:
            if target.exists():
                _remove(target)
            raise
        action = "cloned"
        audit("sync", "repository_cloned", key, {"repo": repo})
    if not branch:
        head = _git(["symbolic-ref", "--short", "refs/remotes/origin/HEAD"], url, target).strip()
        branch = head.removeprefix("origin/")
    # this copy belongs to QAForge: make it match GitHub. Local qaforge/* branches waiting to be pushed are kept.
    _git(["checkout", "--force", "-B", branch, f"origin/{branch}"], url, target)
    for old in target.parent.iterdir():          # copies of a repository this workspace no longer uses
        if old.is_dir() and old.resolve() != target:
            try:
                _remove(old)
            except (OSError, RepoError) as e:
                log.warning("could not remove old clone %s: %s", old, e)
    return {"managed": True, "path": str(target), "detail": f"{action} {repo} ({branch})"}
