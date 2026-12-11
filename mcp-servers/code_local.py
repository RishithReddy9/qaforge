"""Local code-host MCP server (stand-in for GitHub/GitLab while QAForge runs without them).

Reads the repository of the workspace each call is for, and proposes changes as
*branches + patch files* without touching the working tree. Writing requires human approval, enforced by
the QAForge MCP gateway.

code_publish_branch_pr pushes such a branch to GitHub and opens a pull request. It needs a second, separate approval.
Env: GITHUB_REPO (owner/name), GITHUB_ACTIONS_TOKEN (fine-grained PAT, this repo only: Contents read+write, Pull
requests read+write; NOT Workflows), GITHUB_API_URL (https://api.github.com; GitHub Enterprise ok)."""
from __future__ import annotations

import base64
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import STATE_DIR, workspace_tools, ws, ws_value  # noqa: E402
from _http import Api, ApiError, explain  # noqa: E402
from mcp.server.mcpserver import MCPServer  # noqa: E402

app = MCPServer("code-local")
workspace_tools(app)
REPO = Path(os.environ["CODE_REPO_PATH"]).resolve() if os.getenv("CODE_REPO_PATH") else None      # direct calls only
SKIP = {".git", "__pycache__", "node_modules", ".pytest_cache", "_history", ".venv", "venv", ".next", "dist", "build"}
TEXT_EXT = {".py", ".js", ".ts", ".tsx", ".html", ".css", ".yaml", ".yml", ".json", ".md", ".ini", ".txt", ".java", ".cs", ".go"}


def repo_dir() -> Path:
    """The repository of the workspace this call is for. A tool function called directly (tests) uses CODE_REPO_PATH."""
    c = ws()
    if c is None and REPO:
        return REPO
    if c and c.get("source_path"):
        return Path(c["source_path"]).resolve()
    raise ValueError("this workspace has no source folder")


def _git(*args: str, env: dict | None = None, input_: str | None = None, timeout: int = 30) -> str:
    r = subprocess.run(["git", *args], cwd=repo_dir(), capture_output=True, text=True, env={**os.environ, **(env or {})},
                       input=input_, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or f"git {' '.join(args)} failed")
    return r.stdout


def _ref(ref: str) -> str:
    """A ref that starts with '-' would be read by git as an option (--output=<file> writes anywhere)."""
    if ref.startswith("-"):
        raise ValueError(f"invalid git ref: {ref}")
    return ref


def _safe(path: str) -> Path:
    root = repo_dir()
    p = (root / path).resolve()
    if root not in p.parents and p != root:
        raise ValueError("Path escapes the repository")
    return p


@app.tool()
def code_list_files() -> dict:
    """List source files in the repository."""
    try:
        root = repo_dir()
    except ValueError as e:
        return {"repo": "", "files": [], "error": str(e)}
    files = []
    for p in root.rglob("*"):
        if p.is_file() and not any(part in SKIP for part in p.relative_to(root).parts) and p.suffix in TEXT_EXT:
            files.append(str(p.relative_to(root)).replace("\\", "/"))
    return {"repo": root.name, "files": sorted(files)}


@app.tool()
def code_read_file(path: str, ref: str = "") -> dict:
    """Read a file from the working tree, or from a git ref (branch/commit) if given."""
    try:
        if ref:
            return {"path": path, "ref": ref, "content": _git("show", f"{_ref(ref)}:{path}")}
        return {"path": path, "content": _safe(path).read_text(encoding="utf-8")}
    except Exception as e:
        return {"error": str(e)}


@app.tool()
def code_search(pattern: str, limit: int = 50) -> dict:
    """Regex search across source files. Returns file, line number and line."""
    rx = re.compile(pattern, re.I)
    hits = []
    for f in code_list_files()["files"]:
        for i, line in enumerate((repo_dir() / f).read_text(encoding="utf-8", errors="ignore").splitlines(), start=1):
            if rx.search(line):
                hits.append({"file": f, "line": i, "text": line.strip()[:200]})
                if len(hits) >= limit:
                    return {"hits": hits}
    return {"hits": hits}


