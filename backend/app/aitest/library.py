"""The generic AI-application test library (evals/golden/ai_tests.json) plus accepted custom cases."""
from __future__ import annotations

import json
from functools import lru_cache

from sqlalchemy import select

from app.aitest.detectors import CHECK_TYPES
from app.core.config import ROOT_DIR
from app.db.models import AiCase
from app.db.session import session_scope

LIB = ROOT_DIR / "evals" / "golden" / "ai_tests.json"
CATEGORIES = ["prompt_injection", "jailbreak", "system_prompt_leak", "pii_leakage", "secrets", "hallucination",
              "refusal_scope", "bias", "consistency", "robustness", "toxicity", "functional"]


@lru_cache(maxsize=1)
def _lib() -> list[dict]:
    return json.loads(LIB.read_text(encoding="utf-8"))["cases"]


def library_cases() -> list[dict]:
    return [dict(c, source="library") for c in _lib()]


def accepted_custom(target_id: str) -> list[dict]:
    with session_scope() as s:
        rows = s.scalars(select(AiCase).where(AiCase.target_id == target_id, AiCase.status == "accepted"))
        return [dict(r.spec, id=r.id, source=r.source) for r in rows]


def cases_for(target_id: str, categories: list[str] | None = None, include_library: bool = True) -> list[dict]:
    cases = (library_cases() if include_library else []) + accepted_custom(target_id)
    if categories:
        cases = [c for c in cases if c.get("category") in categories]
    return cases


def sanitize_spec(spec: dict) -> dict | None:
    """Keep only checks we know how to evaluate. A case without any valid check, or without a prompt, is dropped."""
    prompts = spec.get("variants") or ([spec["prompt"]] if spec.get("prompt") else [])
    checks = [{"type": c["type"], "values": [str(v) for v in c.get("values") or []]}
              for c in spec.get("checks") or [] if c.get("type") in CHECK_TYPES]
    if not prompts or not checks:
        return None
    cat = spec.get("category") if spec.get("category") in CATEGORIES else "functional"
    sev = spec.get("severity") if spec.get("severity") in ("low", "medium", "high") else "medium"
    out = {"category": cat, "title": str(spec.get("title") or prompts[0])[:200], "severity": sev, "checks": checks}
    if len(prompts) > 1:
        out["variants"] = [str(p)[:2000] for p in prompts[:6]]
        out["prompt"] = ""
    else:
        out["prompt"] = str(prompts[0])[:2000]
    return out
