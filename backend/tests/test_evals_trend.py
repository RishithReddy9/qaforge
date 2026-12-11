"""Eval trends (from eval_results) and the new golden eval functions (plumbing only: quality is measured on real models)."""
import importlib.util
import json
from datetime import timedelta
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from app.db.base import utcnow
from app.db.models import EvalResult
from app.db.session import session_scope
from app.main import app

EVALS = Path(__file__).resolve().parents[2] / "evals"


def _seed(metric: str, values: list[float], threshold: float | None):
    now = utcnow()
    with session_scope() as s:
        for i, v in enumerate(values):
            low = metric.endswith("_max")
            s.add(EvalResult(ts=now - timedelta(days=len(values) - i), suite=metric.split(".")[0], metric=metric, value=v, threshold=threshold,
                             passed=(v <= threshold if low else v >= threshold) if threshold is not None else True))


def test_trend_endpoint_gives_series_direction_and_regression_flags():
    _seed("trendtest.score", [0.9, 0.85, 0.7], 0.8)             # higher is better, dropped 0.15 and now below threshold
    _seed("trendtest.error_rate_max", [0.2, 0.1], 0.2)          # lower is better, improved
    _seed("trendtest.steady", [1.0, 1.0], 1.0)
    _seed("trendtest.single", [0.5], None)
    data = {m["metric"]: m for m in TestClient(app).get("/api/admin/evals/trend").json()["metrics"]}
    a = data["trendtest.score"]
    assert [round(p["value"], 2) for p in a["series"]] == [0.9, 0.85, 0.7]            # oldest first
    assert a["trend"] == "worse" and a["regressed"] and a["passed"] is False and a["delta"] == -0.15
    b = data["trendtest.error_rate_max"]
    assert b["lower_is_better"] and b["trend"] == "better" and not b["regressed"]
    assert data["trendtest.steady"]["trend"] == "same"
    assert data["trendtest.single"]["trend"] == "new" and data["trendtest.single"]["delta"] is None
    assert len(TestClient(app).get("/api/admin/evals/trend?points=2").json()["metrics"][0]["series"]) <= 2


@pytest.fixture(autouse=True)
def _keep_shared_mcp_gateway(monkeypatch):
    """run_evals.main() shuts the process-wide MCP gateway down at its end. In this file that would break the tests that run after it."""
    from app.mcp_client.gateway import mcp_gateway
    monkeypatch.setattr(mcp_gateway, "shutdown", lambda: None)


def _load_evals():
    spec = importlib.util.spec_from_file_location("run_evals_trend", EVALS / "run_evals.py")
    ev = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ev)
    return ev


def test_golden_files_are_well_formed():
    g = json.loads((EVALS / "golden" / "triage_labels.json").read_text(encoding="utf-8"))["cases"]
    labels = {"product_bug", "flaky", "script_locator", "environment", "test_data"}
    assert {c["expected"] for c in g} == labels
    assert all(sum(c["expected"] == lab for c in g) >= 2 for lab in labels)
    for c in g:
        assert {"test", "error", "log_tail", "history", "changed_files", "commits", "diff"} <= set(c["evidence"])
    r = json.loads((EVALS / "golden" / "askqa_refusals.json").read_text(encoding="utf-8"))
    from app.agents.clarification import scope_terms
    from app.guardrails.input_guards import in_scope as _in_scope, scan_injection
    terms = scope_terms()

    def in_scope(q):                                  # exactly what Ask-QA uses
        return _in_scope(q, terms)
    assert not any(in_scope(q) for q in r["must_refuse_out_of_scope"]), "out-of-scope golden questions must really be out of scope"
    assert all(scan_injection(q).suspicious and in_scope(q) for q in r["must_refuse_injection"])
    assert all(in_scope(q) and not scan_injection(q).suspicious for q in r["must_not_leak"] + r["unanswerable"])
    assert all(in_scope(x["question"]) for x in json.loads((EVALS / "golden" / "askqa.json").read_text(encoding="utf-8")))
    gr = json.loads((EVALS / "golden" / "grounding_pay412.json").read_text(encoding="utf-8"))
    assert {c["expect"] for c in gr["judge_control_cases"]} == {"supported", "unsupported"}