@app.tool()
def code_get_diff(base: str = "HEAD~1", head: str = "HEAD") -> dict:
    """Unified diff and changed files between two refs."""
    try:
        refs = (_ref(base), _ref(head), "--")
        files = [f for f in _git("diff", "--name-only", *refs).splitlines() if f]
        return {"base": base, "head": head, "files": files, "diff": _git("diff", *refs)[:20000]}
    except Exception as e:
        return {"error": str(e), "files": [], "diff": ""}


@app.tool()
def code_recent_commits(limit: int = 10) -> dict:
    """Recent commits (sha, message)."""
    try:
        out = _git("log", f"-{limit}", "--pretty=format:%h|%s|%an|%ad", "--date=short")
        return {"commits": [dict(zip(("sha", "message", "author", "date"), l.split("|", 3))) for l in out.splitlines()]}
    except Exception as e:
        return {"error": str(e), "commits": []}


# ------------------------------------------------------------------------------ the change that implements a story
MAX_CHANGED_FILES = 30
MAX_FILE_CHARS = 40_000
_SHA = re.compile(r"^[0-9a-f]{7,40}$")


def _names(story_key: str):
    """Matches the key as a whole word: PAY-41 is not PAY-412."""
    return re.compile(rf"(?<![A-Za-z0-9]){re.escape(story_key)}(?![0-9])", re.I)


def _github() -> tuple[Api, str, dict] | None:
    slug = ws_value("github_repo", "GITHUB_REPO")
    token = os.getenv("GITHUB_ACTIONS_TOKEN", "")
    if "/" not in slug or not token:
        return None
    api = Api(os.getenv("GITHUB_API_URL", "https://api.github.com"), bearer=token)
    return api, slug, {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}


@app.tool()
def code_find_story_changes(story_key: str) -> dict:
    """Open pull requests and branches whose name (or pull request title) contains the story key. Reads only."""
    if not re.match(r"^[A-Za-z][A-Za-z0-9_]*-\d+$", story_key or ""):
        return {"changes": [], "error": "not a story key"}
    wanted = _names(story_key)
    try:
        gh = _github()
        changes: list[dict] = []
        if gh:
            api, slug, hdr = gh
            for pr in api.request("GET", f"/repos/{slug}/pulls", params={"state": "open", "per_page": 100}, headers=hdr) or []:
                head = pr.get("head") or {}
                if wanted.search(pr.get("title", "")) or wanted.search(head.get("ref", "")):
                    changes.append({"kind": "pr", "number": pr["number"], "ref": head.get("ref", ""), "title": pr.get("title", ""),
                                    "commit": head.get("sha", ""), "url": pr.get("html_url", "")})
            taken = {c["ref"] for c in changes}
            for b in api.request("GET", f"/repos/{slug}/branches", params={"per_page": 100}, headers=hdr) or []:
                name = b.get("name", "")
                if wanted.search(name) and name not in taken and not name.startswith(BRANCH_PREFIX):
                    changes.append({"kind": "branch", "number": 0, "ref": name, "title": name, "commit": (b.get("commit") or {}).get("sha", ""), "url": ""})
            return {"changes": changes[:20]}
        seen: set[str] = set()
        for line in _git("for-each-ref", "--format=%(refname)|%(objectname)", "refs/heads", "refs/remotes/origin").splitlines():
            ref, _, sha = line.partition("|")
            name = ref.removeprefix("refs/heads/").removeprefix("refs/remotes/origin/")
            if wanted.search(name) and name not in seen and not name.startswith(BRANCH_PREFIX):
                seen.add(name)
                changes.append({"kind": "branch", "number": 0, "ref": name, "title": name, "commit": sha, "url": ""})
        return {"changes": changes[:20]}
    except Exception as e:  # noqa: BLE001
        return {"changes": [], "error": _scrub(explain(e))}


