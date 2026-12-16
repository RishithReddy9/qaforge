"""`python scripts/dev.py models` — smoke-test every configured model before building on it.

For each model in models.yaml: one tiny chat call, a JSON-output check and (for tier models) a tool-calling
check; one embedding call; then list each provider's live model ids and flag configured ids that are missing."""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

if os.name == "nt":
    os.system("")  # enable ANSI colours in Windows terminals

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.core.config import settings  # noqa: E402
from app.llm.gateway import load_config, model_caps, split_ref, tier_chain  # noqa: E402
from app.llm.providers import get_provider  # noqa: E402

GREEN, RED, YELLOW, END = "\033[32m", "\033[31m", "\033[33m", "\033[0m"


def ok(b: bool | None) -> str:
    return f"{GREEN}PASS{END}" if b else (f"{YELLOW}SKIP{END}" if b is None else f"{RED}FAIL{END}")


def main() -> int:
    cfg = load_config()
    print(f"GenAI Lab base URL: {settings.genailab_base_url or '(not set)'}")
    print(f"Azure Foundry endpoint: {settings.azure_endpoint or '(not set)'}  internal: {settings.azure_internal}")
    print(f"GenAI Lab CA bundle: {settings.genailab_ca_bundle or '-'}  "
          f"external fallback allowed: {settings.allow_external_fallback}\n")
    refs: list[tuple[str, str]] = []
    for tier in cfg["tiers"]:
        for r in tier_chain(tier):          # ${VAR} refs expanded; Azure entries appear only when configured
            if (r, "chat") not in [(x, y) for x, y in refs]:
                refs.append((r, "chat"))
    # Embeddings moved from models.yaml to Azure AI Search's embedding deployment (AZURE_SEARCH_EMBEDDING_DEPLOYMENT).
    # Older configs still list them in models.yaml; check whichever is configured.
    if cfg.get("embeddings", {}).get("primary"):
        refs.append((cfg["embeddings"]["primary"], "embed"))
    elif os.getenv("AZURE_SEARCH_EMBEDDING_DEPLOYMENT", "").strip():
        refs.append((f"azure/{os.environ['AZURE_SEARCH_EMBEDDING_DEPLOYMENT'].strip()}", "embed"))
    else:
        print(f"{YELLOW}No embedding model configured: set AZURE_SEARCH_EMBEDDING_DEPLOYMENT.{END}\n")

    live: dict[str, list[str] | str] = {}
    for prov in ("genailab", "azure", "groq", "gemini"):
        p = get_provider(prov)
        if not p.configured:
            live[prov] = "not configured"
            continue
        try:
            live[prov] = [m.removeprefix("models/") for m in p.list_models()]  # Gemini lists ids as models/<id>
        except Exception as e:  # noqa: BLE001
            live[prov] = f"list failed: {type(e).__name__}: {str(e)[:120]}"

    print(f"{'model':62} {'chat':6} {'json':6} {'tools':6} {'ms':>6}  note")
    print("-" * 110)
    failures = 0
    for ref, kind in refs:
        prov, model = split_ref(ref)
        p = get_provider(prov)
        note = ""
        lm = live.get(prov)
        if isinstance(lm, list) and lm and model not in lm:
            note = f"{YELLOW}not in provider's model list{END} "
        if not p.configured:
            print(f"{ref:62} {ok(None):15} {ok(None):15} {ok(None):15} {'':>6}  {prov} not configured")
            continue
        t0 = time.perf_counter()
        if kind == "embed":
            try:
                v, _ = p.embed(model, ["hello"])
                print(f"{ref:62} {ok(True):15} {'':6} {'':6} {int((time.perf_counter()-t0)*1000):>6}  {note}dim={len(v[0])}")
            except Exception as e:  # noqa: BLE001
                failures += prov in ("genailab", "azure")
                print(f"{ref:62} {ok(False):15} {'':6} {'':6} {'':>6}  {note}{type(e).__name__}: {str(e)[:110]}")
            continue
        caps = model_caps(ref)
        chat = js = tools = None
        try:
            r = p.chat(model, [{"role": "user", "content": "Reply with exactly: pong"}], json_mode=False,
                       temperature=0 if caps["temperature"] else None, max_tokens=200, reasoning_style=not caps["temperature"])
            chat = "pong" in r.text.lower()
            r = p.chat(model, [{"role": "system", "content": "Respond with a JSON object only."},
                               {"role": "user", "content": 'Return {"ok": true}'}], json_mode=caps["json_mode"],
                       temperature=0 if caps["temperature"] else None, max_tokens=200, reasoning_style=not caps["temperature"])
            js = json.loads(r.text[r.text.find("{"): r.text.rfind("}") + 1]).get("ok") is True
            resp = p.client.chat.completions.create(model=model, messages=[{"role": "user", "content": "What is 2+3? Use the add tool."}],
                                                    tools=[{"type": "function", "function": {"name": "add", "description": "add two ints",
                                                            "parameters": {"type": "object", "properties": {"a": {"type": "integer"}, "b": {"type": "integer"}},
                                                                           "required": ["a", "b"]}}}])
            tools = bool(resp.choices[0].message.tool_calls)
        except Exception as e:  # noqa: BLE001
            note += f"{type(e).__name__}: {str(e)[:110]}"
            chat = bool(chat)          # the call itself failed (auth, network, unknown model): FAIL, not SKIP
        if prov in ("genailab", "azure") and not chat:
            failures += 1
        print(f"{ref:62} {ok(chat):15} {ok(js):15} {ok(tools):15} {int((time.perf_counter()-t0)*1000):>6}  {note}")

    print("\nLive model lists:")
    for prov, lm in live.items():
        if isinstance(lm, list):
            print(f"  {prov}: {len(lm)} models: {', '.join(lm)}")
        else:
            print(f"  {prov}: {lm}")
    print("\nTips: if GenAI Lab fails with SSL errors set GENAILAB_CA_BUNDLE; if a codex model fails chat, switch the "
          "code tier primary to genailab/genailab-maas-sonnet-4.6 in backend/app/llm/models.yaml; replace any Groq/Gemini "
          "id that is not in the live list.")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