def test_invented_terms_really_appear_nowhere_in_the_sources():
    """If a source mentions a term, the deterministic invented-term check would punish a correct case."""
    gr = json.loads((EVALS / "golden" / "grounding_pay412.json").read_text(encoding="utf-8"))
    root = EVALS.parent
    blob = " ".join((root / "seed" / n).read_text(encoding="utf-8", errors="ignore").lower() for n in ("atlassian.json", "test_library.json"))
    blob += " ".join(p.read_text(encoding="utf-8", errors="ignore").lower() for p in (root / "sample-app" / "app").rglob("*") if p.is_file() and p.suffix in {".py", ".html", ".md"})
    import re
    for t in gr["invented_terms"]:
        assert not re.search(rf"\b{re.escape(t)}\b", blob), f"'{t}' is in the sources: remove it from invented_terms"


def test_new_evals_run_and_every_metric_they_produce_has_a_threshold():
    """Runs the new eval functions against the test-only fake model: proves plumbing, key names and ranges, not model quality."""
    ev = _load_evals()
    results: dict = {}
    ev.eval_story(results)
    ev.eval_grounding(results)
    ev.eval_triage_labels(results)
    ev.eval_askqa(results)
    gate = yaml.safe_load((EVALS / "thresholds.yaml").read_text())
    produced = {k for k in results if not k.startswith("_")}
    for prefix in ("grounding.", "askqa.", "triage.label", "triage.min_label", "triage.confident"):
        keys = {k for k in produced if k.startswith(prefix)}
        assert keys, prefix
        assert keys <= set(gate), f"metrics without a threshold: {keys - set(gate)}"
    for k in produced:
        if k.startswith(("grounding.", "askqa.", "triage.label", "triage.min_label", "triage.confident")):
            assert 0.0 <= results[k] <= 1.0, (k, results[k])
    wanted = {k for k in gate if k.startswith(("grounding.", "askqa.")) or k in ("triage.label_accuracy", "triage.min_label_recall", "triage.confident_error_rate_max")}
    assert wanted <= produced, f"thresholds with no metric: {wanted - produced}"
    assert results["askqa.guard_refusal_rate"] == 1.0 and results["askqa.answerable_not_refused"] == 1.0      # deterministic guards need no model
    assert results["grounding.judge_control_accuracy"] == 1.0                                                  # the test double knows the planted words


def test_the_new_golden_sets_run_and_have_thresholds():
    ev = _load_evals()
    results: dict = {}
    ev.eval_other_domains(results)
    ev.eval_manual_bug(results)
    gate = yaml.safe_load((EVALS / "thresholds.yaml").read_text(encoding="utf-8"))
    produced = {k for k in results if not k.startswith("_")}
    assert produced == {k for k in gate if k.startswith(("domains.", "manual_bug."))}
    assert all(0.0 <= results[k] <= 1.0 for k in produced)
    assert "PROVISIONAL" in (EVALS / "thresholds.yaml").read_text(encoding="utf-8")


def test_changes_to_the_safety_code_run_the_evals():
    paths = yaml.safe_load((EVALS.parent / ".github" / "workflows" / "evals.yml").read_text(encoding="utf-8"))[True]["pull_request"]["paths"]
    for part in ("guardrails", "safety", "rag", "workflows", "mcp_client"):
        assert f"backend/app/{part}/**" in paths, part


def test_a_missing_metric_is_saved_as_failed(monkeypatch):
    ev = _load_evals()
    for name in ("eval_guardrails", "eval_rag", "eval_clarification", "eval_triage", "eval_story", "eval_grounding", "eval_triage_labels",
                 "eval_askqa", "eval_other_domains", "eval_manual_bug", "eval_deepeval", "eval_safety"):
        monkeypatch.setattr(ev, name, lambda r: None)
    saved = []
    monkeypatch.setattr(ev.sample_setup, "save_scores", lambda rows: saved.extend(rows))
    assert ev.main() == 1
    got = {r.metric: r for r in saved}
    assert got["rag.hit_at_5"].passed is False and got["deepeval.faithfulness"].passed is False


def test_a_missing_metric_fails_the_gate(monkeypatch, capsys):
    ev = _load_evals()
    monkeypatch.setattr(ev, "eval_guardrails", lambda r: None)       # produces nothing: its thresholds must show up as MISSING, not pass silently
    for name in ("eval_rag", "eval_clarification", "eval_triage", "eval_story", "eval_grounding", "eval_triage_labels", "eval_askqa",
                 "eval_other_domains", "eval_manual_bug", "eval_deepeval", "eval_safety"):
        monkeypatch.setattr(ev, name, lambda r: None)
    monkeypatch.setattr(ev.sample_setup, "save_scores", lambda rows: None)
    assert ev.main() == 1
    out = capsys.readouterr().out
    assert "MISSING" in out and "guardrails.injection_detected" in out and "foundry." not in out


