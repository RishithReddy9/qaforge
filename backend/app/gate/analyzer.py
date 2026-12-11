"""Test evidence for a change. No model is involved: the same facts always give the same answer.

Two separate lists, never added together:
  * evidence — what has actually been tested for this change. Anything missing or failing is a warning.
  * risk     — things about the code that make a change worth a closer look. Advice only.
There is no score and nothing is blocked: a person decides what to release."""
from __future__ import annotations

import fnmatch
import re
from typing import Any, Optional

DEFAULTS: dict[str, Any] = {
    "critical_modules": [],              # set per workspace: module names or globs, for example "billing.*"
    "critical_paths": [],                # file globs, for example "app/billing/*"
    "min_source_lines_for_tests": 30,    # a source change this big usually comes with a test change
    "min_changed_coverage": 80,          # target line coverage (%) of changed files, when CI measured it
}
CLEAR, WARNINGS = "NO_WARNINGS", "WARNINGS"


def _matches(name: str, patterns: list[str]) -> bool:
    return any(fnmatch.fnmatch(name, p) for p in patterns)


def modules_for(path: str, module_map: dict) -> list[str]:
    return [m for m, cfg in (module_map.get("modules") or {}).items() if any(path.startswith(p) for p in cfg.get("paths", []))]


def names_it(key: str, texts: list[str]) -> bool:
    """Whether any of these texts names the issue: BUG-4 is not BUG-41."""
    pattern = re.compile(rf"(?<![A-Za-z0-9]){re.escape(key)}(?![0-9])", re.I)
    return any(pattern.search(t or "") for t in texts)


