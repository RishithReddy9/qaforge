#!/usr/bin/env python3
"""QAForge release gate: collector and CI client (standard library only, Python 3.9+).

Run it inside a CI job on the checked-out repository (use `fetch-depth: 0`). It reads ONLY git data and source
files, collects facts about a change, sends them to QAForge, prints the verdict and exits non-zero when the
change must not go to production.

    python qaforge_gate.py --base origin/main --head HEAD --url https://qaforge.example.com

Facts collected (nothing is executed, no network except the one POST to QAForge):
  * files changed with lines added/deleted and a kind (source, test, deps, ci, config, migration, docs)
  * who depends on the changed files: a reverse import graph of the committed code (Python, JS/TS)
  * files that historically change together with these files but are NOT in this change
  * hotspots: churn and bug-fix commits in the last 90 days on the changed files

Exit codes: 0 pass (or overridden), 1 blocked, 2 could not evaluate (blocked unless --fail-open).
Environment: QAFORGE_URL, QAFORGE_GATE_TOKEN, QAFORGE_PROJECT, QAFORGE_USER, PR_NUMBER.
"""
from __future__ import annotations

import argparse
import ast
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from collections import defaultdict, deque
from pathlib import PurePosixPath

SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build", ".next", "_history", "vendor"}
SRC_EXT = {".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".java", ".cs", ".go", ".rb", ".php"}
GRAPH_EXT = {".py", ".js", ".jsx", ".ts", ".tsx", ".mjs"}
MAX_FILE_BYTES = 300_000
MAX_GRAPH_FILES = 6000
DEPS_FILES = {"requirements.txt", "package.json", "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "pyproject.toml", "poetry.lock",
              "pipfile", "pipfile.lock", "pom.xml", "build.gradle", "go.mod", "go.sum", "gemfile", "gemfile.lock", "composer.json"}
CONFIG_NAMES = {"dockerfile", "docker-compose.yml", "docker-compose.yaml", ".env.example", "settings.py", "config.py", "application.yml",
                "application.properties", "nginx.conf"}


def git(repo: str, *args: str, check: bool = True) -> str:
    r = subprocess.run(["git", "-c", "core.quotepath=off", *args], cwd=repo, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=120)
    if r.returncode != 0 and check:
        raise RuntimeError(f"git {' '.join(args[:3])} failed: {r.stderr.strip()[:300]}")
    return r.stdout


def kind_of(path: str) -> list[str]:
    p = PurePosixPath(path)
    name, low, parts = p.name.lower(), path.lower(), [x.lower() for x in p.parts]
    kinds: list[str] = []
    is_test = (any(x in ("tests", "test", "__tests__", "spec", "e2e") for x in parts[:-1]) or name.startswith("test_")
               or name.endswith(("_test.py", ".test.ts", ".test.tsx", ".test.js", ".spec.ts", ".spec.js", "test.java", "tests.cs")))
    if is_test:
        kinds.append("test")
    if name in DEPS_FILES:
        kinds.append("deps")
    if low.startswith(".github/workflows/") or name in ("jenkinsfile", ".gitlab-ci.yml", "azure-pipelines.yml") or "/.circleci/" in "/" + low:
        kinds.append("ci")
    if "migration" in low or "/alembic/" in "/" + low or (p.suffix == ".sql" and "schema" in low):
        kinds.append("migration")
    if name in CONFIG_NAMES or name.endswith((".env", ".ini", ".cfg", ".toml")) and name not in DEPS_FILES:
        kinds.append("config")
    if p.suffix in (".md", ".rst", ".txt") and not kinds:
        kinds.append("docs")
    if p.suffix in SRC_EXT and "test" not in kinds:
        kinds.append("source")
    return kinds or ["other"]


# ------------------------------------------------------------------------------------------------ git data
def changed_files(repo: str, base: str, head: str) -> tuple[list[dict], str]:
    mb = git(repo, "merge-base", base, head, check=False).strip() or git(repo, "rev-parse", base).strip()
    num = git(repo, "diff", "--numstat", "--no-renames", mb, head)
    status = {}
    for line in git(repo, "diff", "--name-status", "--no-renames", mb, head).splitlines():
        parts = line.split("\t")
        if len(parts) >= 2:
            status[parts[-1]] = parts[0][0]
    files = []
    for line in num.splitlines():
        a, d, path = (line.split("\t") + ["", "", ""])[:3]
        files.append({"path": path, "added": int(a) if a.isdigit() else 0, "deleted": int(d) if d.isdigit() else 0,
                      "binary": a == "-", "status": {"A": "added", "D": "deleted", "M": "modified"}.get(status.get(path, "M"), "modified"),
                      "kind": kind_of(path)})
    return files, mb


def tree_files(repo: str, head: str) -> list[str]:
    out = []
    for p in git(repo, "ls-tree", "-r", "--name-only", head).splitlines():
        if not (SKIP_DIRS & set(PurePosixPath(p).parts)):
            out.append(p)
    return out


# ------------------------------------------------------------------------------------------- import graph
def _py_module_index(files: list[str]) -> dict[str, str]:
    idx: dict[str, str] = {}
    for f in files:
        if not f.endswith(".py"):
            continue
        parts = list(PurePosixPath(f).with_suffix("").parts)
        if parts and parts[-1] == "__init__":
            parts = parts[:-1]
        for i in range(len(parts)):                       # allow src-root layouts: a/b/c.py is importable as a.b.c, b.c and c
            if parts[i:]:
                idx.setdefault(".".join(parts[i:]), f)
    return idx


def _py_imports(src: str, here: str, idx: dict[str, str]) -> set[str]:
    out: set[str] = set()
    try:
        tree = ast.parse(src)
    except (SyntaxError, ValueError):
        return out
    pkg = list(PurePosixPath(here).parent.parts)
    for n in ast.walk(tree):
        names: list[str] = []
        if isinstance(n, ast.Import):
            names = [a.name for a in n.names]
        elif isinstance(n, ast.ImportFrom):
            base = n.module or ""
            if n.level:
                up = pkg[: len(pkg) - (n.level - 1)] if n.level - 1 <= len(pkg) else []
                base = ".".join([*up, *([base] if base else [])])
            names = [base] + [f"{base}.{a.name}" if base else a.name for a in n.names]
        for nm in names:
            if nm in idx:
                out.add(idx[nm])
    out.discard(here)
    return out


_JS_RE = re.compile(r"""(?:import\s+(?:[^'"]*?\s+from\s+)?|export\s+[^'"]*?\s+from\s+|require\(\s*|import\(\s*)['"]([^'"]+)['"]""")


def _js_imports(src: str, here: str, fileset: set[str]) -> set[str]:
    out: set[str] = set()
    base = PurePosixPath(here).parent
    for spec in _JS_RE.findall(src):
        if not spec.startswith("."):
            continue
        target = PurePosixPath(os.path.normpath(str(base / spec)).replace("\\", "/"))
        cands = [str(target)] + [str(target) + e for e in (".ts", ".tsx", ".js", ".jsx", ".mjs")] + \
                [str(target / ("index" + e)) for e in (".ts", ".tsx", ".js", ".jsx")]
        for c in cands:
            if c in fileset:
                out.add(c)
                break
    out.discard(here)
    return out


def dependency_graph(repo: str, head: str, files: list[str]) -> dict[str, set[str]]:
    """file -> files it imports (only files inside the repository)."""
    src_files = [f for f in files if PurePosixPath(f).suffix in GRAPH_EXT][:MAX_GRAPH_FILES]
    fileset, pyidx = set(files), _py_module_index(src_files)
    graph: dict[str, set[str]] = {}
    for f in src_files:
        try:
            text = git(repo, "show", f"{head}:{f}", check=False)
        except Exception:
            continue
        if len(text) > MAX_FILE_BYTES:
            continue
        graph[f] = _py_imports(text, f, pyidx) if f.endswith(".py") else _js_imports(text, f, fileset)
    return graph


def blast_radius(graph: dict[str, set[str]], changed: list[str]) -> dict:
    rev: dict[str, set[str]] = defaultdict(set)
    for f, deps in graph.items():
        for d in deps:
            rev[d].add(f)
    per_file, union = {}, set()
    for c in changed:
        seen, q = set(), deque([c])
        direct = sorted(rev.get(c, ()))
        while q:
            cur = q.popleft()
            for nxt in rev.get(cur, ()):
                if nxt not in seen and nxt != c:
                    seen.add(nxt)
                    q.append(nxt)
        per_file[c] = {"direct": direct[:25], "transitive_count": len(seen)}
        union |= seen
    return {"per_file": per_file, "dependents": sorted(union - set(changed))}


# ----------------------------------------------------------------------------------------- history facts
def cochange(repo: str, mb: str, changed: list[str], existing: set[str], limit: int = 400) -> list[dict]:
    raw = git(repo, "log", f"-n{limit}", "--no-merges", "--name-only", "--pretty=format:@@%H", mb, check=False)
    commits: list[set[str]] = []
    cur: set[str] | None = None
    for line in raw.splitlines():
        if line.startswith("@@"):
            cur = set()
            commits.append(cur)
        elif line.strip() and cur is not None:
            cur.add(line.strip())
    cset, out = set(changed), []
    for f in changed:
        mine = [c for c in commits if f in c and len(c) <= 40]
        if len(mine) < 3:
            continue
        counts: dict[str, int] = defaultdict(int)
        for c in mine:
            for p in c:
                if p != f and p not in cset and p in existing and "docs" not in kind_of(p) and "deps" not in kind_of(p):
                    counts[p] += 1
        for p, n in sorted(counts.items(), key=lambda x: -x[1])[:3]:
            conf = n / len(mine)
            if n >= 3 and conf >= 0.5:
                out.append({"file": f, "partner": p, "support": n, "confidence": round(conf, 2)})
    return out


def hotspots(repo: str, head: str, changed: list[str]) -> list[dict]:
    out = []
    for f in changed[:40]:
        raw = git(repo, "log", "--since=90.days", "--no-merges", "--pretty=format:%an%x09%s", head, "--", f, check=False)
        rows = [r.split("\t", 1) for r in raw.splitlines() if r.strip()]
        if rows:
            fixes = sum(1 for r in rows if len(r) > 1 and re.search(r"\b(fix|bug|hotfix|revert|regression)\b", r[1], re.I))
            out.append({"file": f, "commits_90d": len(rows), "fix_commits": fixes, "authors": len({r[0] for r in rows})})
    return out


def collect(repo: str, base: str, head: str) -> dict:
    for ref in (base, head):                 # a ref that starts with '-' would be read by git as an option
        if ref.startswith("-"):
            raise RuntimeError(f"invalid git ref: {ref}")
    head_sha = git(repo, "rev-parse", head).strip()
    files, mb = changed_files(repo, base, head)
    all_files = tree_files(repo, head)
    changed = [f["path"] for f in files if f["status"] != "deleted"]
    graph = dependency_graph(repo, head, all_files)
    br = blast_radius(graph, [c for c in changed if c in graph or PurePosixPath(c).suffix in GRAPH_EXT])
    src_total = sum(1 for f in all_files if "source" in kind_of(f))
    langs_unsupported = sorted({PurePosixPath(f["path"]).suffix for f in files if "source" in f["kind"] and PurePosixPath(f["path"]).suffix not in GRAPH_EXT})
    commits = git(repo, "log", "--no-merges", "--pretty=format:%an", f"{mb}..{head}", check=False).splitlines()
    dep_tests = sorted(f for f in br["dependents"] if "test" in kind_of(f))
    return {
        "version": 1, "repo": os.path.basename(os.path.abspath(repo)), "base": base, "head": head, "base_sha": mb, "head_sha": head_sha,
        "commits": len(commits), "authors": sorted(set(commits))[:20],
        "files": files, "totals": {"files": len(files), "added": sum(f["added"] for f in files), "deleted": sum(f["deleted"] for f in files)},
        "graph": {"supported": bool(graph), "source_files": src_total, "analysed_files": len(graph), "per_file": br["per_file"],
                  "dependents": [f for f in br["dependents"] if "test" not in kind_of(f)][:400], "dependent_tests": dep_tests[:200],
                  "unsupported_languages": langs_unsupported},
        "cochange": cochange(repo, mb, changed, set(all_files)), "hotspots": hotspots(repo, head_sha, changed),
    }


# --------------------------------------------------------------------------------------------- CI client
def post(url: str, token: str, payload: dict, timeout: int) -> dict:
    req = urllib.request.Request(url.rstrip("/") + "/api/gate/evaluate", data=json.dumps(payload).encode("utf-8"), method="POST",
                                 headers={"Content-Type": "application/json", "X-QAForge-User": os.getenv("QAFORGE_USER", "ci"),
                                          **({"Authorization": f"Bearer {token}"} if token else {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:                       # noqa: S310 (URL is set by the pipeline owner)
        return json.loads(r.read().decode("utf-8"))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="QAForge release gate")
    ap.add_argument("--repo", default=".")
    ap.add_argument("--base", default=os.getenv("QAFORGE_BASE", "origin/main"))
    ap.add_argument("--head", default=os.getenv("QAFORGE_HEAD", "HEAD"))
    ap.add_argument("--url", default=os.getenv("QAFORGE_URL", ""))
    ap.add_argument("--token", default=os.getenv("QAFORGE_GATE_TOKEN", ""))
    ap.add_argument("--project", default=os.getenv("QAFORGE_PROJECT", ""))
    ap.add_argument("--pr", default=os.getenv("PR_NUMBER", ""))
    ap.add_argument("--timeout", type=int, default=90)
    ap.add_argument("--fail-open", action="store_true", help="let the job pass if QAForge cannot be reached (default: fail closed)")
    ap.add_argument("--dry-run", action="store_true", help="print the collected facts as JSON and stop")
    ap.add_argument("--out", default="qaforge-gate.md", help="write the summary here (also added to the job summary on GitHub)")
    a = ap.parse_args(argv)
    try:
        facts = collect(a.repo, a.base, a.head)
    except Exception as e:                                              # noqa: BLE001
        print(f"QAForge gate: could not read git data: {e}", file=sys.stderr)
        return 0 if a.fail_open else 2
    if a.dry_run:
        print(json.dumps(facts, indent=1))
        return 0
    if not a.url:
        print("QAForge gate: set --url or QAFORGE_URL", file=sys.stderr)
        return 2
    try:
        res = post(a.url, a.token, {"facts": facts, "project": a.project or None, "pr": a.pr, "base_ref": a.base, "head_ref": a.head}, a.timeout)
    except (urllib.error.URLError, TimeoutError, ValueError) as e:
        msg = e.read().decode("utf-8", "replace")[:300] if isinstance(e, urllib.error.HTTPError) else str(e)
        print(f"QAForge gate: QAForge did not answer ({msg}). {'Passing (fail-open).' if a.fail_open else 'Blocking (fail-closed).'}", file=sys.stderr)
        return 0 if a.fail_open else 2
    md = res.get("markdown", "")
    print(md or json.dumps(res, indent=1))
    try:
        with open(a.out, "w", encoding="utf-8") as fh:
            fh.write(md)
        if os.getenv("GITHUB_STEP_SUMMARY"):
            with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as fh:
                fh.write(md + "\n")
    except OSError:
        pass
    return 0 if res.get("verdict") in ("PASS", "OVERRIDDEN") else 1


if __name__ == "__main__":
    sys.exit(main())
