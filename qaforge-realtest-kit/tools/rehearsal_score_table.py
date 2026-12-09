#!/usr/bin/env python3
"""OFFLINE REHEARSAL, NOT PART OF THE REAL TEST.

Shows how the expected-score table in RUNBOOK.md was produced: it runs QAForge's own collector (scripts/qaforge_gate.py) and
QAForge's own scoring code (backend/app/gate/analyzer.py) on the scenario branches of a local clone. The CI results it feeds
in are ASSUMED (every test passes unless the scenario breaks one), so use it to understand the factors, never as evidence.

  python tools/rehearsal_score_table.py --qaforge C:\\qaforge --repo C:\\work\\cartcraft [--readiness 100]
Needs: QAForge's backend dependencies (the QAForge venv), because analyzer.py imports yaml.
"""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

SCEN = ["gate/safe-copy-change", "gate/critical-no-ci", "gate/failing-test", "gate/missing-cochange", "gate/hotspot-file", "gate/large-change"]


def tests_at(repo: Path, ref: str) -> list[str]:
    out = subprocess.run(["git", "ls-tree", "-r", "--name-only", ref], cwd=repo, capture_output=True, text=True).stdout.split()
    names = []
    for f in out:
        if f.startswith("tests/test_") and f.endswith(".py"):
            src = subprocess.run(["git", "show", f"{ref}:{f}"], cwd=repo, capture_output=True, text=True).stdout
            names += re.findall(r"^def (test_\w+)", src, re.M)
    return names


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--qaforge", required=True)
    ap.add_argument("--repo", required=True)
    ap.add_argument("--base", default="main")
    ap.add_argument("--readiness", type=int, default=100)
    ap.add_argument("--bugs", default="CC-5,CC-6", help="Jira bugs recorded against cart.pricing")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    qf, repo = Path(a.qaforge), Path(a.repo)
    sys.path[:0] = [str(qf / "scripts"), str(qf / "backend")]
    import qaforge_gate
    import yaml
    from app.gate import analyzer
    pol = {**analyzer.DEFAULTS, **(yaml.safe_load((qf / "backend/app/governance/policy.yaml").read_text())["release_gate"])}
    pol["critical_modules"] = ["cart.pricing"]
    mm = yaml.safe_load((repo / "qaforge_map.yaml").read_text())
    rows = []
    for br in SCEN:
        facts = qaforge_gate.collect(str(repo), a.base, br)
        tests = tests_at(repo, br)
        for label, ci in (("CI passed", {t: "passed" for t in tests}), ("no CI row", None)):
            if br == "gate/failing-test" and ci is not None:
                ci["test_coupon_not_above_total"] = "failed"
                label = "CI: 1 impacted test failed"
            if br != "gate/critical-no-ci" and ci is None:
                continue
            if br == "gate/critical-no-ci" and ci is not None:
                label = "CI passed (after re-run)"
            ctx = {"module_map": mm, "ci": ci, "quarantined": set(), "bug_modules": {"cart.pricing": a.bugs.split(",")},
                   "open_p1": 0, "readiness": a.readiness}
            r = analyzer.assess(facts, pol, ctx)
            rows.append({"branch": br, "ci": label, "score": r["score"], "impact": r["impact_penalty"], "level": r["impact_level"], "verdict": r["verdict"],
                         "blockers": [b["id"] for b in r["blockers"]], "factors": {f["id"]: f["penalty"] for f in r["factors"] if f["penalty"] > 0}})
    if a.json:
        print(json.dumps(rows, indent=1))
        return
    for x in rows:
        print(f"{x['branch']:24s} {x['ci']:28s} score {x['score']:5} impact {x['impact']:5} ({x['level']:8s}) {x['verdict']:5} blockers={x['blockers']}")
        print("    " + ", ".join(f"{k} -{v}" for k, v in x["factors"].items()))


if __name__ == "__main__":
    main()
