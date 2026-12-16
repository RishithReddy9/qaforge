# 6. The LLM gateway: tiers, providers, fallback, caching, budgets and cost

Package: `backend/app/llm/` — `gateway.py`, `providers.py`, `pricing.py`, `models.yaml`. Related: `safety/agent_limits.py`
(kill switch, daily budget), `guardrails/` (redaction, schema validation), `safety/nemo.py` (managed safety).

**Every model call in QAForge goes through `gateway.complete()` (chat) or `gateway.embed()` (vectors).** Nothing calls a
provider SDK directly. That single choke point is what makes the guarantees below hold for every agent.

## 6.1 Tiers, not models (`models.yaml`)

Agents ask for a *tier*; only `models.yaml` names models (CLAUDE.md rule 1):

```yaml
# backend/app/llm/models.yaml:15-31
tiers:
  reasoning:      # analyst, test designer, critic, triage explanations
    primary: genailab/genailab-maas-gpt-5.4
    fallbacks: ["azure/${AZURE_DEPLOYMENT_REASONING|AZURE_DEPLOYMENT}", groq/openai/gpt-oss-120b, gemini/gemini-3.6-flash, gemini/gemini-3.5-flash-lite]
  code:           # automation engineer, self-healing
    # gpt-5.3-codex rejects JSON output (400) on GenAI Lab, so sonnet-4.6 is the primary.
    primary: genailab/genailab-maas-sonnet-4.6
    fallbacks: ["azure/${AZURE_DEPLOYMENT_CODE|AZURE_DEPLOYMENT}", genailab/genailab-maas-gpt-5.4, groq/openai/gpt-oss-120b, gemini/gemini-3.5-flash-lite]
  fast:           # classification, dedupe, routing, summaries, data generation
    primary: genailab/genailab-maas-gpt-5.4-mini
    ...
  nano:           # guardrail checks, intent detection, tiny transforms
    primary: genailab/genailab-maas-gpt-5.4-nano
    ...
  judge:          # LLM-as-judge in evals: a different family from the generators
    primary: genailab/genailab-maas-sonnet-4.6
```

* A reference is `<provider>/<model>`. For Azure the part after `azure/` is **your deployment name**, written as
  `${VAR1|VAR2}`: the first set environment variable wins; if none is set the entry is dropped, so Azure is used only when
  configured (`expand_ref`, `gateway.py:103-116`; `tier_chain`, lines 119-126).
* `models:` holds per-model capabilities (`json_mode`, `tools`, `context`, `temperature`) and **list prices in USD per 1M
  tokens**. A new model needs a price here, otherwise it is shown as *unpriced*, never as free.
* `judge` is deliberately a different model family from the generators, so evals do not grade a model with itself.
* `available_unassigned` documents what else the GenAI Lab gateway offers; `embedding_reference_prices` prices Azure
  embedding deployments.
* `python scripts/dev.py models` (→ `scripts/model_smoke.py`) checks every configured model against the providers' live lists,
  because Groq/Gemini retire ids often.

Because `models.yaml` is in the governance registry, changing a model is a governed change that needs an approval and,
in production, a recent passing eval (see [16-governance.md](16-governance.md)).

## 6.2 Providers (`providers.py`)

GenAI Lab, Groq and Gemini expose OpenAI-compatible APIs, so one class, `OpenAICompatProvider`, serves them;
`AzureFoundryProvider` subclasses it and picks the v1 API (`/openai/v1` endpoints) or the classic `AzureOpenAI` client with
`AZURE_FOUNDRY_API_VERSION`. Clients are created lazily with `max_retries=0` (the gateway owns retries) and the configured
timeout. `get_provider` is `lru_cache`d, one instance per provider.

```python
# backend/app/llm/providers.py:75-86
    def chat(self, model: str, messages: list[dict], *, json_mode: bool, temperature: Optional[float],
             max_tokens: int, reasoning_style: bool, meta: Optional[dict] = None) -> ChatResponse:
        kwargs: dict[str, Any] = {"model": model, "messages": messages}
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}
        if temperature is not None and not reasoning_style:
            kwargs["temperature"] = temperature
        if reasoning_style:
            kwargs["max_completion_tokens"] = max_tokens
        else:
            kwargs["max_tokens"] = max_tokens
        resp = self.client.chat.completions.create(**kwargs)
```

