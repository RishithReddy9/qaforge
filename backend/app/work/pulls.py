"""GitHub pull requests: find a story's new code, and check test evidence for new or updated pull requests.
Reads only. Nothing is posted to GitHub, the shared checkout is never switched and pull request code is never run."""
from __future__ import annotations

import logging
import os
import re

import httpx
from sqlalchemy import select

from app.db.models import GateRun, StoryCode
from app.db.session import session_scope
from app.llm.providers import _tls_for
from app.work.notices import notify
from app.workspaces import context as wsx
from app.workspaces import repo as repos

log = logging.getLogger("qaforge.pulls")


def _get(path: str, **params) -> list | dict:
    token = os.getenv("GITHUB_ACTIONS_TOKEN", "")
    api = os.getenv("GITHUB_API_URL", "https://api.github.com").rstrip("/")
    verify = _tls_for(os.getenv("REAL_TOOLS_CA_BUNDLE", "").strip())
    with httpx.Client(verify=verify, timeout=20) as client:
        r = client.get(f"{api}{path}", params=params,
                       headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"})
    r.raise_for_status()
    return r.json()


def _repo(project: str) -> str:
    if not os.getenv("GITHUB_ACTIONS_TOKEN", ""):
        return ""
    return wsx.repo_setting("github_repo", key=project)


def open_pulls(project: str) -> list[dict]:
    repo = _repo(project)
    if not repo:
        return []
    return [{"number": p["number"], "title": p["title"][:200], "ref": p["head"]["ref"], "sha": p["head"]["sha"],
             "base_sha": p["base"]["sha"], "base_ref": p["base"]["ref"]}
            for p in _get(f"/repos/{repo}/pulls", state="open", per_page=30, sort="updated", direction="desc")]


def _names(story_key: str, text: str) -> bool:
    return bool(re.search(rf"(?<![A-Za-z0-9]){re.escape(story_key)}(?![0-9])", text, re.IGNORECASE))


def candidates(project: str, story_key: str) -> list[dict]:
    """Open pull requests, else branches, that carry the story key."""
    repo = _repo(project)
    if not repo:
        return []
    out = [{k: p[k] for k in ("ref", "number", "title", "sha")} for p in open_pulls(project)
           if _names(story_key, f"{p['title']} {p['ref']}")]
    if not out:
        out = [{"ref": b["name"], "number": 0, "title": f"branch {b['name']}", "sha": b["commit"]["sha"]}
               for b in _get(f"/repos/{repo}/branches", per_page=100) if _names(story_key, b["name"])]
    return out[:10]


def fetch(project: str, ref: str, number: int = 0) -> None:
    """Bring the commits into QAForge's own clone without touching its checkout. A folder a person chose is left alone."""
    m = wsx.mapping(project)
    if not m.get("managed_source") or not m.get("github_repo"):
        return
    root = repos.managed_dir(project, m["github_repo"])
    if root.exists():
        what = f"pull/{number}/head" if number else ref
        repos._git(["fetch", "--no-tags", "origin", "--", what], repos.clone_url(m["github_repo"]), cwd=root)


def poll(project: str) -> int:
    """Run the evidence check for pull request commits not checked yet, and flag stories whose pull request moved."""
    from app.gate import service as gate
    done = 0
    pulls = open_pulls(project)
    with session_scope() as s:
        for row in s.scalars(select(StoryCode).where(StoryCode.project == project, StoryCode.number > 0)):
            p = next((p for p in pulls if p["number"] == row.number), None)
            if p and p["sha"] != row.sha:
                row.sha = p["sha"]
                notify(project, "story_changed", f"The pull request for {row.story_key} changed ({p['sha'][:8]}). Check its test cases.",
                       f"/stories/{row.story_key}", row.confirmed_by)
        seen: dict = {}
        for g in s.scalars(select(GateRun).where(GateRun.project == project, GateRun.pr != "").order_by(GateRun.created_at.desc())):
            seen.setdefault((g.pr, g.head_sha), (g.facts or {}).get("ci_revision"))
    pending = [(p, gate.ci_revision(project, p["sha"])) for p in pulls]
    for p, revision in [(p, rev) for p, rev in pending if seen.get((str(p["number"]), p["sha"])) != rev][:3]:
        try:
            fetch(project, p["base_ref"])
            fetch(project, p["ref"], p["number"])
            root = wsx.source_dir(project)
            if not root:
                break
            facts = gate.collect_local(str(root), p["base_sha"], p["sha"])
            facts["ci_revision"] = revision
            res = gate.evaluate(project, facts, "system", pr=str(p["number"]), head_ref=f"{p['ref']} {p['title']}"[:120])
            done += 1
            if res["verdict"] == "WARN" and (str(p["number"]), p["sha"]) not in seen:
                notify(project, "evidence", f"Pull request #{p['number']} has impact analyzer warnings.", "/release-gate")
        except Exception as e:  # noqa: BLE001
            log.warning("evidence check for pull request #%s failed: %s", p["number"], e)
    return done