def assess(facts: dict, policy: dict, ctx: dict) -> dict:
    """ctx: module_map, ci (dict test->status, or None), quarantined (set), bug_modules (dict module->[bug ids]),
    open_p1 (list of issue keys), cases (library cases), coverage (measured by CI for this commit, or None),
    names (texts naming the change: commit messages, branch, pull request title)."""
    pol = {**DEFAULTS, **(policy or {})}
    mm = ctx.get("module_map") or {}
    modules = mm.get("modules") or {}
    files = facts.get("files", [])
    graph = facts.get("graph", {})
    paths = [f["path"] for f in files if f.get("status") != "deleted"]
    src = [f for f in files if "source" in f.get("kind", [])]
    tests_changed = [f for f in files if "test" in f.get("kind", [])]
    src_lines = sum(f["added"] + f["deleted"] for f in src)
    lines = facts.get("totals", {}).get("added", 0) + facts.get("totals", {}).get("deleted", 0)

    direct: dict[str, list[str]] = {}
    unmapped: list[str] = []
    for f in src:
        found = modules_for(f["path"], mm)
        if not found:
            unmapped.append(f["path"])
        for m in found:
            direct.setdefault(m, []).append(f["path"])
    indirect: dict[str, list[str]] = {}
    for d in graph.get("dependents", []):
        for m in modules_for(d, mm):
            if m not in direct:
                indirect.setdefault(m, []).append(d)

    # ---- the automated tests this change affects
    selected: dict[str, dict] = {}
    for m in direct:
        for t in modules.get(m, {}).get("tests") or []:
            selected.setdefault(t, {"test": t, "why": f"covers changed module {m}"})
    for m in indirect:
        for t in modules.get(m, {}).get("tests") or []:
            selected.setdefault(t, {"test": t, "why": f"covers {m}, which depends on the change"})
    for m in direct:
        for bug, tests in (modules.get(m, {}).get("regression_for_bugs") or {}).items():
            for t in tests:
                selected[t] = {"test": t, "why": f"regression test for past bug {bug}"}
    for t in graph.get("dependent_tests", []):
        selected.setdefault(t, {"test": t, "why": "test file imports the changed code"})

    evidence: list[dict] = []

    def check(cid: str, title: str, ok: bool, detail: str, items: Optional[list] = None) -> None:
        evidence.append({"id": cid, "title": title, "ok": ok, "detail": detail, "items": (items or [])[:20]})

    # ---- CI on this exact commit
    ci = ctx.get("ci")
    sha = facts.get("head_sha", "")[:8]
    if ci is None:
        check("ci", "CI has run this commit", False, f"No finished CI run was found for commit {sha}.")
        for t in selected.values():
            t["status"] = "not run"
    else:
        check("ci", "CI has run this commit", True, f"CI ran {len(ci)} test(s) on commit {sha}.")
        for name, t in selected.items():
            t["status"] = ci.get(name, "not run")
        failed = [n for n, t in selected.items() if t["status"] == "failed"]
        missing = [n for n, t in selected.items() if t["status"] == "not run"]
        if selected:
            check("affected_tests", "The affected automated tests passed", not (failed or missing),
                  f"{len(selected) - len(failed) - len(missing)} of {len(selected)} passed; {len(failed)} failed, {len(missing)} not run.", failed + missing)
        other = [n for n, status in ci.items() if status == "failed" and n not in selected]
        if other:
            check("other_tests", "No other test fails on this commit", False, f"{len(other)} test(s) outside the affected set failed.", other)
        quarantined = [n for n in selected if n in set(ctx.get("quarantined") or [])]
        if quarantined:
            check("quarantine", "No affected test is switched off", False,
                  f"{len(quarantined)} affected test(s) are skipped as unreliable, so they prove nothing here.", quarantined)

    # ---- test cases: only the ones this change affects need a recent result
    touched = set(direct) | set(indirect)
    affected = [c for c in ctx.get("cases") or []
                if c.get("module") in touched or set(c.get("automated_tests") or []) & set(selected)]
    if affected:
        failed = [c["id"] for c in affected if c["result"] in ("failed", "blocked")]
        p1_unrun = [c["id"] for c in affected if c["priority"] == "P1" and c["result"] == "not_run"]
        passed = sum(c["result"] == "passed" for c in affected)
        check("cases", "The affected test cases have a recent pass", not (failed or p1_unrun),
              f"{passed} of {len(affected)} affected case(s) passed recently; {len(failed)} failed or blocked, {len(p1_unrun)} P1 not run.",
              failed + p1_unrun)
    elif touched:
        check("cases", "The affected test cases have a recent pass", False,
              f"No test case in the library belongs to the changed area ({', '.join(sorted(touched))}).")

    # ---- open P1 bugs, except the ones this change fixes
    names = ctx.get("names") or []
    fixes = [k for k in ctx.get("open_p1") or [] if names_it(k, names)]
    others = [k for k in ctx.get("open_p1") or [] if k not in fixes]
    check("open_p1", "No open P1 bug", not others,
          (f"{len(others)} open P1 bug(s)." if others else "No open P1 bug apart from any this change fixes.")
          + (f" This change names {', '.join(fixes)}, so it is not counted against it." if fixes else ""), others)

    # ---- coverage, only when CI measured it
    cov = ctx.get("coverage")
    changed_src = [f["path"] for f in src if f.get("status") != "deleted" and "test" not in f.get("kind", []) and not f["path"].endswith("__init__.py")]
    if cov and changed_src:
        hits = {p: cov["files"][p] for p in changed_src if p in cov["files"]}
        absent = [p for p in changed_src if p not in cov["files"]]
        covered, total = sum(h[0] for h in hits.values()), sum(h[1] for h in hits.values())
        pct = 100 * covered / total if total else 0.0
        target = pol["min_changed_coverage"]
        low = [f"{p} {100 * c / t:.0f}%" for p, (c, t) in hits.items() if t and 100 * c / t < target]
        check("coverage", "The changed code is covered (measured by CI)", bool(total) and pct >= target and not absent,
              (f"{pct:.0f}% of the lines in the changed files are covered (target {target}%)." if total else "None of the changed files appear in the coverage report.")
              + (f" Not in the report: {', '.join(absent[:5])}." if absent else ""), low + absent)

    # ---- advice about the code itself
    risks: list[dict] = []

    def risk(rid: str, title: str, advice: str, items: Optional[list] = None) -> None:
        risks.append({"id": rid, "title": title, "advice": advice, "items": (items or [])[:12]})

    if lines > 400:
        risk("size", f"A large change: {len(files)} files, {lines} lines", "Smaller pull requests are easier to test and review.")
    dependents = graph.get("dependents", [])
    if src and not graph.get("supported", True):
        risk("blast", "It is not known what depends on this code", "The dependency graph is not available for this language.")
    elif dependents:
        risk("blast", f"{len(dependents)} other file(s) use the changed code", "Check the areas that depend on it.", dependents)
    critical = [m for m in direct if _matches(m, pol["critical_modules"])] + [p for p in paths if _matches(p, pol["critical_paths"])]
    if critical:
        risk("critical", "A critical area is changed", "Ask a lead to look at it.", critical)
    kinds = {k for f in files for k in f.get("kind", [])}
    words = {"deps": "dependencies", "ci": "CI or pipeline files", "migration": "database migrations", "config": "configuration"}
    if hit := [words[k] for k in words if k in kinds]:
        risk("risky_files", "Changes " + ", ".join(hit), "These affect more than the code beside them.",
             [f["path"] for f in files if set(f.get("kind", [])) & set(words)])
    untested = [m for m in [*direct, *indirect] if not modules.get(m, {}).get("tests")]
    if untested:
        risk("no_tests", "No automated test is mapped to part of the change", "Add tests and list them in qaforge_map.yaml, or test by hand.", untested)
    if src_lines >= pol["min_source_lines_for_tests"] and not tests_changed:
        risk("no_test_change", f"{src_lines} lines of code changed and no test file", "Add or update tests in the same pull request.")
    if unmapped:
        risk("unmapped", f"{len(unmapped)} changed file(s) are not in the module map", "Add them to qaforge_map.yaml so their tests can be found.", unmapped)
    bugs = [b for m in direct for b in ctx.get("bug_modules", {}).get(m, [])]
    if bugs:
        risk("history", f"{len(bugs)} past bug(s) in the changed area", "Make sure they have not come back.", bugs)
    if together := facts.get("cochange", []):
        risk("coupling", "Files that usually change together are missing", "Check whether they need the same change.",
             [f"{c['partner']} (with {c['file']})" for c in together])
    if hot := [h for h in facts.get("hotspots", []) if h["commits_90d"] >= 8 or h["fix_commits"] >= 3]:
        risk("hotspots", "Files that have been changed or fixed a lot lately", "Review them carefully.", [h["file"] for h in hot])

    warnings = [e for e in evidence if not e["ok"]]
    return {"verdict": WARNINGS if warnings else CLEAR, "evidence": evidence, "risks": risks, "selected_tests": list(selected.values()),
            "direct_modules": direct, "indirect_modules": indirect, "fixes": fixes}


def headline(a: dict) -> str:
    n = sum(not e["ok"] for e in a.get("evidence", []))
    return f"{n} warning{'s' if n != 1 else ''}" if n else "No warnings"


def render(a: dict, facts: dict, run_id: str = "") -> str:
    tot = facts.get("totals", {})
    out = [f"## QAForge test evidence: {headline(a)}", "",
           f"Commit `{facts.get('head_sha', '')[:8]}` · {tot.get('files', 0)} file(s), +{tot.get('added', 0)} / -{tot.get('deleted', 0)} lines.",
           "", "### What has been tested"]
    out += [f"- {'OK' if e['ok'] else 'WARNING'}: {e['title']}. {e['detail']}" + (f" ({', '.join(e['items'][:6])})" if e["items"] and not e["ok"] else "")
            for e in a["evidence"]]
    out += ["", "### Worth a closer look in the code (advice)"]
    out += [f"- {r['title']}. {r['advice']}" for r in a["risks"]] or ["- Nothing stands out."]
    out += ["", "This is information for the person deciding. QAForge does not block anything."]
    if run_id:
        out += ["", f"Check `{run_id}` in QAForge, Test evidence page."]
    return "\n".join(out)
