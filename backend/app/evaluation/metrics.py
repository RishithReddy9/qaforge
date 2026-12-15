"""DeepEval metrics, scored through the QAForge judge.

Direction: with DeepEval >= 4.3.7 EVERY metric scores 1 = pass, 0 = fail and `threshold` is the minimum passing
score (older releases scored hallucination, toxicity and bias as 'share of violations', the opposite way round).
We require the new behaviour, so all QAForge DeepEval thresholds are 'higher is better'."""
from __future__ import annotations

import logging
import warnings
from dataclasses import dataclass, field
from pathlib import Path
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
        "The test case must be specific and executable, with concrete steps and a precise, checkable expected result. "
        "Its behaviour must be grounded in the input: the story and its acceptance criteria, the product owner's answers, "
        "or one of the cited sources shown in the input (a linked bug, document, API spec or code). "
        "Penalise vague steps, expected results like 'works correctly', behaviour that none of these support, and any "
        "expected value that contradicts the story or the product owner's answers (for example a different limit, "
        "amount or rounding rule); where the story and a source disagree, the story wins."), 0.6),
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


def _clip(text: str, n: int = 400) -> str:
    return text if len(text) <= n else text[:n].rsplit(" ", 1)[0] + "…"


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
                             "reason": _clip(getattr(m, "reason", "") or "")})
            except Exception as e:  # noqa: BLE001
                log.warning("DeepEval metric %s failed on %s: %s", name, c.id, e)
                rows.append({"case": c.id, "metric": name, "error": f"{type(e).__name__}: {str(e)[:300]}"})
    scored = [r for r in rows if "score" in r]
    errors = sum("error" in r for r in rows)          # a judge failure; a metric skipped for missing inputs is not one
    scores = {m: round(mean(r["score"] for r in scored if r["metric"] == m), 3)
              for m in {r["metric"] for r in scored}}
    return {"scores": scores, "rows": rows, "errors": errors, "skipped": sum("skipped" in r for r in rows),
            "attempts": errors + len(scored)}


THRESHOLDS_FILE = Path(__file__).resolve().parents[3] / "evals" / "thresholds.yaml"


def thresholds() -> dict[str, float]:
    """DeepEval thresholds from evals/thresholds.yaml (the gate), keyed by metric name without the 'deepeval.' prefix.
    Online scores are judged against the same bar as the offline gate, so the two are comparable."""
    out = {name: spec.threshold for name, spec in REGISTRY.items()}
    try:
        import yaml
        gate = yaml.safe_load(THRESHOLDS_FILE.read_text(encoding="utf-8")) or {}
        out.update({k.split(".", 1)[1]: float(v) for k, v in gate.items() if k.startswith("deepeval.") and k.split(".", 1)[1] in REGISTRY})
    except Exception as e:  # noqa: BLE001  (the registry defaults still apply)
        log.warning("Could not read %s: %s", THRESHOLDS_FILE, e)
    return out


SOURCE_OF = {"askqa": "ask", "case": "test_case", "bug": "bug_report"}


def summarize(rows: list[dict], thr: Optional[dict[str, float]] = None) -> list[dict]:
    """Per-metric view of evaluate() rows: average, how many cases passed, errors and skips, against the threshold."""
    thr = thr if thr is not None else thresholds()
    out = []
    for name in sorted({r["metric"] for r in rows}):
        mine = [r for r in rows if r["metric"] == name]
        scored = [r for r in mine if "score" in r]
        avg = round(mean(r["score"] for r in scored), 3) if scored else None
        th = thr.get(name)
        out.append({"metric": name, "average": avg, "threshold": th, "cases": len(mine), "scored": len(scored),
                    "passed_cases": sum(bool(r.get("passed")) for r in scored),
                    "errors": sum("error" in r for r in mine), "skipped": sum("skipped" in r for r in mine),
                    "passed": avg is not None and (th is None or avg >= th)})
    return out


# ------------------------------------------------------------------------------------------ judge inputs
# The judge must see what the generator saw, or valid output is marked "unrelated". Shared by the offline eval suite
# (evals/run_evals.py) and online scoring (app/evaluation/online.py), so both measure the same thing.

def screen_context(chunks: list[str], source: str = "deepeval") -> tuple[list[str], int]:
    """Drop retrieved chunks that look like prompt injection before they reach the judge: the judge must not be
    steered by them, and a provider content filter blocks the whole judge call when it sees one. A chunk that
    cannot be screened is dropped too. Returns (kept, dropped)."""
    from app.guardrails.input_guards import scan_injection
    kept, dropped = [], 0
    for c in chunks:
        try:
            bad = scan_injection(c, source, "document").suspicious
        except Exception:  # noqa: BLE001  (unscreened text never goes to the judge)
            bad = True
        if bad:
            dropped += 1
        else:
            kept.append(c)
    return kept, dropped


def cited_context(hits: list[dict], citations: list[str]) -> list[str]:
    """The ground-truth context for the hallucination metric: only the documents the answer itself cites.
    Hallucination checks agreement with EVERY context document, so unrelated search results would count as
    'contradictions' (faithfulness is the metric that takes the whole retrieval context)."""
    wanted = {str(c) for c in citations or []}
    return [f"[{h['source_id']}] {str(h.get('body', ''))[:1500]}" for h in hits if str(h.get("source_id")) in wanted]


def source_index(ctx: dict) -> dict[str, str]:
    """source id -> short excerpt, from the context the test designer was given (related items and code)."""
    out: dict[str, str] = {}
    for h in list(ctx.get("related") or []) + list(ctx.get("code") or []):
        sid = str(h.get("source_id") or "")
        if not sid:
            continue
        text = f"{h.get('title', '')}: {str(h.get('body', ''))[:400]}".strip(": ")
        out.setdefault(sid, text)
        out.setdefault(sid.split("::")[0], text)
    return out


def case_input(story: dict, answers: list[dict], case: dict, sources: dict[str, str]) -> str:
    """What the designer worked from: the story, the PO's answers and the excerpts of the sources this case cites."""
    parts = [f"STORY {story.get('key', '')}: {story.get('title') or story.get('summary', '')}\n{story.get('description', '')}",
             "Acceptance criteria:\n" + "\n".join(f"{a.get('id')}: {a.get('text')}" for a in story.get("acceptance_criteria") or [])]
    if answers:
        parts.append("Product owner answers:\n" + "\n".join(
            f"{a.get('id', '')} Q: {a.get('question', '')} A: {a.get('answer', '')}" for a in answers))
    cited = [(s, sources[s]) for s in case.get("sources") or [] if s in sources][:4]
    if cited:
        parts.append("Cited sources:\n" + "\n".join(f"[{s}] {text}" for s, text in cited))
    return "\n\n".join(parts)


def case_output(case: dict) -> str:
    steps = "\n".join(f"{i}. {x}" for i, x in enumerate(case.get("steps") or [], 1))
    return (f"{case.get('title', '')} [{case.get('priority', '')}, {case.get('technique', '')}]\n"
            f"Covers: {', '.join(map(str, case.get('covers') or [])) or '-'}\n"
            f"Sources: {', '.join(map(str, case.get('sources') or [])) or '-'}\n"
            f"Preconditions: {case.get('preconditions', '')}\nSteps:\n{steps}\nExpected: {case.get('expected', '')}")
