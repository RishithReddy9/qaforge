"""The code a story's pull request changes, read straight from git objects.

The shared clone's checkout is never switched and nothing from the branch is run. Everything returned here is untrusted text."""
from __future__ import annotations

import logging
import re
import subprocess

from app.workspaces import context as wsx

log = logging.getLogger("qaforge.rag")
MAX_FILES, MAX_CHARS = 12, 4000


def _git(root, *args: str) -> str:
    p = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    if p.returncode:
        raise RuntimeError(p.stderr.strip()[:300])
    return p.stdout


def for_story(project: str, story_key: str) -> dict:
    """{'available': bool, 'ref', 'sha', 'note', 'hits': [chunk dicts]} for the pull request the tester confirmed."""
    none = {"available": False, "ref": "", "sha": "", "note": "New code not available.", "hits": []}
    try:
        from app.work.story_code import chosen
        pick = chosen(project, story_key)
        root = wsx.source_dir(project)
        if not pick or not root:
            return none
        sha = str(pick.get("sha") or "")
        if not re.fullmatch(r"[0-9a-fA-F]{7,40}", sha):
            return none
        try:
            _git(root, "cat-file", "-e", f"{sha}^{{commit}}")
        except RuntimeError:
            number = pick.get("number")
            ref = f"pull/{int(number)}/head" if number else str(pick.get("ref", ""))
            if ref.startswith("-"):
                return none
            _git(root, "fetch", "--no-tags", "origin", ref)          # adds objects only; the checkout does not move
        files = [f for f in _git(root, "diff", "--name-only", "--diff-filter=AMR", f"HEAD...{sha}").splitlines()
                 if re.search(r"\.(py|js|jsx|ts|tsx|html|json|ya?ml)$", f)]
        hits = []
        for f in files[:MAX_FILES]:
            body = _git(root, "show", f"{sha}:{f}")[:MAX_CHARS]
            lines = body.count("\n") + 1
            hits.append({"chunk_id": f"pr:{sha[:10]}:{f}", "source_type": "code", "source_id": f"{f}::pull-request",
                         "title": f"{f}:1-{lines} · changed in {pick.get('ref', '')} @ {sha[:10]}", "body": body, "score": 1.0,
                         "meta": {"path": f, "line": 1, "end_line": lines, "symbol": ""}})
        return {"available": True, "ref": pick.get("ref", ""), "sha": sha,
                "note": f"Code read from {pick.get('ref', '')} at commit {sha[:10]} ({len(hits)} changed file(s)).", "hits": hits}
    except Exception as e:  # noqa: BLE001
        log.warning("story code unavailable for %s: %s", story_key, e)
        return {**none, "note": f"New code not available ({str(e)[:150]})."}
