"""DeepEval judge: DeepEval metrics use THIS model, and every call goes through the QAForge LLM gateway.

That means DeepEval inherits all the platform rules without extra code: PII redaction, the tier chain with
fallbacks (GenAI Lab -> Azure Foundry -> ...), the data policy, caching, token budgets, metering and tracing.
Judge calls use the `judge` tier, which is meant to be a different model family from the generators.

DeepEval telemetry is switched off (nothing is sent to Confident AI) unless you set the variable yourself."""
from __future__ import annotations

import asyncio
import os
from typing import Any, Optional

os.environ.setdefault("DEEPEVAL_TELEMETRY_OPT_OUT", "YES")   # governance: no data leaves through DeepEval

from deepeval.models import DeepEvalBaseLLM  # noqa: E402  (ImportError here = deepeval not installed)

from app.llm.gateway import gateway  # noqa: E402

SYSTEM = ("You are a precise, impartial evaluation judge. Follow the instructions in the user message exactly. "
          "Judge only from the material provided; never use outside knowledge to excuse or confirm a claim.")


class QAForgeJudge(DeepEvalBaseLLM):
    def __init__(self, tier: str = "judge", sensitive: bool = False):
        self.tier, self.sensitive = tier, sensitive
        super().__init__(model=f"qaforge/{tier}")

    def load_model(self, *args: Any, **kwargs: Any) -> "QAForgeJudge":
        return self

    def generate(self, prompt: Any, schema: Optional[type] = None, **kwargs: Any) -> Any:
        res = gateway.complete(tier=self.tier, agent="deepeval_judge", schema=schema, sensitive=self.sensitive,
                               temperature=0.0, max_tokens=4000,
                               messages=[{"role": "system", "content": SYSTEM},
                                         {"role": "user", "content": str(prompt)}])
        return res.data if schema is not None else res.text

    async def a_generate(self, prompt: Any, schema: Optional[type] = None, **kwargs: Any) -> Any:
        return await asyncio.to_thread(self.generate, prompt, schema=schema)

    def get_model_name(self, *args: Any, **kwargs: Any) -> str:
        return f"qaforge-gateway/{self.tier}"
