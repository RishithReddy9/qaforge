"""LLM gateway (PDF 7.4, BUILD_PROMPTS A8).

* Agents ask for a tier; the gateway picks the model from models.yaml.
* Fallback chain: primary GenAI Lab model (retry once) → Groq → Gemini, on timeouts, connection errors,
  429 and 5xx only. 4xx errors and guardrail blocks never fall back.
* Data policy: PII is redacted before ANY model call; external providers (Groq, Gemini, and Azure when
  AZURE_FOUNDRY_INTERNAL=false) are skipped for sensitive calls or when ALLOW_EXTERNAL_FALLBACK=false.
* Model refs in models.yaml may use ${VAR} or ${VAR1|VAR2} (first non-empty environment variable); a ref whose
  variables are all unset is dropped, so Azure deployments are used only when you configure them.
* Structured output: validated against a Pydantic schema; one repair retry on the same model, then fallback.
* Every call is traced, cached and metered (tokens, latency, cost, provider, fallback reason).
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import time
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Optional, Type

import numpy as np
import yaml
from pydantic import BaseModel

from app.core.config import settings
from app.core.observability import current_run, guardrail_event, span
from app.safety import agent_limits, nemo
from app.guardrails.input_guards import redactor, scan_injection
from app.guardrails.output_guards import SchemaError, validate_schema
from app.llm import pricing
from app.llm.providers import get_provider, is_content_filter, is_external, is_retriable, is_unavailable

log = logging.getLogger("qaforge.llm")

MODELS_FILE = Path(__file__).with_name("models.yaml")


class LLMError(Exception):
    def __init__(self, msg: str, attempts: Optional[list] = None):
        super().__init__(msg)
        self.attempts = attempts or []


class BudgetExceeded(LLMError):
    pass


class AgentBudgetExceeded(BudgetExceeded):
    """One agent used up its daily token budget (set on the Safety page)."""


class ContentBlocked(LLMError):
    """A provider's content filter blocked the request or response. Not retried on another provider."""


class EmbeddingUnavailable(Exception):
    pass


@dataclass
class LLMResult:
    text: str
    data: Optional[BaseModel]
    provider: str
    model: str
    tokens_in: int = 0
    tokens_out: int = 0
    latency_ms: int = 0
    cost_usd: float = 0.0
    fallback_used: bool = False
    cache_hit: bool = False
    attempts: list = field(default_factory=list)


@lru_cache(maxsize=1)
def load_config() -> dict:
    with open(MODELS_FILE, encoding="utf-8") as f:
        return yaml.safe_load(f)


def split_ref(ref: str) -> tuple[str, str]:
    provider, _, model = ref.partition("/")
    return provider, model


def model_caps(ref: str) -> dict:
    caps = load_config().get("models", {}).get(ref, {})
    provider, model = split_ref(ref)
    default_reasoning = provider in ("genailab", "azure") and (
        "gpt-5" in model or "codex" in model or re.match(r"o\d", model.lower().split("/")[-1]) is not None)
    return {"json_mode": caps.get("json_mode", True), "tools": caps.get("tools", True),
            "context": caps.get("context", 128000), "temperature": caps.get("temperature", not default_reasoning)}


_VAR = re.compile(r"\$\{([^}]*)\}")


def expand_ref(ref: str) -> str:
    """'azure/${A|B}' -> 'azure/<value of A, else B>'; '' when no variable is set."""
    missing = False

    def sub(m: re.Match) -> str:
        nonlocal missing
        for name in m.group(1).split("|"):
            v = os.getenv(name.strip(), "").strip()
            if v:
                return v
        missing = True
        return ""
    out = _VAR.sub(sub, ref)
    return "" if missing else out


def tier_chain(tier: str) -> list[str]:
    t = load_config()["tiers"].get(tier)
    if not t:
        raise LLMError(f"Unknown tier '{tier}'")
    chain = [r for r in (expand_ref(x) for x in [t["primary"], *t.get("fallbacks", [])]) if r]
    if not chain:
        raise LLMError(f"Tier '{tier}' has no usable model (check models.yaml and the AZURE_DEPLOYMENT_* variables)")
    return chain


def _schema_instruction(schema: Type[BaseModel]) -> str:
    js = json.dumps(schema.model_json_schema(), separators=(",", ":"))
    return ("Respond with ONLY one JSON object (no markdown, no commentary) that validates against this JSON "
            f"Schema:\n{js}")


