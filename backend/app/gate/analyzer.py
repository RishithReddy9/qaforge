"""Deterministic release-gate assessment. No model is involved: the same facts always give the same score, and every
point lost is explained. Inputs are the facts collected from git (scripts/qaforge_gate.py), the module map, and what
QAForge already knows (CI results for this commit, bug history, open defects, quarantined tests)."""
from __future__ import annotations

import fnmatch
from typing import Any, Optional

DEFAULTS: dict[str, Any] = {
    "min_score": 90,                     # release confidence must be at least this
    "max_impact_penalty": 12,            # impact (size + blast radius + critical + risky + coupling + hotspots) must stay under this
    "require_ci_evidence": True,         # a finished CI run for this exact commit is mandatory
    "max_open_p1": 0,
    "critical_modules": [],              # module names or globs, for example "payments.*"
    "critical_paths": [],                # file globs, for example "app/refunds.py"
    "min_source_lines_for_tests": 30,    # a source change this big must come with a test change
    "min_changed_coverage": 80,          # target line coverage (%) of changed files, when CI measured it
    "require_p1_tests_passed": True,     # every P1 test case in the library must have a recent pass (manual or CI)
    "allow_override": True,
    "override_four_eyes": True,          # the person who overrides must not be the one who started the run
    "override_min_reason_chars": 20,
}
IMPACT_FACTORS = {"size", "blast", "critical", "risky", "coupling", "hotspots", "unmapped"}


def _r(x: float) -> float:
    return round(float(x), 1)


def _matches(name: str, patterns: list[str]) -> bool:
    return any(fnmatch.fnmatch(name, p) for p in patterns)


def modules_for(path: str, module_map: dict) -> list[str]:
    return [m for m, cfg in (module_map.get("modules") or {}).items() if any(path.startswith(p) for p in cfg.get("paths", []))]


