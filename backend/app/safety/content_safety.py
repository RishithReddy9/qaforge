"""Optional Azure AI Content Safety check for user-facing text (Hate, SelfHarm, Sexual, Violence).

Off unless CONTENT_SAFETY_ENDPOINT and CONTENT_SAFETY_KEY are set. If the service is unreachable the text is allowed
and a guardrail event 'content_safety_unavailable' is recorded, unless CONTENT_SAFETY_FAIL_CLOSED=true (then it is blocked)."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

import httpx

from app.core.config import settings
from app.core.observability import guardrail_event
from app.llm.providers import _tls_for

API_VERSION = "2024-09-01"


@dataclass
class SafetyResult:
    blocked: bool
    categories: dict[str, int] = field(default_factory=dict)
    unavailable: bool = False


def configured() -> bool:
    return bool(settings.content_safety_endpoint and settings.content_safety_key)


def _post(url: str, headers: dict, payload: dict) -> dict:
    with httpx.Client(verify=_tls_for(settings.azure_ca_bundle), timeout=10) as c:
        r = c.post(url, headers=headers, json=payload)
        r.raise_for_status()
        return r.json()


def check(text: str) -> Optional[SafetyResult]:
    if not configured() or not (text or "").strip():
        return None
    url = f"{settings.content_safety_endpoint.rstrip('/')}/contentsafety/text:analyze?api-version={API_VERSION}"
    try:
        data = _post(url, {"Ocp-Apim-Subscription-Key": settings.content_safety_key},
                     {"text": text[:10000], "categories": ["Hate", "SelfHarm", "Sexual", "Violence"],
                      "outputType": "FourSeverityLevels"})
    except Exception as e:  # noqa: BLE001
        guardrail_event("output", "content_safety_unavailable", "flagged", {"error": f"{type(e).__name__}: {str(e)[:200]}"})
        return SafetyResult(settings.content_safety_fail_closed, unavailable=True)
    cats = {c["category"]: int(c.get("severity", 0)) for c in data.get("categoriesAnalysis", [])}
    return SafetyResult(any(v >= settings.content_safety_threshold for v in cats.values()), cats)