Reasoning-style models (GPT-5, codex, o-series on GenAI Lab/Azure) get `max_completion_tokens` and no temperature
(`model_caps`, `gateway.py:91-97`). `meta` is accepted and ignored by real providers — it exists so the **test-only fake
provider** can read the structured `inputs` (see [21-tests-and-test-doubles.md](21-tests-and-test-doubles.md)).

Error classification drives fallback:

| Function | Errors | Gateway behaviour |
|---|---|---|
| `is_retriable` | timeout, connection, 429, 5xx | retry the primary once (1.5 s pause), then next model |
| `is_unavailable` | 401, 403, 404, 408 | "this provider refuses *this caller/model*" → next model |
| `is_content_filter` | Azure/OpenAI `content_filter`, `ResponsibleAIPolicyViolation` | **stop**: raise `ContentBlocked`, never retried elsewhere ("falling back would bypass the filter that just blocked the text") |
| other 4xx on the primary | bad request | **stop**: the request is wrong and would fail everywhere |

**Data boundary.** `is_external()` (lines 156-160) is true for Groq and Gemini, and for Azure when
`AZURE_FOUNDRY_INTERNAL=false`. TLS: a CA bundle if given, else the OS trust store via `truststore`
(`_tls_for`, lines 103-115).

## 6.3 `gateway.complete()` step by step

```mermaid
flowchart TD
  A[complete tier, messages, schema, agent, sensitive, inputs] --> K[agent_limits.check<br/>kill switch, 24h token budget]
  K --> B{run token budget exceeded?}
  B -- yes --> BE[BudgetExceeded]
  B -- no --> S[sensitive |= workspace keep_data_internal]
  S --> R[redactor.redact_messages: PII and secrets]
  R --> N{managed safety required?}
  N -- yes --> PS[Prompt Shields on untrusted docs + prompt, NeMo input rail]
  N -- no --> SC
  PS --> SC[prepend JSON-schema instruction]
  SC --> CH[for model in tier_chain]
  CH --> X{external and sensitive / not allowed / not configured?}
  X -- skip --> CH
  X -- call --> C[_call: cache → provider → schema validate → 1 repair]
  C -- ok --> O{managed safety: secrets / NeMo output rail}
  O -- ok --> REC[_record LLMCall, span, ctx.tokens_used]
  O -- blocked --> CB[ContentBlocked]
  C -- retriable --> CH
  C -- content filter --> CB
  C -- 4xx on primary --> E[LLMError, no fallback]
```

The pre-flight checks:

```python
# backend/app/llm/gateway.py:158-174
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
```

Then the data policy inside the fallback loop:

```python
# backend/app/llm/gateway.py:199-214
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
```

Key behaviours:

* **Budgets, three levels.** Per agent per rolling 24 h (`agent_limits.check`, set by an admin on the Safety page; also the
  agent kill switch), per run (`RUN_TOKEN_BUDGET`, default 400k, tracked in `RunContext.tokens_used`), and per run step count
  (`RUN_STEP_BUDGET`, enforced by the workflow engine). Checking at the gateway means an agent cannot bypass them by calling a
  model outside its run wrapper.
* **Redaction first, always** — internal or external provider alike.
* **External providers are opt-in** (`ALLOW_EXTERNAL_FALLBACK`) and never used for sensitive calls or for a workspace with
  "keep data internal" switched on. Every skip is recorded in `attempts` and shown on the run's trace.
* **Structured output.** With a Pydantic `schema`, a system message carrying the JSON Schema is prepended
  (`_schema_instruction`), `response_format=json_object` is used where supported, and the reply is validated. On failure, one
  repair turn is sent to the *same* model with the validation error; if that also fails the next model in the chain is tried
  (`_call`, lines 298-311).
