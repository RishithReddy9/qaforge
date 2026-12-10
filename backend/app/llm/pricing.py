"""What a model call costs.

Prices are list prices in USD per 1M tokens from models.yaml, so the figures are what the same tokens cost on the public API.
A company gateway or an Azure agreement may bill differently: edit models.yaml to match your rate card.
A model with no price is reported as "unpriced", never silently as free."""
from __future__ import annotations

import os
import re

from sqlalchemy import select

from app.core.observability import audit
from app.db.models import LLMCall, WorkflowRun
from app.db.session import session_scope


def _short(ref: str) -> str:
    """'genailab/genailab-maas-gpt-5.4-mini' -> 'gpt-5.4-mini' (the name an Azure deployment is likely to carry)."""
    return re.sub(r"^genailab-maas-", "", ref.rsplit("/", 1)[-1]).lower()


def _env_price(name: str) -> float:
    try:
        return max(0.0, float(os.getenv(name, "") or 0))
    except ValueError:
        return 0.0


def price_of(ref: str) -> tuple[float, float]:
    """(input, output) USD per 1M tokens; (0, 0) when unknown."""
    from app.llm.gateway import load_config

    models = load_config().get("models", {})
    own = models.get(ref) or {}
    if own.get("price_in") or own.get("price_out"):
        return float(own.get("price_in") or 0), float(own.get("price_out") or 0)
    if ref.startswith("azure/"):
        # An Azure ref is the owner's deployment name. An explicit price in .env wins; otherwise a deployment named
        # after a known model ("gpt-5.4-mini", "my-gpt-5.4-mini") takes that model's price.
        env = _env_price("AZURE_PRICE_IN_PER_M"), _env_price("AZURE_PRICE_OUT_PER_M")
        if any(env):
            return env
        name = ref[len("azure/"):].lower()
        known = sorted(((_short(k), v) for k, v in models.items() if v.get("price_in") or v.get("price_out")),
                       key=lambda kv: -len(kv[0]))
        for short, v in known:
            # followed by "-mini"/"-nano"/"-lite" it is a different, cheaper model, not this one
            if re.search(re.escape(short) + r"(?![.\d]|-(mini|nano|lite|codex|pro)(?![a-z]))", name):
                return float(v.get("price_in") or 0), float(v.get("price_out") or 0)
    return 0.0, 0.0


def cost_of(ref: str, tokens_in: int, tokens_out: int) -> float:
    p_in, p_out = price_of(ref)
    return (tokens_in * p_in + tokens_out * p_out) / 1_000_000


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
            value = cost_of(c.model, c.tokens_in, c.tokens_out)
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