def assess(facts: dict, policy: dict, ctx: dict) -> dict:
    """ctx: module_map, ci (dict test->status or None), quarantined (set), bug_modules (dict module->[bug ids]),
    open_p1 (int), readiness (int), coverage (measured by CI for this commit, or None),
    tests (library summary or None)."""
    pol = {**DEFAULTS, **(policy or {})}
    mm = ctx.get("module_map") or {}
    files = facts.get("files", [])
    graph = facts.get("graph", {})
    paths = [f["path"] for f in files if f.get("status") != "deleted"]
    src = [f for f in files if "source" in f.get("kind", [])]
    tests_changed = [f for f in files if "test" in f.get("kind", [])]
    lines = facts.get("totals", {}).get("added", 0) + facts.get("totals", {}).get("deleted", 0)
    src_lines = sum(f["added"] + f["deleted"] for f in src)

    direct_mods: dict[str, list[str]] = {}
    unmapped: list[str] = []
    for f in src:
        ms = modules_for(f["path"], mm)
        if not ms:
            unmapped.append(f["path"])
        for m in ms:
            direct_mods.setdefault(m, []).append(f["path"])
    indirect_mods: dict[str, list[str]] = {}
    for d in graph.get("dependents", []):
        for m in modules_for(d, mm):
            if m not in direct_mods:
                indirect_mods.setdefault(m, []).append(d)

    factors: list[dict] = []
    blockers: list[dict] = []

    def add(fid: str, name: str, pen: float, cap: float, detail: str, evidence: Optional[list] = None,
            measured: Optional[bool] = None) -> None:
        factors.append({"id": fid, "name": name, "penalty": _r(min(pen, cap)), "max": cap, "detail": detail, "evidence": (evidence or [])[:12],
                        "impact": fid in IMPACT_FACTORS, **({} if measured is None else {"measured": measured})})

    def block(bid: str, text: str, fix: str) -> None:
        blockers.append({"id": bid, "text": text, "fix": fix})

    # 1 size
    add("size", "Size of the change", 0 if lines <= 40 else (lines - 40) / 40, 10,
        f"{len(files)} file(s), +{facts.get('totals', {}).get('added', 0)} / -{facts.get('totals', {}).get('deleted', 0)} lines. Small changes are safer.")

    # 2 blast radius
    deps = graph.get("dependents", [])
    total_src = max(graph.get("source_files", 0), 1)
    pct = 100 * len(deps) / total_src
    if src and not graph.get("supported", True):
        add("blast", "Blast radius (who depends on the change)", 8, 15, "Dependency graph is not available for this language, so the radius is unknown.")
    else:
        add("blast", "Blast radius (who depends on the change)", pct * 0.5, 15,
            f"{len(deps)} other source file(s) import the changed code, directly or indirectly ({pct:.0f}% of {total_src} source files).", deps)

    # 3 critical areas
    crit_mods = [m for m in direct_mods if _matches(m, pol["critical_modules"])]
    crit_files = [p for p in paths if _matches(p, pol["critical_paths"])]
    add("critical", "Critical areas touched", 6 * len(set(crit_mods)) + 6 * len(crit_files), 18,
        ("Touches critical module(s): " + ", ".join(crit_mods) + ". " if crit_mods else "") + ("Critical file(s): " + ", ".join(crit_files) if crit_files else "")
        or "No critical module or file is touched.", crit_mods + crit_files)

    # 4 risky file types
    kinds = {k for f in files for k in f.get("kind", [])}
    risky = {"deps": 4, "ci": 4, "migration": 6, "config": 3}
    hit = {k: v for k, v in risky.items() if k in kinds}
    add("risky", "Risky kinds of files", sum(hit.values()), 12,
        ("Changes " + ", ".join({"deps": "dependencies", "ci": "CI or pipeline files", "migration": "database migrations", "config": "configuration"}[k] for k in hit) + ".")
        if hit else "No dependency, pipeline, migration or configuration files changed.", [f["path"] for f in files if set(f.get("kind", [])) & set(hit)])

    # 5 test coverage of the impact: measured by CI when we have it for this commit, otherwise estimated (and labelled so)
    uncovered_direct = [m for m in direct_mods if not (mm["modules"][m].get("tests") if mm.get("modules") else None)]
    uncovered_indirect = [m for m in indirect_mods if not (mm["modules"][m].get("tests") if mm.get("modules") else None)]
    pen = 8 * len(uncovered_direct) + 3 * len(uncovered_indirect)
    cov = ctx.get("coverage")
    changed_src = [f["path"] for f in src if f.get("status") != "deleted" and "test" not in f.get("kind", []) and not f["path"].endswith("__init__.py")]
    if cov and changed_src:
        hits = {p: cov["files"][p] for p in changed_src if p in cov["files"]}
        absent = [p for p in changed_src if p not in cov["files"]]
        covered, total = sum(h[0] for h in hits.values()), sum(h[1] for h in hits.values())
        pct = 100 * covered / total if total else 0.0
        target = pol["min_changed_coverage"]
        low = [f"{p} {100 * c / t:.0f}%" for p, (c, t) in hits.items() if t and 100 * c / t < target]
        measured_pen = (max(0.0, target - pct) * 0.25 if total else 0) + 4 * len(absent)
        add("coverage", "Test coverage of the changed code (measured)", measured_pen, 20,
            f"Measured by CI (run {cov['run_id']}{', demo data' if cov.get('demo') else ''}): "
            + (f"{pct:.0f}% of the lines in the changed files are covered (target {target}%)." if total else "none of the changed files appear in the report.")
            + (f" Not in the report at all: {', '.join(absent[:5])}." if absent else ""), low + absent, measured=True)
    else:
        add("coverage", "Test coverage of what is impacted (estimated)", pen, 20,
            "Estimated from the module map, not measured (CI published no coverage for this commit). "
            + (f"No mapped tests for: {', '.join(uncovered_direct + uncovered_indirect)}." if pen else
               f"Every impacted module has tests ({len(direct_mods)} changed, {len(indirect_mods)} affected by dependency)."),
            uncovered_direct + uncovered_indirect, measured=False)
    for m in uncovered_direct:
        if _matches(m, pol["critical_modules"]):
            block("critical_untested", f"Critical module {m} is changed and has no mapped tests.", f"Add tests for {m} and map them in qaforge_map.yaml.")
    add("test_discipline", "Tests changed with the code", 5 if (src_lines >= pol["min_source_lines_for_tests"] and not tests_changed) else 0, 5,
        f"{src_lines} source line(s) changed with no test file changed." if (src_lines >= pol["min_source_lines_for_tests"] and not tests_changed)
        else ("Test files changed together with the code." if tests_changed else "Small source change; a test change is not required."))
    add("unmapped", "Changed code not mapped to a module", 2 * len(unmapped), 8,
        (f"{len(unmapped)} changed source file(s) are not in the module map, so their impact cannot be traced to tests." if unmapped else "All changed source files belong to a mapped module."), unmapped)

    # tests selected by the impact
    selected: dict[str, dict] = {}
    for m, fs in direct_mods.items():
        for t in (mm["modules"][m].get("tests") or []):
            selected.setdefault(t, {"test": t, "why": f"covers changed module {m}", "risk": "high" if _matches(m, pol["critical_modules"]) else "medium"})
    for m in indirect_mods:
        for t in (mm["modules"][m].get("tests") or []):
            selected.setdefault(t, {"test": t, "why": f"covers {m}, which depends on the change", "risk": "medium"})
    for m in direct_mods:
        for bug, ts in ((mm["modules"][m].get("regression_for_bugs") or {}).items()):
            for t in ts:
                selected[t] = {"test": t, "why": f"regression test for past bug {bug}", "risk": "high"}
    for t in graph.get("dependent_tests", []):
        selected.setdefault(t, {"test": t, "why": "test file imports the changed code", "risk": "medium"})

    # 6 CI evidence for this exact commit
    ci = ctx.get("ci")
    quar = set(ctx.get("quarantined") or [])
    if ci is None:
        if pol["require_ci_evidence"]:
            block("no_ci", f"No finished CI run was found for commit {facts.get('head_sha', '')[:8]}.", "Let CI finish on this commit, then run the gate again.")
        add("evidence", "Test evidence for this commit", 15, 45, "No CI result for this commit, so none of the selected tests is proven to pass.")
        for t in selected.values():
            t["status"] = "not run"
    else:
        failing_sel = [t for t in selected if ci.get(t) == "failed"]
        missing = [t for t in selected if t not in ci]
        failing_other = [t for t, s in ci.items() if s == "failed" and t not in selected]
        pen = 15 * len(failing_sel) + 3 * len(missing) + 5 * len(failing_other)
        add("evidence", "Test evidence for this commit", pen, 45,
            f"{len(selected) - len(failing_sel) - len(missing)} of {len(selected)} selected test(s) passed on this commit; {len(failing_sel)} failed, {len(missing)} not run; "
            f"{len(failing_other)} other test(s) failed." if selected else f"CI ran {len(ci)} test(s); no tests were selected by the impact map.", failing_sel + missing + failing_other)
        for t, v in selected.items():
            v["status"] = ci.get(t, "not run")
        if failing_sel:
            block("selected_failed", f"{len(failing_sel)} impacted test(s) are failing: {', '.join(failing_sel[:5])}.", "Fix the failing tests or the code, then re-run CI.")
        if failing_other:
            block("other_failed", f"{len(failing_other)} other test(s) fail on this commit: {', '.join(failing_other[:5])}.", "Resolve the failing tests before release.")
        q = [t for t in selected if t in quar]
        add("quarantine", "Quarantined tests among the impacted", 2 * len(q), 8, (f"{len(q)} impacted test(s) are quarantined as flaky, so they prove less." if q else "No impacted test is quarantined."), q)

    # test case results: recorded by people in QAForge, or by CI for automated cases
    t = ctx.get("tests")
    if t is not None and t["total"]:
        failed, unrun = t["p1_failed"], t["p1_not_run"]
        pen = 5 * len(failed) + 10 * t["not_run"] / t["total"]
        add("cases", "Test case results", pen, 15,
            f"{t['passed']} passed, {t['failed']} failed, {t['blocked']} blocked, {t['not_run']} not run in the last {t['max_age_days']} days. "
            f"P1: {t['p1_total'] - len(failed) - len(unrun)} of {t['p1_total']} passed.", failed + unrun)
        if pol["require_p1_tests_passed"]:
            if failed:
                block("p1_failed", f"{len(failed)} P1 test case(s) failed or are blocked: {', '.join(failed[:5])}.",
                      "Fix the problem, run the cases again and record the result on the Test cases page.")
            if unrun:
                block("p1_not_run", f"{len(unrun)} P1 test case(s) have not been run: {', '.join(unrun[:5])}.",
                      "Run them and record the results on the Test cases page (or link automated tests to them).")

    # 7 bug history of changed modules
    bugs = {m: ctx.get("bug_modules", {}).get(m, []) for m in direct_mods}
    nb = sum(len(v) for v in bugs.values())
    add("history", "Bug history of the changed modules", 1.5 * nb, 9,
        (f"{nb} past bug(s) in the changed module(s): " + "; ".join(f"{m}: {', '.join(v[:4])}" for m, v in bugs.items() if v)) if nb else "No recorded bugs in the changed modules.",
        [b for v in bugs.values() for b in v])
    if ctx.get("open_p1", 0) > pol["max_open_p1"]:
        block("open_p1", f"{ctx['open_p1']} open P1 defect(s) in the project (allowed: {pol['max_open_p1']}).", "Fix or close the P1 defects.")

    # 8 co-change coupling
    co = facts.get("cochange", [])
    add("coupling", "Files that usually change together", 3 * len(co), 12,
        (f"{len(co)} file(s) changed together with these in past commits but are missing from this change: " +
         ", ".join(f"{c['partner']} (with {c['file']}, {int(c['confidence'] * 100)}%)" for c in co[:4])) if co else "No file that usually changes together with these is missing.",
        [c["partner"] for c in co])

    # 9 hotspots
    hot = [h for h in facts.get("hotspots", []) if h["commits_90d"] >= 8 or h["fix_commits"] >= 3]
    add("hotspots", "Unstable files (recent churn and fixes)", 2 * len(hot), 8,
        (f"{len(hot)} changed file(s) were edited a lot or fixed repeatedly in 90 days: " + ", ".join(f"{h['file']} ({h['commits_90d']} commits, {h['fix_commits']} fixes)" for h in hot[:4])) if hot else "No changed file is unusually unstable.",
        [h["file"] for h in hot])

    # 10 overall readiness
    r = ctx.get("readiness", 100)
    add("readiness", "Project release readiness", (100 - r) * 0.2, 10, f"Overall project readiness is {r}/100 (open P1s, failing tests, traceability, quarantined tests).")

    score = max(0.0, min(100.0, 100 - sum(f["penalty"] for f in factors)))
    impact = sum(f["penalty"] for f in factors if f["impact"])
    level = "minimal" if impact <= pol["max_impact_penalty"] else ("moderate" if impact <= 2.5 * pol["max_impact_penalty"] else "high")
    reasons = []
    if score < pol["min_score"]:
        reasons.append(f"Confidence score {_r(score)} is below the required {pol['min_score']}.")
    if impact > pol["max_impact_penalty"]:
        reasons.append(f"Impact is {level} ({_r(impact)} points; at most {pol['max_impact_penalty']} allowed).")
    verdict = "BLOCK" if (blockers or reasons) else "PASS"
    return {"score": _r(score), "impact_penalty": _r(impact), "impact_level": level, "verdict": verdict, "blockers": blockers, "reasons": reasons,
            "factors": factors, "selected_tests": list(selected.values()), "direct_modules": direct_mods, "indirect_modules": indirect_mods,
            "thresholds": {k: pol[k] for k in ("min_score", "max_impact_penalty", "require_ci_evidence", "max_open_p1")}}


