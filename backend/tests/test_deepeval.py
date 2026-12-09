"""DeepEval plumbing, offline: real DeepEval metrics run, but the model behind the judge is scripted.
This proves QAForgeJudge speaks DeepEval's protocol and that scores/directions are handled right. It says nothing
about judge QUALITY: that needs the live model (python scripts/dev.py check with QAFORGE_LLM_MODE=live)."""
import types
import typing

import pytest

pytest.importorskip("deepeval")

from pydantic import BaseModel  # noqa: E402

from app.evaluation import judge as judge_mod  # noqa: E402
from app.evaluation.metrics import EvalCase, evaluate  # noqa: E402


def _build(tp, name=""):
    """A minimal valid value for a pydantic field type: lists of one item, 'yes' for verdicts, short strings."""
    origin = typing.get_origin(tp)
    if origin is typing.Union or (hasattr(types, "UnionType") and origin is types.UnionType):
        args = [a for a in typing.get_args(tp) if a is not type(None)]
        return _build(args[0], name) if args else None
    if origin is typing.Literal:
        opts = typing.get_args(tp)
        return "yes" if "yes" in opts else opts[0]
    if origin in (list, typing.List):
        return [_build(typing.get_args(tp)[0], name)]
    if isinstance(tp, type) and issubclass(tp, BaseModel):
        return tp(**{f: _build(i.annotation, f) for f, i in tp.model_fields.items()})
    if tp is str:
        return "Orders can be refunded up to the paid amount." if name != "verdict" else "yes"
    if tp is int:
        return 1
    if tp is float:
        return 0.9
    if tp is bool:
        return True
    return None


class Scripted:
    """Stands in for gateway.complete: answers every DeepEval schema with a 'yes' verdict style value."""
    def __init__(self):
        self.calls = []

    def complete(self, **kw):
        self.calls.append(kw)
        schema = kw.get("schema")
        if schema is None:
            return types.SimpleNamespace(text="8", data=None)
        return types.SimpleNamespace(text="", data=_build(schema))


@pytest.fixture
def scripted(monkeypatch):
    s = Scripted()
    monkeypatch.setattr(judge_mod, "gateway", s)
    return s


def test_judge_routes_through_the_gateway_with_the_judge_tier(scripted):
    j = judge_mod.QAForgeJudge()
    out = j.generate("is this fine?")
    assert out == "8" and scripted.calls[0]["tier"] == "judge" and scripted.calls[0]["temperature"] == 0.0
    assert scripted.calls[0]["agent"] == "deepeval_judge"


def test_answer_relevancy_runs_and_scores_high_when_all_verdicts_are_yes(scripted):
    case = EvalCase("q1", "How much can I refund?", "You can refund up to the amount paid.", metrics=("answer_relevancy",))
    res = evaluate([case])
    row = res["rows"][0]
    assert "error" not in row, row
    assert row["score"] >= 0.9 and row["passed"] and res["errors"] == 0


def test_metrics_that_need_context_are_skipped_not_failed(scripted):
    case = EvalCase("q2", "q", "a", metrics=("faithfulness",))        # no retrieval_context
    res = evaluate([case])
    assert "skipped" in res["rows"][0] and res["errors"] == 0 and res["scores"] == {}


def test_a_judge_failure_is_an_error_row_and_counts(scripted, monkeypatch):
    def boom(**kw):
        raise RuntimeError("judge down")
    monkeypatch.setattr(scripted, "complete", boom)
    res = evaluate([EvalCase("q3", "q", "a", metrics=("answer_relevancy",))])
    assert res["errors"] == 1 and "judge down" in res["rows"][0]["error"]


def test_eval_suite_scores_deepeval_metrics_and_keys_match_the_gate(scripted, monkeypatch):
    """Runs evals/run_evals.py's DeepEval step end to end with a scripted judge (mock agents produce the artifacts)."""
    import importlib.util
    from pathlib import Path

    import yaml
    spec = importlib.util.spec_from_file_location("run_evals", Path(__file__).resolve().parents[2] / "evals" / "run_evals.py")
    ev = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ev)
    results: dict = {}
    ev.eval_triage(results)
    ev.eval_story(results)
    assert ev.ARTIFACTS["cases"] and ev.ARTIFACTS.get("bugs"), "earlier evals must leave artifacts for DeepEval"
    monkeypatch.setattr(ev, "settings", types.SimpleNamespace(is_mock_llm=False, default_project=ev.PROJECT))
    out: dict = {}
    ev.eval_deepeval(out)
    gate = yaml.safe_load((Path(ev.HERE) / "thresholds.yaml").read_text())
    produced = {k for k in out if not k.startswith("_")}
    wanted = {k for k in gate if k.startswith("deepeval.")}
    assert produced <= wanted, f"metrics without a threshold: {produced - wanted}"
    assert {"deepeval.answer_relevancy", "deepeval.test_case_quality", "deepeval.error_rate_max"} <= produced
    assert out["deepeval.error_rate_max"] == 0, out["_details.deepeval"]["rows"][:3]


def test_eval_deepeval_is_skipped_in_mock_mode():
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("run_evals2", Path(__file__).resolve().parents[2] / "evals" / "run_evals.py")
    ev = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ev)
    out: dict = {}
    ev.eval_deepeval(out)
    assert not [k for k in out if k.startswith("deepeval.")] and "skipped" in out["_details.deepeval"]
