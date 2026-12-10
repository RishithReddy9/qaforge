"""Turn the text scorecard printed by evals/run_evals.py into JSON + a Markdown PR comment, compared with a baseline.
Usage: python scripts/ci/scorecard.py evals.log --json scorecard.json --md scorecard.md [--baseline baseline.json]"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

LINE = re.compile(r"^(PASS|FAIL)\s+(\S+)\s+(MISSING|-?\d+\.\d+)(?:\s+\(threshold ([^)]*)\))?")
MARK = "<!-- qaforge-eval-scorecard -->"


def parse(text: str) -> dict:
    rows = {}
    for ln in text.splitlines():
        m = LINE.match(ln.strip())
        if m:
            status, name, val, th = m.groups()
            rows[name] = {"status": status, "value": None if val == "MISSING" else float(val), "threshold": th}
    return rows


def render(rows: dict, base: dict | None, header: str) -> str:
    failed = [k for k, r in rows.items() if r["status"] == "FAIL"]
    out = [MARK, f"### QAForge eval scorecard: {'all metrics pass' if rows and not failed else f'{len(failed)} metric(s) below threshold' if rows else 'no scorecard produced'}",
           header, "", "| Metric | Score | Threshold | vs main | |", "|---|---:|---:|---:|---|"]
    for k, r in rows.items():
        v = "missing" if r["value"] is None else f"{r['value']:.2f}"
        d = ""
        if base and k in base and r["value"] is not None and base[k].get("value") is not None:
            diff = r["value"] - base[k]["value"]
            d = "same" if abs(diff) < 0.005 else f"{diff:+.2f}"
        out.append(f"| `{k}` | {v} | {r['threshold'] or ''} | {d} | {'✅' if r['status'] == 'PASS' else '❌'} |")
    if not rows:
        out.append("| (evals did not print a scorecard: see the job log) | | | | ❌ |")
    out.append("\n_Real models, nightly baseline from `main`. Lower is better for metrics ending in `_max`._")
    return "\n".join(out) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("log")
    ap.add_argument("--json", required=True)
    ap.add_argument("--md", required=True)
    ap.add_argument("--baseline")
    ap.add_argument("--header", default="")
    a = ap.parse_args()
    rows = parse(Path(a.log).read_text(encoding="utf-8", errors="replace"))
    base = json.loads(Path(a.baseline).read_text()) if a.baseline and Path(a.baseline).exists() else None
    Path(a.json).write_text(json.dumps(rows, indent=1))
    Path(a.md).write_text(render(rows, base, a.header), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