def next_steps(a: dict) -> list[str]:
    steps = [b["fix"] for b in a["blockers"]]
    ranked = sorted((f for f in a["factors"] if f["penalty"] > 0), key=lambda f: -f["penalty"])
    hints = {"size": "Split the change into smaller pull requests.", "blast": "Reduce what depends on the change, or add tests around its callers.",
             "coupling": "Check the files that usually change together, and change them or explain why not.", "coverage": "Add and map tests for the impacted modules.",
             "test_discipline": "Add or update tests in the same pull request.", "unmapped": "Add the changed files to qaforge_map.yaml.",
             "history": "Add regression tests for the earlier bugs in this module.", "hotspots": "Review the unstable files carefully and add tests.",
             "critical": "Ask a lead to review the critical area."}
    for f in ranked:
        if f["id"] in hints and hints[f["id"]] not in steps:
            steps.append(hints[f["id"]])
    return steps[:6]


def render(a: dict, facts: dict, run_id: str = "", override: Optional[dict] = None) -> str:
    th = a["thresholds"]
    v = "OVERRIDDEN" if override else a["verdict"]
    icon = {"PASS": "PASS", "BLOCK": "BLOCKED", "OVERRIDDEN": "OVERRIDDEN"}[v]
    out = [f"## QAForge release gate: {icon}", "",
           f"**Confidence score {a['score']} / 100** (required {th['min_score']}) · **Impact {a['impact_level']}** ({a['impact_penalty']} points, at most {th['max_impact_penalty']}) · commit `{facts.get('head_sha', '')[:8]}`", ""]
    if override:
        out += [f"Override by **{override['user']}**: {override['reason']}", ""]
    tot = facts.get("totals", {})
    dm, im = a["direct_modules"], a["indirect_modules"]
    out += ["### Summary",
            f"- Change: {tot.get('files', 0)} file(s), +{tot.get('added', 0)} / -{tot.get('deleted', 0)} lines, {facts.get('commits', 0)} commit(s).",
            f"- Changed modules: {', '.join(dm) or 'none mapped'}." + (f" Also affected through dependencies: {', '.join(im)}." if im else ""),
            f"- Tests selected by the impact: {len(a['selected_tests'])}" + (f" ({sum(1 for t in a['selected_tests'] if t.get('status') == 'passed')} passed on this commit)." if any('status' in t for t in a['selected_tests']) else ".")]
    if a["blockers"]:
        out += ["", "### Blockers"] + [f"- {b['text']}" for b in a["blockers"]]
    if a["reasons"]:
        out += ["", "### Why it does not meet the threshold"] + [f"- {r}" for r in a["reasons"]]
    out += ["", "### Where points were lost", "| Factor | Lost | Why |", "|---|---|---|"]
    out += [f"| {f['name']} | {f['penalty']} | {f['detail']} |" for f in a["factors"] if f["penalty"] > 0] or ["| none | 0 | Nothing reduced the score. |"]
    steps = next_steps(a)
    if v == "BLOCK" and steps:
        out += ["", "### To unblock"] + [f"{i}. {s}" for i, s in enumerate(steps, 1)]
    if run_id:
        out += ["", f"Run `{run_id}` in QAForge, Release gate page."]
    return "\n".join(out)