@app.tool()
def code_list_pull_requests() -> dict:
    """The open pull requests of the workspace's repository. Reads only."""
    try:
        gh = _github()
        if not gh:
            return {"pulls": []}
        api, slug, hdr = gh
        out = []
        for pr in api.request("GET", f"/repos/{slug}/pulls", params={"state": "open", "per_page": 50, "sort": "updated", "direction": "desc"}, headers=hdr) or []:
            head, base = pr.get("head") or {}, pr.get("base") or {}
            out.append({"number": pr["number"], "title": pr.get("title", ""), "ref": head.get("ref", ""), "commit": head.get("sha", ""),
                        "base": base.get("ref", "main"), "fork": ((head.get("repo") or {}).get("full_name") or slug).lower() != slug.lower()})
        return {"pulls": out}
    except Exception as e:  # noqa: BLE001
        return {"pulls": [], "error": _scrub(explain(e))}


@app.tool()
def code_read_change(commit: str) -> dict:
    """The files a commit changes compared with the workspace's main branch, with their new content. Reads only: nothing is
    checked out and nothing is run."""
    if not _SHA.match(commit or ""):
        return {"error": "not a commit id", "files": []}
    try:
        gh = _github()
        files: list[dict] = []
        if gh:
            api, slug, hdr = gh
            base = ws_value("github_branch", "GITHUB_BRANCH", "main") or "main"
            compared = api.request("GET", f"/repos/{slug}/compare/{_ref(base)}...{commit}", headers=hdr)
            for f in (compared.get("files") or [])[:MAX_CHANGED_FILES]:
                path, content = f.get("filename", ""), ""
                if f.get("status") != "removed" and Path(path).suffix in TEXT_EXT:
                    got = api.request("GET", f"/repos/{slug}/contents/{path}", params={"ref": commit}, headers=hdr)
                    content = base64.b64decode(got.get("content", "")).decode("utf-8", "replace")[:MAX_FILE_CHARS]
                files.append({"path": path, "status": f.get("status", ""), "patch": (f.get("patch") or "")[:8000], "content": content})
            return {"commit": commit, "files": files}
        base = _git("merge-base", "HEAD", commit).strip()
        for line in _git("diff", "--name-status", "--no-renames", base, commit, "--").splitlines()[:MAX_CHANGED_FILES]:
            status, _, path = line.partition("\t")
            content = ""
            if status != "D" and Path(path).suffix in TEXT_EXT:
                content = _git("show", f"{commit}:{path}")[:MAX_FILE_CHARS]
            files.append({"path": path, "status": {"A": "added", "D": "removed"}.get(status, "modified"),
                          "patch": _git("diff", base, commit, "--", path)[:8000], "content": content})
        return {"commit": commit, "files": files}
    except Exception as e:  # noqa: BLE001
        return {"error": _scrub(explain(e)), "files": []}


@app.tool()
def code_create_branch_with_patch(branch: str, files: list[dict], message: str) -> dict:
    """Create a local branch with the given file contents committed on top of HEAD, WITHOUT changing the
    working tree, and save a .patch file for review. files = [{"path": ..., "content": ...}]."""
    if not re.match(r"^[A-Za-z0-9._/-]+$", branch):
        return {"error": "invalid branch name"}
    try:
        with tempfile.TemporaryDirectory() as td:
            env = {"GIT_INDEX_FILE": str(Path(td) / "index"),
                   "GIT_AUTHOR_NAME": "QAForge", "GIT_AUTHOR_EMAIL": "qaforge@localhost",
                   "GIT_COMMITTER_NAME": "QAForge", "GIT_COMMITTER_EMAIL": "qaforge@localhost"}
            _git("read-tree", "HEAD", env=env)
            for f in files:
                _safe(f["path"])
                sha = _git("hash-object", "-w", "--stdin", input_=f["content"]).strip()
                _git("update-index", "--add", "--cacheinfo", f"100644,{sha},{f['path']}", env=env)
            tree = _git("write-tree", env=env).strip()
            commit = _git("commit-tree", tree, "-p", "HEAD", "-m", message, env=env).strip()
            _git("update-ref", f"refs/heads/{branch}", commit)
        patch = _git("diff", "HEAD", branch)
        pdir = STATE_DIR / "patches"
        pdir.mkdir(parents=True, exist_ok=True)
        pfile = pdir / f"{branch.replace('/', '_')}.patch"
        pfile.write_text(patch, encoding="utf-8")
        return {"ok": True, "branch": branch, "commit": commit[:10], "patch_file": str(pfile), "patch": patch[:8000]}
    except Exception as e:
        return {"error": str(e)}


