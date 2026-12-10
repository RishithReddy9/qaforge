# Azure guardrails (second layer)

`GUARDRAIL_PROVIDER` chooses who checks text. The local regex guards stay in place as the baseline and as the fallback.

| Value | Meaning |
|---|---|
| `local` (default) | Regex guards only. Azure is never called. The older `CONTENT_SAFETY_*` output check keeps working as before. |
| `azure` | Azure answers where it covers the same ground: **Prompt Shields replaces the regex injection check** when it responds. Everything else Azure does is added on top. |
| `both` | Local **and** Azure; the text is treated as unsafe if either one objects. Recommended when you turn this on. |

The regex PII redaction (emails, phones, cards, Aadhaar, PAN, IFSC, secrets) **always runs first**, in every mode. Azure AI Language PII then adds names, addresses and similar. Secrets never go to Azure.

## What is checked
| Where | Azure service | If it says unsafe |
|---|---|---|
| Ticket / doc / code / log text before a model sees it (`wrap_untrusted`) | Content Safety · Prompt Shields (document attack) | text is **withheld** and replaced by a notice; a person must review the source |
| Ask-QA question | Prompt Shields (user prompt attack) | question **blocked** (same refusal as the regex check) |
| Model output (Ask-QA answers, bug drafts) | Content Safety · text moderation | output **blocked** at severity ≥ `CONTENT_SAFETY_THRESHOLD` |
| Generated test cases (critic's deterministic checks) | Content Safety · groundedness detection | cases listed as **ungrounded** for the critic and the reviewer |
| Generated automation code | Content Safety · protected material (code) | code check **fails** (`ok: false`), so it is not offered |
| Every model prompt | Language · PII detection | entities replaced by `<PERSON>`, `<ADDRESS>` … |

## Fall back and logging
- Azure unreachable, bad key, quota, any error: the **local guards decide** and a `fallback` decision is logged. Moderation has no local equivalent, so it simply does not run unless `CONTENT_SAFETY_FAIL_CLOSED=true`, which then blocks.
- Selected but not configured: local guards are used, one warning in the log, and the Governance readiness check "Azure guardrails, when enabled, are fully configured" fails.
- Every decision is written to **`guardrail_events`** (rules `prompt_shields`, `text_moderation`, `groundedness`, `protected_material`, `pii_detection`) and to the **audit log** (actor `guardrails`, action `azure.<rule>`). They hold counts, categories, the source name and a short hash, never the text. Repeated identical text is cached and not re-logged when it passed.
- No new database tables.

## .env keys
```
GUARDRAIL_PROVIDER=both
CONTENT_SAFETY_ENDPOINT=https://<your-content-safety>.cognitiveservices.azure.com
CONTENT_SAFETY_KEY=...
AZURE_LANGUAGE_ENDPOINT=https://<your-language>.cognitiveservices.azure.com
AZURE_LANGUAGE_KEY=...
```
Optional: `CONTENT_SAFETY_THRESHOLD` (0/2/4/6, default 4), `CONTENT_SAFETY_FAIL_CLOSED`, `GUARDRAIL_TIMEOUT_S` (8), `AZURE_PII_CATEGORIES`, `AZURE_PII_MIN_CONFIDENCE` (0.6), `CONTENT_SAFETY_API_VERSION`, `CONTENT_SAFETY_PREVIEW_API_VERSION`, `AZURE_LANGUAGE_API_VERSION`, and `AZURE_FOUNDRY_CA_BUNDLE` for a company CA. TLS verification is never turned off. On the server put them in `deploy/.env` and `docker compose up -d`; in the pipeline's staging/production the same file is used.

## Before you enable it
- Create **Content Safety** and **Language** resources in a region that supports Prompt Shields, groundedness and protected-material detection (not every region does). Groundedness and code protected-material use **preview** API versions; if Azure retires one, set the matching `*_API_VERSION` variable.
- Check the current **free-tier limits** and pricing. QAForge makes several calls per run (every wrapped ticket text, every model prompt, every generated case, every generated file). Identical text is cached in memory, which helps but does not remove the cost.
- Text sent to Azure is first passed through the local redactor, but it is still story and code text: use demo data and confirm your data rules allow the chosen region.
- Foundry content filters on the model deployment are separate and already treated as non-retriable by the LLM gateway.

## Tests
`backend/tests/test_azure_guardrails.py` uses a fake client (`backend/tests/support/fake_azure.py`) and an `httpx.MockTransport` for the REST shapes. No network.
