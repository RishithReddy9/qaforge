"""Test coverage report: how well a workspace's application is covered by test cases, functionally and non-functionally.

Counts approved cases in the library only (drafts and rejected ones prove nothing). "Covered" means a case exists;
whether it passed is shown next to it. This is not code coverage, which CI measures (see app/coverage)."""
from __future__ import annotations

from sqlalchemy import select

from app.agents.nfr_checks import NON_FUNCTIONAL
from app.db.base import utcnow
from app.db.models import Requirement, TestCase
from app.db.session import session_scope
from app.reporting import pdf, reports
from app.testing import library

FUNCTIONAL_LABELS = {"happy_path": "Happy path", "boundary": "Boundary values", "equivalence": "Equivalence classes",
                     "negative": "Negative", "decision_table": "Decision table", "state_transition": "State transition",
                     "past_bug": "Past bug (regression)", "exploratory": "Exploratory", "": "Not classified (hand-written)"}


def _results(rows: list[dict]) -> dict:
    return {"cases": len(rows), "passed": sum(r["result"] == "passed" for r in rows),
            "failed": sum(r["result"] in ("failed", "blocked") for r in rows), "not_run": sum(r["result"] == "not_run" for r in rows)}


def _split(rows: list[dict]) -> dict:
    non = [r for r in rows if r["technique"] in NON_FUNCTIONAL]
    return {"functional": len(rows) - len(non), "non_functional": len(non),
            "missing_non_functional": [t for t in NON_FUNCTIONAL if not any(r["technique"] == t for r in non)]}


def data(project: str) -> dict:
    cases = library.cases(project)
    with session_scope() as s:
        requirement_of = {c.id: (c.requirement_id, c.covers or []) for c in
                          s.scalars(select(TestCase).where(TestCase.project == project, TestCase.status == "published"))}
        stories = [(r.id, r.external_id, r.title, r.status, [a["id"] for a in r.acceptance_criteria or []])
                   for r in s.scalars(select(Requirement).where(Requirement.project == project).order_by(Requirement.external_id))]

    by_type = []
    known = set(NON_FUNCTIONAL) | set(FUNCTIONAL_LABELS)
    for technique, label in FUNCTIONAL_LABELS.items():
        rows = [c for c in cases if c["technique"] == technique or (technique == "" and c["technique"] not in known)]
        if rows:
            by_type.append({"type": label, "kind": "functional", **_results(rows)})
    for technique in NON_FUNCTIONAL:            # always listed, so a gap shows as zero
        by_type.append({"type": technique.capitalize(), "kind": "non-functional", **_results([c for c in cases if c["technique"] == technique])})

    story_rows = []
    for rid, key, title, status, criteria in stories:
        mine = [c for c in cases if requirement_of.get(c["case_id"], (None,))[0] == rid]
        covered = {x for c in mine for x in requirement_of[c["case_id"]][1]}
        story_rows.append({"story": key, "title": title, "status": status, "criteria": len(criteria),
                           "criteria_covered": sum(a in covered for a in criteria), **_split(mine), **_results(mine)})

    modules = []
    for name in sorted({c["module"] for c in cases}):
        rows = [c for c in cases if c["module"] == name]
        modules.append({"module": name or "(no module)", **_split(rows), **_results(rows)})

    split = _split(cases)
    criteria = sum(r["criteria"] for r in story_rows)
    return {"project": project, "generated_at": utcnow().isoformat() + "Z",
            "summary": {**_results(cases), **split, "ai_generated": sum(c["origin"] == "ai" for c in cases),
                        "stories": len(story_rows), "stories_with_cases": sum(r["cases"] > 0 for r in story_rows),
                        "criteria": criteria, "criteria_covered": sum(r["criteria_covered"] for r in story_rows),
                        "functional_results": _results([c for c in cases if c["technique"] not in NON_FUNCTIONAL]),
                        "non_functional_results": _results([c for c in cases if c["technique"] in NON_FUNCTIONAL])},
            "by_type": by_type, "stories": story_rows, "modules": modules}


def _pct(part: int, whole: int) -> str:
    return f"{round(100 * part / whole)}%" if whole else "-"


def sections(d: dict) -> list[dict]:
    s = d["summary"]
    fr, nr = s["functional_results"], s["non_functional_results"]
    missing = ", ".join(s["missing_non_functional"])
    return [
        pdf.section("Summary", ["Measure", "Value"], [
            ["Stories with at least one test case", f"{s['stories_with_cases']} of {s['stories']} ({_pct(s['stories_with_cases'], s['stories'])})"],
            ["Acceptance criteria covered", f"{s['criteria_covered']} of {s['criteria']} ({_pct(s['criteria_covered'], s['criteria'])})"],
            ["Functional test cases", f"{s['functional']} ({fr['passed']} passed, {fr['failed']} failed or blocked, {fr['not_run']} not run)"],
            ["Non-functional test cases", f"{s['non_functional']} ({nr['passed']} passed, {nr['failed']} failed or blocked, {nr['not_run']} not run)"],
            ["Generated by QAForge", f"{s['ai_generated']} of {s['cases']} approved cases"],
            ["Non-functional types with no case", missing or "none"]], [4, 7],
            note="Counts approved test cases. 'Covered' means a case exists; the results say whether it passed."),
        pdf.section("By test type", ["Type", "Kind", "Cases", "Passed", "Failed or blocked", "Not run"],
                    [[t["type"], t["kind"], t["cases"], t["passed"], t["failed"], t["not_run"]] for t in d["by_type"]], [4, 3, 1, 1, 2, 1]),
        pdf.section("By user story", ["Story", "Title", "Criteria covered", "Functional", "Non-functional", "Passed", "Missing non-functional types"],
                    [[r["story"], r["title"], f"{r['criteria_covered']}/{r['criteria']}", r["functional"], r["non_functional"], f"{r['passed']}/{r['cases']}",
                      "all missing: no test cases" if not r["cases"] else ", ".join(r["missing_non_functional"]) or "none"] for r in d["stories"]],
                    [2, 5, 2, 2, 2, 1, 5], empty="No stories yet."),
        pdf.section("By module", ["Module", "Functional", "Non-functional", "Passed", "Failed or blocked", "Not run"],
                    [[m["module"], m["functional"], m["non_functional"], m["passed"], m["failed"], m["not_run"]] for m in d["modules"]],
                    [5, 2, 2, 1, 2, 1], empty="No test cases yet."),
    ]


def title(d: dict) -> str:
    return f"Test coverage report: {d['project']}"


def to_pdf(d: dict) -> bytes:
    return pdf.render(title(d), f"Generated {d['generated_at']}", sections(d))


def to_html(d: dict) -> str:
    body = ""
    for sec in sections(d):
        body += f"<h2>{reports._e(sec['title'])}</h2>" + (f"<p>{reports._e(sec['note'])}</p>" if sec["note"] else "")
        if sec["rows"]:
            body += reports._table(sec["headers"], sec["rows"])
    return reports._page(title(d), body)
