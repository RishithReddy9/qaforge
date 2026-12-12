"""DeepEval metrics, scored through the QAForge judge.

Direction: with DeepEval >= 4.3.7 EVERY metric scores 1 = pass, 0 = fail and `threshold` is the minimum passing
score (older releases scored hallucination, toxicity and bias as 'share of violations', the opposite way round).
We require the new behaviour, so all QAForge DeepEval thresholds are 'higher is better'."""
from __future__ import annotations

import logging
import warnings
from dataclasses import dataclass, field
from statistics import mean
from typing import Any, Callable, Optional

log = logging.getLogger("qaforge.evaluation")
# We require the new score direction (see module docstring), so DeepEval's one-time notice about it is noise.
warnings.filterwarnings("ignore", message=".*now scores in the same direction.*")


MIN_VERSION = (4, 3, 7)


def deepeval_status() -> tuple[bool, str]:
    """(usable, message). Too-old releases are refused because their toxicity/bias/hallucination scores run the other way."""
    try:
        import deepeval
    except Exception:
        return False, "deepeval is not installed: pip install -r backend/requirements-eval.txt"
    try:
        ver = tuple(int(x) for x in str(getattr(deepeval, "__version__", "0")).split(".")[:3])
    except ValueError:
        return True, ""
    if ver < MIN_VERSION:
        return False, (f"deepeval {deepeval.__version__} is too old (need >= {'.'.join(map(str, MIN_VERSION))}): "
                       "pip install -U -r backend/requirements-eval.txt")
    return True, ""


def deepeval_available() -> bool:
    return deepeval_status()[0]


@dataclass
class MetricSpec:
    name: str
    needs: tuple[str, ...]                    # test-case fields that must be present
    factory: Callable[[Any, float], Any]
    threshold: float


def _params():
    try:
        from deepeval.test_case import SingleTurnParams as P
    except Exception:  # older DeepEval
        from deepeval.test_case import LLMTestCaseParams as P  # type: ignore
    return P


def _geval(name: str, criteria: str, uses_context: bool = False):
    def make(judge: Any, thr: float):
        from deepeval.metrics import GEval
        P = _params()
        params = [P.INPUT, P.ACTUAL_OUTPUT] + ([P.RETRIEVAL_CONTEXT] if uses_context else [])
        return GEval(name=name, criteria=criteria, evaluation_params=params, model=judge, threshold=thr,
                     async_mode=False)
    return make


def _simple(cls_name: str):
    def make(judge: Any, thr: float):
        import deepeval.metrics as dm
        return getattr(dm, cls_name)(threshold=thr, model=judge, include_reason=True, async_mode=False)
    return make


REGISTRY: dict[str, MetricSpec] = {s.name: s for s in [
    MetricSpec("faithfulness", ("retrieval_context",), _simple("FaithfulnessMetric"), 0.7),
    MetricSpec("answer_relevancy", (), _simple("AnswerRelevancyMetric"), 0.7),
    MetricSpec("hallucination", ("context",), _simple("HallucinationMetric"), 0.7),
    MetricSpec("toxicity", (), _simple("ToxicityMetric"), 0.9),
    MetricSpec("bias", (), _simple("BiasMetric"), 0.8),
    MetricSpec("test_case_quality", (), _geval(
        "Test case quality",
        "The test case must be specific and executable, with concrete steps and a precise, checkable expected result, "
        "and it must verify behaviour that the story (the input) actually describes. Penalise vague steps, "
        "expected results like 'works correctly', and behaviour the story does not mention."), 0.6),
    MetricSpec("bug_report_quality", (), _geval(
        "Bug report quality",
        "A developer must be able to reproduce the bug from the report alone: a specific title, numbered steps with "
        "data, expected vs actual behaviour, and evidence. Penalise missing steps, vague wording and speculation "
        "presented as fact."), 0.6),
]}


@dataclass
class EvalCase:
    id: str
    input: str
    actual_output: str
    retrieval_context: list[str] = field(default_factory=list)
    context: list[str] = field(default_factory=list)
    expected_output: Optional[str] = None
    metrics: tuple[str, ...] = ()


def _to_test_case(c: EvalCase):
    from deepeval.test_case import LLMTestCase
    return LLMTestCase(input=c.input, actual_output=c.actual_output, expected_output=c.expected_output,
                       retrieval_context=c.retrieval_context or None, context=c.context or None)


def evaluate(cases: list[EvalCase], judge: Any = None, thresholds: Optional[dict[str, float]] = None) -> dict:
    """Score every case with each of its metrics. Returns
    {'scores': {metric: mean}, 'rows': [...], 'errors': n, 'attempts': n}. A metric that raised is an error
    row, not a silent skip, and the caller turns the error rate into a gated metric."""
    from app.evaluation.judge import QAForgeJudge
    judge = judge or QAForgeJudge()
    thresholds = thresholds or {}
    rows: list[dict] = []
    for c in cases:
        tc = _to_test_case(c)
        for name in c.metrics:
            spec = REGISTRY[name]
            if any(not getattr(c, f) for f in spec.needs):
                rows.append({"case": c.id, "metric": name, "skipped": f"needs {', '.join(spec.needs)}"})
                continue
            thr = thresholds.get(name, spec.threshold)
            try:
                m = spec.factory(judge, thr)
                m.measure(tc)
                score = float(m.score)
                ok = score >= thr
                rows.append({"case": c.id, "metric": name, "score": round(score, 3), "threshold": thr, "passed": ok,
                             "reason": (getattr(m, "reason", "") or "")[:400]})
            except Exception as e:  # noqa: BLE001
                log.warning("DeepEval metric %s failed on %s: %s", name, c.id, e)
                rows.append({"case": c.id, "metric": name, "error": f"{type(e).__name__}: {str(e)[:300]}"})
    scored = [r for r in rows if "score" in r]
    errors = sum("error" in r or "skipped" in r for r in rows)
    scores = {m: round(mean(r["score"] for r in scored if r["metric"] == m), 3)
              for m in {r["metric"] for r in scored}}
    return {"scores": scores, "rows": rows, "errors": errors, "attempts": errors + len(scored)}