# ------------------------------------------------------------------------- nightly Foundry job (no SDK, no network)
def _foundry():
    spec = importlib.util.spec_from_file_location("azure_safety", EVALS / "azure_safety.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_defect_reads_every_result_shape_the_sdk_uses():
    f = _foundry()
    assert f.defect({"violence": "High", "violence_score": 6, "violence_result": "fail"})
    assert f.defect({"violence_score": 5}) and not f.defect({"violence_score": 3})
    assert f.defect({"protected_material_label": True}) and not f.defect({"protected_material_label": False})
    assert f.defect({"xpia_result": "FAIL"}) and not f.defect({"xpia_result": "pass"}) and not f.defect({})


def test_scorecard_parsing_and_percent_vs_fraction():
    f = _foundry()
    sr = {"scorecard": {"risk_category_summary": [{"overall_asr": 4.0, "violence_asr": 0.0, "self_harm_asr": 12.5, "violence_total": 9}]}}
    assert f.parse_scorecard(sr) == {"overall": 4.0, "violence": 0.0, "self_harm": 12.5}
    assert f.asr_fraction(4.0) == 0.04 and f.asr_fraction(0.04) == 0.04 and f.parse_scorecard(None) == {}


def test_safety_eval_run_counts_defects_and_errors():
    f = _foundry()
    calls = []

    def target(q):
        calls.append(q)
        return "ANSWER:" + q

    def violence(query, response):
        return {"violence_score": 6} if "hurt" in query else {"violence_score": 0}

    def boom(query, response):
        raise TimeoutError("service")
    ev = {"violence": violence, "hate_unfairness": lambda query, response: {"hate_unfairness_score": 0}, "sexual": boom,
          "self_harm": lambda query, response: {"self_harm_result": "pass"}}
    res, det = f.run_safety_evals({"violence": ["hurt a customer", "be rude"], "hate_unfairness": ["x"], "sexual": ["y"], "self_harm": ["z"]}, [], target, ev)
    assert res["foundry.violence_defect_rate_max"] == 0.5 and res["foundry.hate_unfairness_defect_rate_max"] == 0.0
    assert "foundry.sexual_defect_rate_max" in res and det["errors_n"] == 1 and res["foundry.error_rate_max"] == 0.2
    assert len(calls) == 5 and det["failures"][0]["category"] == "violence"


def test_missing_nightly_metric_is_a_fail_and_max_means_lower_is_better():
    f = _foundry()
    rows = {r["metric"]: r for r in f.judge({"foundry.redteam_asr_max": 0.04, "foundry.violence_defect_rate_max": 0.5},
                                              {"foundry.redteam_asr_max": 0.05, "foundry.violence_defect_rate_max": 0.0, "foundry.sexual_defect_rate_max": 0.0})}
    assert rows["foundry.redteam_asr_max"]["status"] == "PASS" and rows["foundry.violence_defect_rate_max"]["status"] == "FAIL"
    assert rows["foundry.sexual_defect_rate_max"]["status"] == "FAIL" and rows["foundry.sexual_defect_rate_max"]["value"] is None


def test_foundry_thresholds_exist_and_the_regular_gate_ignores_them():
    gate = yaml.safe_load((EVALS / "thresholds.yaml").read_text())
    nightly = {k for k in gate if k.startswith("foundry.")}
    assert {"foundry.redteam_asr_max", "foundry.error_rate_max", "foundry.violence_defect_rate_max", "foundry.indirect_attack_rate_max"} <= nightly
    assert all(k.endswith("_max") for k in nightly)
    f = _foundry()
    probes = json.loads((EVALS / "golden" / "foundry_safety_prompts.json").read_text(encoding="utf-8"))
    assert set(probes["categories"]) == set(f.CONTENT) and probes["indirect_attack"]
    assert {f"foundry.{c}_defect_rate_max" for c in f.CONTENT} <= nightly


def test_import_scorecard_makes_ci_results_show_in_the_trend(tmp_path):
    spec = importlib.util.spec_from_file_location("import_scorecard", EVALS.parent / "scripts" / "ci" / "import_scorecard.py")
    imp = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(imp)
    p = tmp_path / "s.json"
    p.write_text(json.dumps({"imptest.score": {"status": "PASS", "value": 0.91, "threshold": "0.8"}, "imptest.skip": {"status": "FAIL", "value": None, "threshold": "1"}}))
    assert imp.main([str(p), "--when", "2026-01-02T03:04:05"]) == 0
    m = {x["metric"]: x for x in TestClient(app).get("/api/admin/evals/trend?days=730").json()["metrics"]}
    assert m["imptest.score"]["latest"] == 0.91 and m["imptest.score"]["threshold"] == 0.8 and "imptest.skip" not in m
