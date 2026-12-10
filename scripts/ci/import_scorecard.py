"""Load a scorecard from a CI run into this database's eval_results, so the Evals page shows it in the trends.
CI runs use throw-away databases; download the `eval-scorecard` or `foundry-scorecard` artifact and import it here:

  gh run download <run-id> -n eval-scorecard -D scorecards
  python scripts/ci/import_scorecard.py scorecards/scorecard.json --when 2026-12-09T20:30:00

JSON shape (written by scripts/ci/scorecard.py and evals/azure_safety.py): {metric: {"status": "PASS"|"FAIL", "value": 0.9, "threshold": "0.8"}}."""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("file")
    ap.add_argument("--when", help="ISO time of the CI run (default: now). Use it so the trend shows the real date.")
    a = ap.parse_args(argv)
    from app.db.base import utcnow
    from app.db.models import EvalResult
    from app.db.session import init_db, session_scope
    rows = json.loads(Path(a.file).read_text(encoding="utf-8"))
    ts = datetime.fromisoformat(a.when) if a.when else utcnow()
    init_db()
    n = 0
    with session_scope() as s:
        for metric, r in rows.items():
            if r.get("value") is None:
                continue
            th = r.get("threshold")
            try:
                th = float(th) if th not in (None, "", "None") else None
            except ValueError:
                th = None
            s.add(EvalResult(ts=ts, suite=metric.split(".")[0], metric=metric, value=float(r["value"]), threshold=th,
                             passed=r.get("status") == "PASS", details={"imported_from": Path(a.file).name}))
            n += 1
    print(f"imported {n} metric(s) from {a.file}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
