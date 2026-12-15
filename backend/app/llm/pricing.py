"""What a model call costs.

Prices are list prices in USD per 1M tokens from models.yaml, so the figures are what the same tokens cost on the public API.
A company gateway or an Azure agreement may bill differently: edit models.yaml to match your rate card.
A model with no price is reported as "unpriced", never silently as free."""
from __future__ import annotations

import json
import math
import os
import re
from functools import lru_cache

from sqlalchemy import select

from app.core.observability import audit
from app.db.models import LLMCall, WorkflowRun
from app.db.session import session_scope


def _short(ref: str) -> str:
    """'genailab/genailab-maas-gpt-5.4-mini' -> 'gpt-5.4-mini' (the name an Azure deployment is likely to carry)."""
    return re.sub(r"^genailab-maas-", "", ref.rsplit("/", 1)[-1]).lower()


def model_ref(provider: str, model: str) -> str:
    """Normalize older embedding rows that stored only the deployment name."""
    if not model or model == "-" or not provider or provider == "-" or model.startswith(f"{provider}/"):
        return model
    return f"{provider}/{model}"


def _rate(value) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        parsed = float(value)
        return parsed if math.isfinite(parsed) and parsed >= 0 else None
    except (ValueError, TypeError, OverflowError):
        return None


@lru_cache(maxsize=4)
def _overrides(raw: str) -> dict:
    try:
        values = json.loads(raw)
    except ValueError:
        return {}
    return values if isinstance(values, dict) else {}


def rates_of(ref: str, tier: str = "") -> tuple[float | None, float | None]:
    """USD per 1M tokens. A missing rate is different from an explicitly free rate."""
    from app.llm.gateway import load_config

    override = _overrides(os.getenv("LLM_MODEL_RATES_JSON", "{}")).get(ref)
    if isinstance(override, dict):
        return _rate(override.get("input")), _rate(override.get("output"))
    config = load_config()
    models = config.get("models", {})
    own = models.get(ref) or {}
    if own.get("price_in") or own.get("price_out"):
        return _rate(own.get("price_in")), _rate(own.get("price_out"))

    if ref.startswith("azure/"):
        name = ref.partition("/")[2].lower()
        deployed_embed = os.getenv("AZURE_SEARCH_EMBEDDING_DEPLOYMENT", "").strip().lower()
        if tier == "embedding" or (deployed_embed and name == deployed_embed) or "text-embedding-" in name:
            rate = _rate(os.getenv("AZURE_EMBEDDING_PRICE_IN_PER_M")) if name == deployed_embed else None
            if rate is not None:
                return rate, 0.0
            base = os.getenv("AZURE_EMBEDDING_BASE_MODEL", "").strip().lower() if name == deployed_embed else ""
            embedding_prices = config.get("embedding_reference_prices", {})
            if not base:
                base = next((m for m in embedding_prices
                             if re.search(rf"(?<![a-z0-9]){re.escape(m)}(?![a-z0-9])", name)), "")
            return _rate(embedding_prices.get(base)), 0.0

        # Prefer the model's reference price. The legacy Azure rate applies only
        # to an alias whose model name cannot be identified from the rate card.
        known = sorted(((_short(k), v) for k, v in models.items() if v.get("price_in") or v.get("price_out")),
                       key=lambda kv: -len(kv[0]))
        for short, v in known:
            if re.search(r"(?<![a-z0-9])" + re.escape(short) + r"(?![.\d]|-(mini|nano|lite|codex|pro|chat|preview)(?![a-z]))", name):
                return _rate(v.get("price_in")), _rate(v.get("price_out"))
        return _rate(os.getenv("AZURE_PRICE_IN_PER_M")), _rate(os.getenv("AZURE_PRICE_OUT_PER_M"))

    return None, 0.0 if tier == "embedding" else None


def price_of(ref: str) -> tuple[float, float]:
    """Compatibility accessor for callers that use zero to represent missing rates."""
    p_in, p_out = rates_of(ref)
    return p_in or 0.0, p_out or 0.0


def estimate(ref: str, tokens_in: int, tokens_out: int, tier: str = "") -> float | None:
    p_in, p_out = rates_of(ref, tier)
    if (tokens_in and p_in is None) or (tokens_out and p_out is None):
        return None
    return (tokens_in * (p_in or 0) + tokens_out * (p_out or 0)) / 1_000_000


def cost_of(ref: str, tokens_in: int, tokens_out: int, tier: str = "") -> float:
    return estimate(ref, tokens_in, tokens_out, tier) or 0.0


def backfill() -> dict:
    """Price the calls that were recorded as $0 because no price was configured then. Calls that already have a cost are
    left alone, so a later price change does not rewrite history. Run at startup; does nothing when there is nothing to do."""
    priced = 0
    added = 0.0
    runs: set[str] = set()
    with session_scope() as s:
        rows = s.scalars(select(LLMCall).where(LLMCall.cost_usd == 0, LLMCall.cache_hit.is_(False), LLMCall.status == "ok",
                                               (LLMCall.tokens_in + LLMCall.tokens_out) > 0))
        for c in rows:
            value = cost_of(model_ref(c.provider, c.model), c.tokens_in, c.tokens_out, c.tier)
            if value:
                c.cost_usd = value
                priced += 1
                added += value
                if c.run_id:
                    runs.add(c.run_id)
        s.flush()
        for run in s.scalars(select(WorkflowRun).where(WorkflowRun.id.in_(runs))):
            run.cost_usd = sum(s.scalars(select(LLMCall.cost_usd).where(LLMCall.run_id == run.id)))
    if priced:
        audit("system", "llm_cost_backfilled", "llm_calls", {"calls": priced, "usd": round(added, 4)})
    return {"calls": priced, "usd": added}