# ------------------------------------------------------------------------------ publish (push + pull request)
BRANCH_PREFIX = "qaforge/"
BRANCH_OK = re.compile(r"^[A-Za-z0-9._/-]+$")


def _scrub(text: str) -> str:
    """Remove the token and any credentials embedded in a URL from text that may be logged or returned."""
    tok = os.getenv("GITHUB_ACTIONS_TOKEN", "")
    if tok:
        text = text.replace(tok, "***").replace(base64.b64encode(f"x-access-token:{tok}".encode()).decode(), "***")
    return re.sub(r"(https?://)[^/@\s]+@", r"\1***@", text)


def _git_version() -> tuple[int, int]:
    m = re.search(r"(\d+)\.(\d+)", subprocess.run(["git", "--version"], capture_output=True, text=True).stdout)
    return (int(m.group(1)), int(m.group(2))) if m else (0, 0)


def _auth_env(remote_url: str) -> dict:
    """Git config passed through the environment (git 2.31+), so the token is never in argv, in .git/config or in logs.
    Credential helpers are switched off so nothing stores it either."""
    env = {"GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"}
    entries = [("credential.helper", "")]
    m = re.match(r"^(https?)://(?:[^/@]*@)?([^/]+)/", remote_url)
    tok = os.getenv("GITHUB_ACTIONS_TOKEN", "")
    if m and tok:
        basic = base64.b64encode(f"x-access-token:{tok}".encode()).decode()
        entries.append((f"http.{m.group(1)}://{m.group(2)}/.extraHeader", f"Authorization: Basic {basic}"))
    env["GIT_CONFIG_COUNT"] = str(len(entries))
    for i, (k, v) in enumerate(entries):
        env[f"GIT_CONFIG_KEY_{i}"], env[f"GIT_CONFIG_VALUE_{i}"] = k, v
    return env


def _fail(msg: str) -> dict:
    return {"ok": False, "pr_url": None, "pr_number": None, "error": _scrub(msg)}