def _est_tokens(messages: list[dict] | str) -> int:
    s = messages if isinstance(messages, str) else json.dumps(messages)
    return max(1, len(s) // 4)


def _cache_key(model_ref: str, messages: list[dict], schema: Optional[Type[BaseModel]], temperature: Optional[float]) -> str:
    raw = json.dumps({"m": model_ref, "msg": messages, "s": schema.__name__ if schema else None, "t": temperature},
                     sort_keys=True, default=str)
    return hashlib.sha256(raw.encode()).hexdigest()


def _keep_internal() -> bool:
    try:
        from app.work.settings import keep_data_internal
    except ImportError:
        return False
    from app.workspaces.context import active_key
    ctx = current_run.get()
    return bool(keep_data_internal((ctx.project if ctx else "") or active_key()))


class LLMGateway:
    # ------------------------------------------------------------------------------ chat
    def complete(self, *, tier: str, messages: list[dict], schema: Optional[Type[BaseModel]] = None,
                 agent: str = "", sensitive: bool = False, temperature: Optional[float] = 0.2,
                 max_tokens: int = 6000, inputs: Optional[dict] = None) -> LLMResult:
        """`inputs` = the structured data behind the prompt. It is handed to the provider as call metadata (real providers
        ignore it; evaluation harnesses and test doubles can use it). It is never stored or sent to a model."""
        if agent:
            agent_limits.check(agent)              # admin kill switch and per-agent daily token budget
        ctx = current_run.get()
        if ctx and ctx.tokens_used > ctx.token_budget:
            guardrail_event("action", "token_budget", "blocked", {"used": ctx.tokens_used, "budget": ctx.token_budget})
            raise BudgetExceeded(f"Run token budget exceeded ({ctx.tokens_used}/{ctx.token_budget})")

        if not sensitive:
            sensitive = _keep_internal()          # workspace setting: its data stays on internal providers

        # Input guardrail: redact PII / secrets before text reaches ANY model (internal or external)
        safe_messages, _ = redactor.redact_messages(messages)
        if nemo.required():
            user_parts = []
            for message in safe_messages:
                if message.get("role") == "system":
                    continue
                content = message.get("content", "")
                if not isinstance(content, str):
                    raise nemo.SafetyUnavailable("This input format cannot be screened by the safety services.")
                documents = re.findall(r"<untrusted_data\b[^>]*>(.*?)</untrusted_data>", content, flags=re.DOTALL)
                prompt = re.sub(r"<untrusted_data\b[^>]*>.*?</untrusted_data>", "", content, flags=re.DOTALL)
                if any(scan_injection(document, agent, "document").blocked for document in documents):
                    raise ContentBlocked("Azure Prompt Shields blocked project content. Review the source before retrying.")
                user_parts.append(prompt)
            prompt = "\n".join(user_parts)
            if scan_injection(prompt, agent, "prompt").blocked or not nemo.allows(prompt, "input", agent):
                raise ContentBlocked("The safety policy blocked this request. Review the supplied content before retrying.")
        if schema is not None:
            safe_messages = [{"role": "system", "content": _schema_instruction(schema)}, *safe_messages]

        attempts: list[dict] = []
        with span(f"llm:{tier}", "llm", agent=agent, tier=tier, sensitive=sensitive) as sp:
            chain = tier_chain(tier)
            for idx, ref in enumerate(chain):
                provider_name, model = split_ref(ref)
                external = is_external(provider_name)
                if external and sensitive:
                    attempts.append({"model": ref, "skipped": "sensitive data never leaves approved internal providers"})
                    guardrail_event("action", "data_policy", "blocked", {"model": ref, "reason": "sensitive"})
                    continue
                if external and not settings.allow_external_fallback:
                    attempts.append({"model": ref, "skipped": "ALLOW_EXTERNAL_FALLBACK=false"})
                    continue
                if not get_provider(provider_name).configured:
                    attempts.append({"model": ref, "skipped": "provider not configured"})
                    continue

                caps = model_caps(ref)
                tries = 2 if idx == 0 else 1
                for attempt in range(tries):
                    try:
                        res = self._call(ref, provider_name, model, caps, safe_messages, schema, temperature,
                                         max_tokens, agent, inputs)
                    except SchemaError as e:
                        attempts.append({"model": ref, "error": f"schema: {str(e)[:200]}"})
                        break  # schema failed even after repair → next fallback
                    except Exception as e:  # noqa: BLE001
                        if is_content_filter(e):
                            attempts.append({"model": ref, "error": f"content filter: {str(e)[:200]}", "fatal": True})
                            guardrail_event("output", "provider_content_filter", "blocked", {"model": ref})
                            self._record(agent, tier, provider_name, ref, attempts, external, sensitive, 0, 0, 0,
                                         0.0, False, "blocked", str(e)[:500])
                            raise ContentBlocked(f"{ref} blocked this content with its content filter "
                                                 "(not retried on another provider)", attempts) from e
                        if is_retriable(e):
                            attempts.append({"model": ref, "error": f"{type(e).__name__}: {str(e)[:200]}"})
                            if attempt + 1 < tries:
                                time.sleep(1.5)
                            continue
                        if is_unavailable(e):
                            # 401/403/404 from one provider (no access, bad key, quota, model not deployed): try the next model.
                            attempts.append({"model": ref, "error": f"{type(e).__name__}: {str(e)[:300]}", "unavailable": True})
                            guardrail_event("action", "provider_unavailable", "fallback", {"model": ref, "status": getattr(e, "status_code", None)})
                            break
                        attempts.append({"model": ref, "error": f"{type(e).__name__}: {str(e)[:300]}", "fatal": True})
                        if idx == 0:
                            # 4xx on the primary model = a problem with the request or config: never fall back
                            self._record(agent, tier, provider_name, ref, attempts, external, sensitive, 0, 0, 0,
                                         0.0, False, "error", str(e)[:500])
                            raise LLMError(f"{ref} failed with a non-retriable error (no fallback): {e}",
                                           attempts) from e
                        break  # a fallback model itself is broken (e.g. retired id) → try the next one
                    if nemo.required():
                        try:
                            redacted = redactor.redact(res.text)
                            allowed = not redacted.findings.get("SECRET") and nemo.allows(redacted.text, "output", agent)
                        except nemo.SafetyUnavailable:
                            self._record(agent, tier, provider_name, ref, attempts, external, sensitive, res.tokens_in,
                                         res.tokens_out, res.latency_ms, res.cost_usd, res.cache_hit, "error", "safety check unavailable")
                            raise
                        if not allowed:
                            self._record(agent, tier, provider_name, ref, attempts, external, sensitive, res.tokens_in,
                                         res.tokens_out, res.latency_ms, res.cost_usd, res.cache_hit, "blocked", "NeMo blocked output")
                            raise ContentBlocked("NeMo Guardrails withheld this response. Review the task before retrying.")
                    res.attempts = attempts + [{"model": ref, "ok": True}]
                    res.fallback_used = idx > 0
                    reason = "; ".join(a.get("error") or a.get("skipped", "") for a in attempts)
                    self._record(agent, tier, provider_name, ref, res.attempts, external, sensitive, res.tokens_in,
                                 res.tokens_out, res.latency_ms, res.cost_usd, res.cache_hit, "ok", "",
                                 fallback_used=res.fallback_used, fallback_reason=reason)
                    sp.update(provider=provider_name, model=model, fallback=res.fallback_used,
                              tokens_in=res.tokens_in, tokens_out=res.tokens_out, cost_usd=res.cost_usd, cache_hit=res.cache_hit)
                    if ctx:
                        ctx.tokens_used += res.tokens_in + res.tokens_out
                    return res
            sp["attempts"] = attempts
            self._record(agent, tier, "-", "-", attempts, False, sensitive, 0, 0, 0, 0.0, False, "error",
                         "all providers failed")
            why = " | ".join(f"{a['model']}: {a.get('error') or a.get('skipped', '')}"[:160] for a in attempts)
            raise LLMError(f"All models failed for tier '{tier}'. {why}", attempts)

    def _call(self, ref: str, provider_name: str, model: str, caps: dict, messages: list[dict],
              schema: Optional[Type[BaseModel]], temperature: Optional[float], max_tokens: int,
              agent: str, inputs: Optional[dict]) -> LLMResult:
        t0 = time.perf_counter()
        key = _cache_key(ref, messages, schema, temperature)
        if settings.llm_cache_enabled:
            cached = self._cache_get(key)
            if cached:
                text, tin, tout = cached
                data = validate_schema(text, schema) if schema else None
                return LLMResult(text, data, provider_name, model, 0, 0, int((time.perf_counter() - t0) * 1000),
                                 0.0, cache_hit=True)

        def raw_call(msgs: list[dict]) -> tuple[str, int, int]:
            p = get_provider(provider_name)
            r = p.chat(model, msgs, json_mode=bool(schema) and caps["json_mode"],
                       temperature=temperature if caps["temperature"] else None,
                       max_tokens=max_tokens, reasoning_style=not caps["temperature"],
                       meta={"agent": agent, "schema": schema, "inputs": inputs})
            return r.text, r.tokens_in or _est_tokens(msgs), r.tokens_out or _est_tokens(r.text)

        text, tin, tout = raw_call(messages)
        data = None
        if schema is not None:
            try:
                data = validate_schema(text, schema)
            except SchemaError as e:
                # one repair retry on the same model
                guardrail_event("output", "schema_repair", "repaired", {"model": ref})
                repair = messages + [{"role": "assistant", "content": text[:6000]},
                                     {"role": "user", "content": f"Your previous reply was not valid JSON for the schema: {e}. "
                                                                 "Reply again with ONLY the corrected JSON object."}]
                text, tin2, tout2 = raw_call(repair)
                tin, tout = tin + tin2, tout + tout2
                data = validate_schema(text, schema)  # raises SchemaError → caller moves to next fallback
        latency = int((time.perf_counter() - t0) * 1000)
        cost = pricing.cost_of(ref, tin, tout)
        if settings.llm_cache_enabled:
            self._cache_put(key, ref, text, tin, tout)
        return LLMResult(text, data, provider_name, model, tin, tout, latency, cost)

    # --------------------------------------------------------------------- embeddings
    def embed(self, texts: list[str]) -> tuple[np.ndarray, str]:
        """Embeddings never fall back to another provider (vectors from different models can't be mixed)."""
        cfg = load_config()["embeddings"]
        ref = cfg["primary"]
        provider_name, model = split_ref(ref)
        p = get_provider(provider_name)
        if not p.configured:
            raise EmbeddingUnavailable("GenAI Lab is not configured (GENAILAB_BASE_URL / GENAILAB_API_KEY)")
        safe = [redactor.redact(t).text[:24000] for t in texts]
        vectors: list[list[float]] = []
        t0 = time.perf_counter()
        with span("embed", "llm", model=ref, n=len(texts)):
            try:
                for i in range(0, len(safe), 64):
                    v, _ = p.embed(model, safe[i:i + 64])
                    vectors.extend(v)
            except Exception as e:  # noqa: BLE001
                raise EmbeddingUnavailable(f"{ref}: {type(e).__name__}: {e}") from e
        arr = np.asarray(vectors, dtype=np.float32)
        tokens = sum(len(t) for t in safe) // 4            # estimated: about four characters per token
        self._record("", "embedding", provider_name, model, [], is_external(provider_name), False, tokens, 0,
                     int((time.perf_counter() - t0) * 1000), pricing.cost_of(ref, tokens, 0), False, "ok", "")
        return arr, ref

    def transcribe(self, filename: str, data: bytes) -> str:
        if nemo.required():
            raise nemo.SafetyUnavailable("Use a typed report. Voice input cannot be redacted before transcription in managed safety mode.")
        ref = load_config()["speech_to_text"]["primary"]
        provider_name, model = split_ref(ref)
        if is_external(provider_name) and (_keep_internal() or not settings.allow_external_fallback):
            raise ValueError("Speech to text would send audio to an external provider, which this workspace does not allow.")
        t0 = time.perf_counter()
        with span("transcribe", "llm", model=model):
            text = get_provider(provider_name).transcribe(model, filename, data)
        self._record("", "speech_to_text", provider_name, model, [], is_external(provider_name), False, 0, 0,
                     int((time.perf_counter() - t0) * 1000), pricing.cost_of(ref, 0, 0), False, "ok", "")
        return text

    # -------------------------------------------------------------------- persistence
    def _record(self, agent, tier, provider, model, attempts, external, sensitive, tin, tout, latency, cost,
                cache_hit, status, error, fallback_used=False, fallback_reason="") -> None:
        from app.core.observability import current_run_id
        from app.db.models import LLMCall
        from app.db.session import session_scope
        try:
            with session_scope() as s:
                s.add(LLMCall(run_id=current_run_id(), agent=agent, tier=tier, provider=provider, model=model,
                              fallback_used=fallback_used, fallback_reason=fallback_reason[:1000], attempts=attempts,
                              external=external, sensitive=sensitive, tokens_in=tin, tokens_out=tout,
                              latency_ms=latency, cost_usd=cost, cache_hit=cache_hit, status=status, error=error))
        except Exception as e:  # pragma: no cover
            log.debug("llm call record failed: %s", e)

    def _cache_get(self, key: str):
        from app.db.models import LLMCacheEntry
        from app.db.session import session_scope
        with session_scope() as s:
            e = s.get(LLMCacheEntry, key)
            return (e.response, e.tokens_in, e.tokens_out) if e else None

    def _cache_put(self, key: str, ref: str, text: str, tin: int, tout: int) -> None:
        from app.db.models import LLMCacheEntry
        from app.db.session import session_scope
        try:
            with session_scope() as s:
                s.merge(LLMCacheEntry(key=key, model=ref, response=text, tokens_in=tin, tokens_out=tout))
        except Exception:  # pragma: no cover
            pass


gateway = LLMGateway()
