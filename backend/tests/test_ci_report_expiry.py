"""A run whose uploaded reports GitHub has deleted says so, instead of 'no test report published'."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "mcp-servers"))

import github_actions_ci as gha  # noqa: E402


def _with_artifacts(monkeypatch, artifacts):
    monkeypatch.setattr(gha, "_pages", lambda path, key: artifacts)


def test_all_artifacts_expired_is_reported_as_expired(monkeypatch):
    _with_artifacts(monkeypatch, [{"name": "reports", "expired": True}])
    assert gha._no_results_reason({"id": 1, "run_attempt": 1}) == "expired"


def test_no_artifacts_is_no_report(monkeypatch):
    _with_artifacts(monkeypatch, [])
    assert gha._no_results_reason({"id": 1, "run_attempt": 1}) == "no_report"


def test_a_live_artifact_without_results_is_no_report(monkeypatch):
    _with_artifacts(monkeypatch, [{"name": "reports", "expired": True}, {"name": "logs", "expired": False}])
    assert gha._no_results_reason({"id": 1, "run_attempt": 1}) == "no_report"
    assert [a["name"] for a in gha._artifacts({"id": 1, "run_attempt": 1})] == ["logs"]
