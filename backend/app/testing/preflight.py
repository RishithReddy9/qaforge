"""Run generated tests BEFORE a person reviews them, and sort every failure.

Runs only in the isolated runner (Docker, no network, read-only copy of the repository; app/testing/isolated_runner.py).
Nothing generated ever runs on the QAForge host. API tests run there when the project can serve its API in-process
(for example FastAPI's TestClient when BASE_URL is unset); a test that needs the deployed app fails with a connection
error, which is sorted as "needs the app" and left to CI after approval.

Each failure is sorted:
  test_mistake   the app behaves as the story says and the test is wrong       -> repaired automatically
  possible_bug   the app contradicts the story's acceptance criteria            -> shown to the reviewer, not "repaired"
  needs_app      the test needs network / the deployed app                      -> runs in CI after approval
Only test mistakes block the approval: a test that correctly catches a product bug must be allowed through."""
from __future__ import annotations

import re
from typing import Optional

from sqlalchemy import select

from app.db.models import Requirement
from app.db.session import session_scope

NETWORK = re.compile(r"ConnectError|ConnectionError|Connection refused|NewConnectionError|getaddrinfo|Name or service not known|"
                     r"Temporary failure in name resolution|Network is unreachable|ConnectTimeout|nodename nor servname", re.I)
CATEGORY = {"product_bug": "possible_bug", "environment": "needs_app", "flaky": "test_mistake",
            "script_locator": "test_mistake", "test_data": "test_mistake"}


def story_text(project: str, story_key: str) -> str:
    with session_scope() as s:
        r = s.scalar(select(Requirement).where(Requirement.project == project, Requirement.external_id == story_key))
        if r is None:
            return story_key
        acs = "\n".join(f"{a.get('id', '')}: {a.get('text', '')}" for a in r.acceptance_criteria or [] if isinstance(a, dict))
        return f"{r.external_id} {r.title}\n{(r.description or '')[:1500]}\nAcceptance criteria:\n{acs}"


def _test_source(files: dict[str, str], name: str) -> str:
    fn = name.split("::")[-1].split("[")[0]
    for content in files.values():
        if m := re.search(rf"(?:^@.*\n)*^(?:async )?def {re.escape(fn)}\(.*?(?=^(?:@|def |async def |class )|\Z)", content, re.M | re.S):
            return m.group(0)[:2500]
    return ""


def sort_failures(project: str, story: str, files: dict[str, str], tests: list[dict], triage=None) -> list[dict]:
    """Adds `sorted` and `why` to every failed test. `triage` is a FailureTriage agent (created when not given)."""
    out = []
    for t in tests:
        if t.get("status") not in ("failed", "error"):
            out.append(t)
            continue
        message = str(t.get("message") or "")
        if NETWORK.search(message):
            out.append({**t, "sorted": "needs_app", "why": "The test needs the running application; it runs in CI after approval."})
            continue
        try:
            if triage is None:
                from app.agents.ops_agents import FailureTriage
                triage = FailureTriage(project)
            source = _test_source(files, t["name"])
            res = triage.classify({
                "ci_run_id": "pre-review run", "test": t["name"], "error": message[:2000], "retries": 0, "history": [],
                "changed_files": list(files), "commits": [], "diff": "",
                "log_tail": ("This is a NEWLY GENERATED test that no person has reviewed yet. Decide whether the APPLICATION "
                             "contradicts the story's acceptance criteria (product_bug) or the TEST is wrong about how the "
                             "application works (script_locator or test_data).\n\nSTORY:\n" + story[:3000]
                             + "\n\nGENERATED TEST:\n" + source),
            })
            out.append({**t, "sorted": CATEGORY.get(res.category, "test_mistake"), "why": res.explanation[:400],
                        "confidence": res.confidence})
        except Exception as e:  # noqa: BLE001  (unsorted counts as a test problem: a person decides)
            out.append({**t, "sorted": "test_mistake", "why": f"Could not sort this failure automatically ({type(e).__name__})."})
    return out


def summarize(result: dict) -> dict:
    tests = result.get("tests") or []
    counts: dict[str, int] = {}
    for t in tests:
        key = t.get("sorted") or t.get("status", "")
        counts[key] = counts.get(key, 0) + 1
    blocking = result.get("status") == "failed" and (not tests or any(t.get("sorted") == "test_mistake" for t in tests))
    return {**result, "counts": counts, "blocking": blocking}


def run(project: str, story_key: str, target: dict, files: dict[str, str], triage=None, story: Optional[str] = None) -> dict:
    from app.testing.isolated_runner import run_tests
    result = run_tests(project, target, files)
    if result.get("status") == "failed" and result.get("tests"):
        result["tests"] = sort_failures(project, story or story_text(project, story_key), files, result["tests"], triage)
    return summarize(result)


def mistakes(result: dict) -> list[dict]:
    return [t for t in result.get("tests") or [] if t.get("sorted") == "test_mistake"]
