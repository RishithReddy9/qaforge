"""Pull requests are checked by themselves (C6): when one is new, gets new commits, or CI finishes for it, QAForge runs
the test evidence check and shows the result in My work. It only reads from GitHub and posts nothing there."""
from __future__ import annotations

import logging

from sqlalchemy import select

from app.db.base import utcnow
from app.db.models import PullRequestCheck
from app.db.session import session_scope
from app.gate import analyzer
from app.gate import service as gate
from app.mcp_client.gateway import mcp_gateway
from app.workspaces import context as wsx
from app.workspaces import repo

log = logging.getLogger("qaforge.pr")


def _results(commit: str) -> dict | None:
    """What CI said about this commit; None when it has not finished."""
    res = mcp_gateway.call("ingestion", "ci.get_commit_results", {"sha": commit})
    return res.get("results") or None


def check(project: str) -> list[int]:
    """Check what changed since last time. Returns the pull request numbers that were (re)checked."""
    with wsx.use(project):
        found = mcp_gateway.call("ingestion", "code.list_pull_requests", {})
        if found.get("error"):
            raise RuntimeError(found["error"])
        pulls = [p for p in found.get("pulls", []) if not p.get("fork")]      # a fork's code is not in our copy
        with session_scope() as s:
            known = {r.number: (r.head_sha, r.had_ci) for r in
                     s.scalars(select(PullRequestCheck).where(PullRequestCheck.project == project))}
            for r in s.scalars(select(PullRequestCheck).where(PullRequestCheck.project == project)):
                r.open = r.number in {p["number"] for p in pulls}
        done: list[int] = []
        fetched = False
        for p in pulls:
            before = known.get(p["number"])
            if before and before[0] == p["commit"] and before[1]:
                continue                                                    # same commit, already seen with CI
            results = _results(p["commit"])
            if before and before[0] == p["commit"] and not results:
                continue                                                    # still waiting for CI
            try:
                if not fetched:
                    repo.fetch(project)                                     # new commits, without moving any branch
                    fetched = True
                facts = gate.collect(project, p["base"], p["commit"])
                r = gate.evaluate(project, facts, "automatic", pr=str(p["number"]), base_ref=p["base"], head_ref=p["ref"],
                                  title=p["title"], ci=results)
            except (gate.GateError, repo.RepoError) as e:
                log.warning("pull request #%s of %s could not be checked: %s", p["number"], project, e)
                continue
            with session_scope() as s:
                s.merge(PullRequestCheck(project=project, number=p["number"], title=p["title"][:300], ref=p["ref"][:200],
                                         head_sha=p["commit"], run_id=r["id"], headline=r["headline"], had_ci=bool(results),
                                         open=True, checked_at=utcnow()))
            done.append(p["number"])
        return done


def waiting(project: str) -> list[dict]:
    """The checks of pull requests that are still open."""
    with session_scope() as s:
        return [{"number": r.number, "title": r.title, "ref": r.ref, "run_id": r.run_id, "headline": r.headline, "checked_at": r.checked_at}
                for r in s.scalars(select(PullRequestCheck).where(PullRequestCheck.project == project, PullRequestCheck.open.is_(True)))]


def story_of(change: dict, story_keys) -> str:
    return next((k for k in story_keys if analyzer.names_it(k, [change["title"], change["ref"]])), "")
