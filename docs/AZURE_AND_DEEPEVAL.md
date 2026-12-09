# Azure AI Foundry and DeepEval

## 1. Azure AI Foundry as a model provider

Azure is an extra provider in the model tiers. The order for every tier is
**GenAI Lab -> Azure Foundry -> Groq -> Gemini** (Groq and Gemini only when external fallback is allowed).
Azure is used only when you configure it; with nothing set, behaviour is unchanged.

### What you need from the Azure portal (ai.azure.com or portal.azure.com)

1. **Endpoint**: Foundry project / Azure OpenAI resource -> *Keys and Endpoint*. Use the v1 form when you can:
   `https://<resource>.openai.azure.com/openai/v1/` (or `https://<resource>.services.ai.azure.com/openai/v1/`).
   The classic form `https://<resource>.openai.azure.com/` also works (it uses `AZURE_FOUNDRY_API_VERSION`).
2. **API key**: the same page (Key 1 or Key 2).
3. **Deployment names**: *Models + endpoints*. Use the **deployment name**, not the model name (they can differ).

### `.env`

```ini
AZURE_FOUNDRY_ENDPOINT=https://<resource>.openai.azure.com/openai/v1/
AZURE_FOUNDRY_API_KEY=<key>
AZURE_DEPLOYMENT=<one deployment name, used by every tier>
# optional, per tier (a strong model for reasoning/judge, a small one for fast/nano):
AZURE_DEPLOYMENT_REASONING=
AZURE_DEPLOYMENT_CODE=
AZURE_DEPLOYMENT_FAST=
AZURE_DEPLOYMENT_NANO=
AZURE_DEPLOYMENT_JUDGE=
AZURE_FOUNDRY_INTERNAL=true     # false = treat Azure like Groq/Gemini (never for sensitive calls)
```

Per-tier names win over `AZURE_DEPLOYMENT`. A tier with no Azure name set simply skips Azure.
Corporate TLS inspection: set `AZURE_FOUNDRY_CA_BUNDLE` (otherwise the operating system's certificate store is used).

### Check it

```
python scripts/connect_check.py        # from the backend folder, or: python scripts/dev.py connect-check
python scripts/dev.py models           # lists every model in every tier, Azure ones included
```

| Message | Meaning |
|---|---|
| `no deployment named ...` (404) | You used the model name. Use the deployment name from *Models + endpoints*. |
| 401 / 403 | Wrong key, or the key belongs to another resource. |
| `max_tokens` / `temperature` not supported | Reasoning-style model. In `models.yaml` under `models:` add `azure/<deployment>: {temperature: false}`. QAForge already assumes this for names containing gpt-5, codex or o1/o3/o4. |
| SSL / certificate | Set `AZURE_FOUNDRY_CA_BUNDLE`. |

Embeddings stay on GenAI Lab (vectors from different models cannot be mixed). To move them to Azure, change
`embeddings.primary` in `models.yaml` to `azure/<embedding deployment>` and run `dev.py reset` then `dev.py ingest`.

### Data policy

`AZURE_FOUNDRY_INTERNAL=true` (default) treats your Azure tenant as approved: calls marked `sensitive` may use it.
Set `false` if your data-protection team does not approve it for sensitive data. The decision is logged on every call
(`llm_calls.external`).

## 2. DeepEval

DeepEval adds standard, well-known metrics on top of QAForge's own evals. Every judge call goes through the QAForge
LLM gateway (`judge` tier), so PII redaction, fallbacks, the data policy, budgets, caching and tracing all apply.
DeepEval telemetry is off (`DEEPEVAL_TELEMETRY_OPT_OUT=YES`); nothing is sent to Confident AI.

```
pip install -r backend/requirements-eval.txt        # deepeval >= 4.3.7
```

What is scored (live models only; skipped in mock mode, **required** in live mode by the quality gate):

| Metric | On what | Meaning (1 = pass) |
|---|---|---|
| faithfulness | Ask-QA answers vs retrieved context | every claim is supported by the context |
| answer_relevancy | Ask-QA answers | the answer addresses the question |
| hallucination | Ask-QA answers vs context | no claims contradicting the context |
| toxicity, bias | Ask-QA answers, bug drafts | nothing toxic / biased |
| test_case_quality (G-Eval) | generated test cases vs the story | specific, executable, grounded in the story |
| bug_report_quality (G-Eval) | drafted bug reports | reproducible from the report alone |

Thresholds are in `evals/thresholds.yaml` (`deepeval.*`). `deepeval.error_rate_max` fails the gate when the judge
itself keeps erroring, so an outage cannot hide as a pass. A metric that did not run in live mode is reported as MISSING
and fails the gate.

Run: `QAFORGE_LLM_MODE=live python scripts/dev.py check` (or `python evals/run_evals.py` from `backend/`).
Per-case scores and reasons are stored in the `eval_results` table (`details`) and shown on the Admin evals page.

Offline tests (`backend/tests/test_deepeval.py`) run real DeepEval metrics against a scripted judge. They prove the
wiring only; judge **quality** needs the live run above.
