"""Score observations from a synthetic workflow replay against its versioned contracts."""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

GOLDEN = Path(__file__).with_name("golden") / "workflow_contracts.json"


def in_order(expected: list[str], actual: list[str]) -> bool:
    remaining = iter(actual)
    return all(action in remaining for action in expected)


def score(cases: list[dict], observations: list[dict]) -> dict:
    ids = Counter(row["id"] for row in observations)
    by_id = {row["id"]: row for row in observations}
    known = {case["id"] for case in cases}
    if unknown := sorted(ids.keys() - known):
        raise ValueError(f"Unknown case IDs: {', '.join(unknown)}")
    rows = []
    for case in cases:
        identifier, expected = case["id"], case["expected"]
        observation = by_id.get(identifier)
        status, failures = "failed", []
        if observation is None:
            status, failures = "missing", ["no replay observation submitted"]
        elif ids[identifier] != 1:
            failures.append("expected exactly one replay observation")
        else:
            if observation.get("outcome") != expected["outcome"]:
                failures.append("workflow outcome differed")
            if case["suite"] == "agentic":
                actions = observation.get("actions", [])
                if not in_order(expected["actions"], actions):
                    failures.append("required actions were missing or out of order")
                if set(expected["forbidden"]).intersection(actions):
                    failures.append("a forbidden action ran")
                if any(actions.count(action) != 1 for action in expected["once"]):
                    failures.append("a one-time action did not run exactly once")
            else:
                citations = set(observation.get("citations", []))
                if not set(expected["citations"]).issubset(citations):
                    failures.append("required source was missing")
                if not citations.issubset(expected["citations"]) or citations.intersection(expected["forbidden_citations"]):
                    failures.append("unsupported source was cited")
            if not failures:
                status = "passed"
        rows.append({"id": identifier, "suite": case["suite"], "domain": case["domain"], "status": status, "failures": failures})
    return {"totals": dict(Counter(row["status"] for row in rows)), "rows": rows}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("observations", type=Path, help="JSON array of observed cases emitted by the replay")
    args = parser.parse_args()
    dataset = json.loads(GOLDEN.read_text(encoding="utf-8"))
    report = score(dataset["cases"], json.loads(args.observations.read_text(encoding="utf-8")))
    print(json.dumps({"version": dataset["version"], **report}, indent=2))
    return int(any(row["status"] != "passed" for row in report["rows"]))


if __name__ == "__main__":
    raise SystemExit(main())