@app.tool()
def code_publish_branch_pr(branch: str, title: str, body: str = "", base: str = "main") -> dict:
    """Push a local qaforge/... branch to GitHub (origin) and open a pull request into `base`. Never pushes the base
    branch, never forces, refuses changes under .github/workflows. If a PR for the branch is already open it is returned.
    Returns {ok, pr_url, pr_number, existing, files}; on failure {ok: false, error}."""
    try:
        repo_slug = ws_value("github_repo", "GITHUB_REPO")
        if "/" not in repo_slug:
            return _fail("this workspace has no GitHub repository: set it on the Setup page")
        if not os.getenv("GITHUB_ACTIONS_TOKEN"):
            return _fail("GITHUB_ACTIONS_TOKEN is not set (fine-grained token: Contents and Pull requests read+write)")
        if not BRANCH_OK.match(branch or "") or ".." in branch or branch.endswith(("/", ".lock")):
            return _fail("invalid branch name")
        if not branch.startswith(BRANCH_PREFIX) or len(branch) <= len(BRANCH_PREFIX):
            return _fail(f"refused: only branches starting with '{BRANCH_PREFIX}' can be published")
        if not BRANCH_OK.match(base or "") or ".." in base:
            return _fail("invalid base branch name")
        if branch == base:
            return _fail("refused: the branch and the base are the same")
        if not (title or "").strip():
            return _fail("a pull request title is required")
        if _git_version() < (2, 31):
            return _fail("git 2.31 or newer is required (the token is passed through GIT_CONFIG_* so it never touches disk)")
        try:
            _git("rev-parse", "--verify", "--quiet", f"refs/heads/{branch}")
        except RuntimeError:
            return _fail(f"branch '{branch}' does not exist in the local repository ({repo_dir().name}). Create it first.")
        try:
            remote = _git("remote", "get-url", "origin").strip()
        except RuntimeError:
            return _fail("the source folder has no 'origin' remote. Use a clone of the repository, or leave the folder empty on the workspace.")
        # the whole owner/name must match (not a substring such as owner/name-copy); local Windows remotes use backslashes
        where = remote.replace("\\", "/").rstrip("/").lower().removesuffix(".git")
        if not where.endswith((f"/{repo_slug.lower()}", f":{repo_slug.lower()}")):
            return _fail(f"refused: origin ({_scrub(remote)}) is not the workspace's repository ({repo_slug}). Nothing was pushed.")
        base_ref = next((r for r in (f"origin/{base}", base)
                         if subprocess.run(["git", "rev-parse", "--verify", "--quiet", f"{r}^{{commit}}"], cwd=repo_dir(),
                                           capture_output=True).returncode == 0), "")
        if not base_ref:
            return _fail(f"base branch '{base}' was not found locally (git fetch origin {base})")
        mb = _git("merge-base", base_ref, branch).strip()
        files = [f for f in _git("diff", "--name-only", mb, branch).splitlines() if f]
        if not files:
            return _fail(f"'{branch}' has no changes compared with {base}; nothing to publish")
        wf = [f for f in files if f.replace("\\", "/").startswith(".github/workflows/")]
        if wf:
            return _fail("refused: the branch changes .github/workflows (" + ", ".join(wf[:3]) + "). The token has no Workflows "
                         "permission and CI definitions must not be changed by QAForge.")

        api = Api(os.getenv("GITHUB_API_URL", "https://api.github.com"), bearer=os.getenv("GITHUB_ACTIONS_TOKEN", ""))
        hdr = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
        owner = repo_slug.split("/")[0]

        def existing_pr() -> dict | None:
            found = api.request("GET", f"/repos/{repo_slug}/pulls", params={"head": f"{owner}:{branch}", "state": "open"}, headers=hdr)
            return found[0] if isinstance(found, list) and found else None

        pr = existing_pr()
        if pr:
            return {"ok": True, "pr_url": pr["html_url"], "pr_number": pr["number"], "existing": True, "pushed": False, "files": files}

        try:
            _git("push", "-u", "origin", f"refs/heads/{branch}:refs/heads/{branch}", env=_auth_env(remote), timeout=120)
        except RuntimeError as e:
            return _fail(f"git push failed: {e}")
        try:
            pr = api.request("POST", f"/repos/{repo_slug}/pulls", headers=hdr,
                             json={"title": title[:250], "body": body[:60000], "head": branch, "base": base})
        except ApiError as e:
            pr = existing_pr() if "422" in str(e) else None     # raced with someone else opening it
            if not pr:
                return _fail(f"the branch was pushed but the pull request could not be created: {e}")
            return {"ok": True, "pr_url": pr["html_url"], "pr_number": pr["number"], "existing": True, "pushed": True, "files": files}
        return {"ok": True, "pr_url": pr["html_url"], "pr_number": pr["number"], "existing": False, "pushed": True, "files": files}
    except Exception as e:  # noqa: BLE001
        return _fail(explain(e))


if __name__ == "__main__":
    app.run()
