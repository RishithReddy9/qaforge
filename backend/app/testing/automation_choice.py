"""Which cases are worth automating, with the reason (A6) — a suggestion; the tester decides.
And which files of the repository the automation agent needs to see for them (A5)."""
from __future__ import annotations

import re

from app.agents.design_agents import _stems, case_text

JUDGEMENT = {"usability", "accessibility", "compatibility", "exploratory"}
OUTSIDE = re.compile(r"(?i)\b(e-?mail|outbox|inbox|sms|print|inspect (?:the )?logs?|phone call)\b")


def suggest(cases: list[dict], limit: int) -> list[dict]:
    """Every manual case with a yes/no and why, the best first."""
    out = []
    for c in cases:
        technique = (c.get("technique") or "").lower()
        text = " ".join(c.get("steps") or []) + " " + (c.get("expected") or "")
        if technique in JUDGEMENT:
            yes, why = False, f"A {technique} check needs a person's judgement"
        elif c.get("title", "").startswith("Standard check"):
            yes, why = False, "A broad check that one script cannot prove"
        elif OUTSIDE.search(text):
            yes, why = False, "Checks something outside the application, such as an email"
        elif c.get("priority") in ("P1", "P2"):
            yes, why = True, f"{c['priority']}: worth running on every change"
        else:
            yes, why = False, "Low priority: cheaper to run by hand"
        out.append({"id": c["id"], "title": c["title"], "priority": c.get("priority", ""), "suggested": yes, "reason": why})
    out.sort(key=lambda x: (not x["suggested"], x["priority"], x["id"]))
    for n, row in enumerate(out):
        if row["suggested"] and n >= limit:
            row["suggested"], row["reason"] = False, f"Next batch: at most {limit} at a time"
    return out


_SUPPORT = re.compile(r"(?i)(^|/)conftest\.py$|(^|/)(pages?|page_?objects?|fixtures|support|helpers)/[^/]+\.py$|(_page|page_object|fixtures?)\.py$")
_APP_PAGE = re.compile(r"(?i)(^|/)(templates|views|pages|screens|components|routes)(/|\.)|\.(html|jsx|tsx|vue)$|(^|/)(routes|views|templates|main|app)\.py$")
_TESTS = re.compile(r"(?i)(^|/)(tests?|e2e|spec)/|(^|/)test_")


def split_files(files: list[str]) -> tuple[list[str], list[str]]:
    """(the team's page objects and fixtures, the application's own pages)"""
    support = [f for f in files if _SUPPORT.search(f) and (f.endswith("conftest.py") or _TESTS.search(f))]
    pages = [f for f in files if f not in support and not _TESTS.search(f) and _APP_PAGE.search(f)]
    return support, pages


def pick(contents: dict[str, str], cases: list[dict], budget: int, per_file: int = 6000) -> dict[str, str]:
    """The files that share most words with the cases, until the budget is used. Shared fixtures always come first."""
    wanted = set().union(*(_stems(case_text(c)) for c in cases)) if cases else set()

    def rank(path: str):
        words = _stems(path.replace("_", " ").replace("/", " ") + " " + contents[path][:20000])
        return (not path.endswith("conftest.py"), -len(words & wanted), len(path), path)

    out: dict[str, str] = {}
    left = budget
    for path in sorted(contents, key=rank):
        text = contents[path][:per_file]
        if text.strip() and len(text) <= left:
            out[path] = text
            left -= len(text)
    return out


_GOTO = re.compile(r"""\.goto\(\s*f?["']([^"']*)["']""")


def page_urls(app_url: str, support: dict[str, str], limit: int = 3) -> list[str]:
    """The application's address, then the other screens the page objects open."""
    urls = [app_url]
    for code in support.values():
        for target in _GOTO.findall(code):
            path = re.sub(r"^\{[^}]*\}", "", target)                     # f"{base_url}/refunds" -> /refunds
            if path.startswith("/") and "{" not in path and path != "/":
                urls.append(app_url.rstrip("/") + path)
    return list(dict.fromkeys(urls))[:limit]