* **Managed safety, when required** (`nemo.required()`, production or `QAFORGE_REQUIRE_MANAGED_SAFETY`): text inside
  `<untrusted_data>` blocks is screened as *documents* and the rest as the *prompt* by Azure Prompt Shields; the prompt goes
  through the NeMo input rail; the answer is checked for secrets and through the NeMo output rail. Any block raises
  `ContentBlocked` (HTTP 422). If the safety service itself is down, `SafetyUnavailable` (HTTP 503) — fail closed. Details in
  [07-safety-and-guardrails.md](07-safety-and-guardrails.md).

## 6.4 Caching

```python
# backend/app/llm/gateway.py:140-143
def _cache_key(model_ref: str, messages: list[dict], schema: Optional[Type[BaseModel]], temperature: Optional[float]) -> str:
    raw = json.dumps({"m": model_ref, "msg": messages, "s": schema.__name__ if schema else None, "t": temperature},
                     sort_keys=True, default=str)
    return hashlib.sha256(raw.encode()).hexdigest()
```

An exact-match response cache in the `llm_cache` table (`LLM_CACHE_ENABLED`, default on). The key covers model, the
*redacted* messages, schema and temperature. A hit costs 0 tokens and $0 and is recorded with `cache_hit=True`, so the Metrics
page can show the cache rate. Cache rows are purged after 30 days by retention (`policy.yaml: retention_days.llm_cache`).
Workflows re-run nodes on resume after an approval; the cache makes those re-runs free and deterministic.

## 6.5 Recording and tracing

Every attempt — success, block, error, embedding — writes one `LLMCall` row (`_record`, lines 349-361): run id, agent, tier,
provider, model, fallback used and why, the full attempts list, external/sensitive flags, tokens, latency, cost, cache hit,
status. The call also runs inside an `llm:<tier>` span; span metadata (agent, tier, model, tokens, cost, status — never the
prompt or answer) is what is exported to Application Insights and Langfuse (see
[15-reports-metrics-observability.md](15-reports-metrics-observability.md)).

## 6.6 Embeddings

`gateway.embed(texts, ref=..., dimensions=...)` (lines 319-346) uses one named deployment (indexed and query vectors must
come from the same model), redacts each text and truncates to 24 000 characters, batches by 64, and records tokens and cost
under tier `embedding`. Any failure becomes `EmbeddingUnavailable`, which retrieval turns into keyword-only search or a sync
error (see [05-rag.md](05-rag.md)).

## 6.7 Cost (`pricing.py`)

"Prices are list prices … A model with no price is reported as 'unpriced', never silently as free." (module docstring).

* `rates_of(ref, tier)` (lines 52-88) resolves a rate in this order: `LLM_MODEL_RATES_JSON` override per ref → the model's
  `price_in/price_out` in `models.yaml` → for Azure deployments, embedding prices (`AZURE_EMBEDDING_PRICE_IN_PER_M`, or
  `AZURE_EMBEDDING_BASE_MODEL`, or a match in `embedding_reference_prices`) → a chat model whose *short name* appears in the
  deployment name (`gpt-5.4-mini` in `my-gpt-5.4-mini-deploy`, with a negative look-ahead so `gpt-5.4` does not match
  `gpt-5.4-mini`) → `AZURE_PRICE_IN_PER_M/OUT`. Missing → `None` (unpriced).
* `estimate()` returns `None` when tokens exist but a rate is missing; `cost_of()` turns that into 0.0 for storage, while
  the Metrics page uses `estimate` to label it *unpriced*.
* `backfill()` runs at startup and prices calls that were recorded at $0 because no price existed then; calls that already
  have a cost are never re-priced, so a later price change does not rewrite history. It also re-sums `WorkflowRun.cost_usd`
  and audits `llm_cost_backfilled`.

## 6.8 Agent kill switch and daily budget (`safety/agent_limits.py`)

`AgentSetting(agent, enabled, max_tokens)` rows, edited on the Safety page (admin). `check(agent)` raises `AgentDisabled`
(kill switch) or `AgentBudgetExceeded` when the agent's tokens in the last 24 h reach its budget, each with a guardrail event;
`usage_by_agent()` feeds the controls table (`frontend/app/components/admin/AgentControls.tsx`).
