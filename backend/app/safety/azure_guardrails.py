"""Azure guardrails: a second layer behind the local regex guards (GUARDRAIL_PROVIDER=local|azure|both).

Services (all optional, all demo/redacted data only):
  Azure AI Content Safety  Prompt Shields (injection in user input and in ticket/doc text), text moderation (model output),
                           groundedness detection (test cases vs the story), protected-material detection (generated code)
  Azure AI Language        PII detection (adds to the local regex redaction; regex keeps Aadhaar, PAN, IFSC and secrets)

Rules this module keeps:
  * Block on unsafe results: a service verdict of "unsafe" is returned to the caller, which blocks or withholds.
  * Fall back to local: if Azure cannot be reached (network, 4xx/5xx, bad key, quota) the local guards decide, and the fallback is logged.
  * Every decision is written to guardrail_events AND the audit log. Logs hold counts, categories, a short hash and the source name,
    never the text itself.
  * Text is scrubbed by the local redactor before it leaves for Azure, so secrets and Indian IDs are never sent.
  * No network in tests: install a fake with set_client()."""
from __future__ import annotations

import hashlib
import logging
import re
import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any, Callable, Optional, Protocol

import httpx

from app.core.config import settings
from app.core.observability import audit, guardrail_event

log = logging.getLogger("qaforge.guardrails.azure")

MODES = ("local", "azure", "both")
SHIELD_CHUNK = 9000          # Prompt Shields accepts ~10k characters per request
SHIELD_MAX_CALLS = 3
PII_DOC_CHARS = 5000         # Language PII: 5,120 characters per document, up to 5 documents per request
PII_MAX_DOCS = 5
GROUND_TEXT_MAX = 7000       # groundedness: text 7,500 characters
GROUND_SRC_MAX = 50000
CODE_CHUNK = 1000            # protected-material-for-code accepts short snippets: check the current limits before raising
CODE_MIN = 110
CODE_MAX_CHUNKS = 5

# Azure Language flags code such as "with @pytest.mark.case" or "and @app.get" as an email address. Redacting those
# broke generated tests: the model was told to use "<EMAIL>(...)" instead of @pytest.mark.case(...). An email finding is
# kept only when it is shaped like an address (a local part directly before the @, a dotted domain after it).
_EMAIL_SHAPE = re.compile(r"[A-Za-z0-9._%+'-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")


def _plausible(category: str, text: str) -> bool:
    kind = category.lower().replace(" ", "")
    if kind == "email":
        return bool(_EMAIL_SHAPE.fullmatch(text.strip()))
    if kind == "person":
        from app.governance.policy import pii_allow_names
        return text.strip().lower() not in pii_allow_names()
    return True


_PII_LABEL = {"person": "PERSON", "phonenumber": "PHONE", "email": "EMAIL", "address": "ADDRESS", "creditcardnumber": "CARD",
              "internationalbankingaccountnumber": "IBAN", "ipaddress": "IP", "password": "SECRET"}


# ------------------------------------------------------------------------------------------- results
@dataclass
class SafetyResult:
    """Text moderation (Hate, SelfHarm, Sexual, Violence): blocked at or above CONTENT_SAFETY_THRESHOLD."""
    blocked: bool
    categories: dict[str, int] = field(default_factory=dict)
    unavailable: bool = False


@dataclass
class ShieldResult:
    prompt_attack: bool = False
    document_attacks: list[bool] = field(default_factory=list)


@dataclass
class GroundednessResult:
    ungrounded: bool = False
    percentage: float = 0.0
    details: list[str] = field(default_factory=list)


@dataclass
class ProtectedResult:
    detected: bool = False
    citations: list[str] = field(default_factory=list)


@dataclass
class PiiEntity:
    text: str
    category: str
    confidence: float = 1.0


class AzureGuardrailClient(Protocol):
    def shield(self, prompt: str, documents: list[str]) -> ShieldResult: ...
    def moderate(self, text: str) -> dict[str, int]: ...
    def groundedness(self, text: str, sources: list[str], query: Optional[str] = None) -> GroundednessResult: ...
    def protected_code(self, code: str) -> ProtectedResult: ...
    def pii(self, texts: list[str]) -> list[list[PiiEntity]]: ...


# ------------------------------------------------------------------------------------- real client
class AzureClient:
    """REST client for Content Safety and Language. Pass `transport` (httpx.MockTransport) to test without a network."""

    def __init__(self, transport: Optional[httpx.BaseTransport] = None) -> None:
        self._transport = transport

    def _post(self, base: str, key: str, path: str, version: str, payload: dict) -> dict:
        kw: dict[str, Any] = {"timeout": settings.guardrail_timeout_s}
        if self._transport is not None:
            kw["transport"] = self._transport
        else:
            from app.llm.providers import _tls_for
            kw["verify"] = _tls_for(settings.azure_ca_bundle)
        with httpx.Client(**kw) as c:
            r = c.post(f"{base.rstrip('/')}{path}", params={"api-version": version},
                       headers={"Ocp-Apim-Subscription-Key": key}, json=payload)
            r.raise_for_status()
            return r.json()

    def _cs(self, path: str, payload: dict, preview: bool = False) -> dict:
        v = settings.content_safety_preview_api_version if preview else settings.content_safety_api_version
        return self._post(settings.content_safety_endpoint, settings.content_safety_key, path, v, payload)

    def shield(self, prompt: str, documents: list[str]) -> ShieldResult:
        d = self._cs("/contentsafety/text:shieldPrompt", {"userPrompt": prompt, "documents": documents})
        prompt_attack = (d.get("userPromptAnalysis") or {}).get("attackDetected")
        document_attacks = [item.get("attackDetected") for item in d.get("documentsAnalysis") or []]
        if not isinstance(prompt_attack, bool) or len(document_attacks) != len(documents) or not all(
            isinstance(detected, bool) for detected in document_attacks
        ):
            raise ValueError("Prompt Shields returned incomplete analysis")
        return ShieldResult(prompt_attack, document_attacks)

    def moderate(self, text: str) -> dict[str, int]:
        d = self._cs("/contentsafety/text:analyze", {"text": text[:10000], "categories": ["Hate", "SelfHarm", "Sexual", "Violence"],
                                                      "outputType": "FourSeverityLevels"})
        return {c["category"]: int(c.get("severity", 0)) for c in d.get("categoriesAnalysis", [])}

    def groundedness(self, text: str, sources: list[str], query: Optional[str] = None) -> GroundednessResult:
        body: dict[str, Any] = {"domain": "Generic", "task": "QnA" if query else "Summarization", "text": text,
                                "groundingSources": sources, "reasoning": False}
        if query:
            body["qna"] = {"query": query}
        d = self._cs("/contentsafety/text:detectGroundedness", body, preview=True)
        return GroundednessResult(bool(d.get("ungroundedDetected")), float(d.get("ungroundedPercentage") or 0.0),
                                  [x.get("text", "") for x in d.get("ungroundedDetails") or []])

    def protected_code(self, code: str) -> ProtectedResult:
        d = self._cs("/contentsafety/text:detectProtectedMaterialForCode", {"code": code}, preview=True)
        a = d.get("codeAnalysis") or {}
        return ProtectedResult(bool(a.get("detected")), [str(c.get("sourceUrl") or c.get("license") or "") for c in a.get("codeCitations") or []])

    def pii(self, texts: list[str]) -> list[list[PiiEntity]]:
        cats = [c.strip() for c in settings.azure_pii_categories.split(",") if c.strip()]
        params: dict[str, Any] = {"modelVersion": "latest", "domain": "none"}
        if cats:
            params["piiCategories"] = cats
        d = self._post(settings.language_endpoint, settings.language_key, "/language/:analyze-text", settings.language_api_version, {
            "kind": "PiiEntityRecognition", "parameters": params,
            "analysisInput": {"documents": [{"id": str(i), "language": "en", "text": t} for i, t in enumerate(texts)]}})
        by_id = {str(x["id"]): x for x in (d.get("results") or {}).get("documents", [])}
        return [[PiiEntity(e["text"], e["category"], float(e.get("confidenceScore", 1.0))) for e in by_id.get(str(i), {}).get("entities", [])]
                for i in range(len(texts))]


# ------------------------------------------------------------------------------------------ state
_client: Optional[AzureGuardrailClient] = None
_default = AzureClient()
_cache: "OrderedDict[tuple, Any]" = OrderedDict()
_lock = threading.Lock()
_warned: set[str] = set()


def set_client(client: Optional[AzureGuardrailClient]) -> None:
    """Install a fake (tests) or clear it. An installed client counts as 'configured' for every service."""
    global _client
    _client = client
    with _lock:
        _cache.clear()


def provider() -> str:
    p = (settings.guardrail_provider or "local").strip().lower()
    if p not in MODES:
        _warn_once("bad_provider", f"GUARDRAIL_PROVIDER={p!r} is not local|azure|both: using local")
        return "local"
    return p


def _warn_once(key: str, msg: str) -> None:
    if key not in _warned:
        _warned.add(key)
        log.warning(msg)


def content_safety_ready() -> bool:
    return _client is not None or bool(settings.content_safety_endpoint and settings.content_safety_key)


def language_ready() -> bool:
    return _client is not None or bool(settings.language_endpoint and settings.language_key)


def uses_azure() -> bool:
    from app.safety.nemo import required

    return required() or provider() != "local"


def _c() -> AzureGuardrailClient:
    return _client or _default


def status() -> dict:
    return {"provider": provider(), "content_safety_configured": content_safety_ready(), "language_configured": language_ready()}


def _enabled(service: str) -> bool:
    from app.safety.nemo import required

    if not uses_azure():
        return False
    ok = content_safety_ready() if service == "content_safety" else language_ready()
    if not ok:
        _warn_once(service, f"Azure {service} is not configured" if required() else
                   f"GUARDRAIL_PROVIDER={provider()} but Azure {service} is not configured: using local guards for it")
    return ok


# ------------------------------------------------------------------------------------- helpers
def _h(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8", "replace")).hexdigest()[:12]


def _scrub(text: str) -> str:
    """The local regex redactor runs before anything is sent to Azure (secrets, Aadhaar, PAN, IFSC, cards, emails, phones)."""
    from app.guardrails.input_guards import redactor
    return redactor.redact(text or "", azure=False).text


def decision(layer: str, rule: str, outcome: str, target: str, **details: Any) -> None:
    """One decision, written to guardrail_events and to the audit log. Never pass raw text in details."""
    guardrail_event(layer, rule, outcome, {"target": target, **details})
    audit("guardrails", f"azure.{rule}", target, {"outcome": outcome, "layer": layer, **details})


def _unavailable(layer: str, rule: str, target: str, e: Exception) -> None:
    from app.safety.nemo import required

    decision(layer, rule, "unavailable" if required() else "fallback", target, error_type=type(e).__name__)


def _cached(key: tuple, fn: Callable[[], Any]) -> tuple[Any, bool]:
    with _lock:
        if key in _cache:
            _cache.move_to_end(key)
            return _cache[key], True
    val = fn()
    with _lock:
        _cache[key] = val
        while len(_cache) > 512:
            _cache.popitem(last=False)
    return val, False


def _chunks(text: str, size: int) -> list[str]:
    return [text[i:i + size] for i in range(0, len(text), size)]


# ------------------------------------------------------------------------------- Prompt Shields
def shield(text: str, kind: str, source: str) -> Optional[bool]:
    """True = attack detected (caller blocks / withholds), False = clean, None = Azure not used or unreachable (use local)."""
    if not (text or "").strip() or not _enabled("content_safety"):
        return None
    layer = "input" if kind == "prompt" else "retrieval"
    safe = _scrub(text)
    parts = _chunks(safe, SHIELD_CHUNK)
    truncated = len(parts) > SHIELD_MAX_CALLS
    if truncated:
        from app.safety.nemo import required

        if required():
            decision(layer, "prompt_shields", "unavailable", source, reason="content_exceeds_scan_limit")
            return None
    try:
        attack = False
        hit_cache = True
        for part in parts[:SHIELD_MAX_CALLS]:
            def call(p=part):
                if kind == "prompt":
                    return _c().shield(p, [])
                return _c().shield("Analyse the following documents.", [p])
            res, was_cached = _cached(("shield", kind, _h(part)), call)
            hit_cache &= was_cached
            attack |= res.prompt_attack or any(res.document_attacks)
    except Exception as e:  # noqa: BLE001
        _unavailable(layer, "prompt_shields", source, e)
        return None
    if attack:
        decision(layer, "prompt_shields", "blocked", source, kind=kind, chars=len(text), digest=_h(safe))
    elif not hit_cache:
        decision(layer, "prompt_shields", "passed", source, kind=kind, chars=len(text), truncated=truncated)
    return attack


# ------------------------------------------------------------------------------- text moderation
def moderate(text: str, source: str) -> Optional[SafetyResult]:
    """Blocked results carry the categories. Unreachable: local guards have no moderation, so only CONTENT_SAFETY_FAIL_CLOSED blocks."""
    if not (text or "").strip() or not _enabled("content_safety"):
        return None
    try:
        cats, was_cached = _cached(("moderate", _h(text[:10000])), lambda: _c().moderate(text[:10000]))
    except Exception as e:  # noqa: BLE001
        _unavailable("output", "text_moderation", source, e)
        return SafetyResult(True, unavailable=True) if settings.content_safety_fail_closed else None
    blocked = any(v >= settings.content_safety_threshold for v in cats.values())
    if blocked or not was_cached:
        decision("output", "text_moderation", "blocked" if blocked else "passed", source,
                 categories=cats, threshold=settings.content_safety_threshold)
    return SafetyResult(blocked, cats)


# ----------------------------------------------------------------------------------- groundedness
def ungrounded_cases(cases: list[dict], grounding_text: str, source: str = "test_cases", limit: int = 25) -> Optional[list[str]]:
    """Ids of generated test cases that Azure says are not supported by the story. None = not used / unreachable."""
    if not cases or not (grounding_text or "").strip() or not _enabled("content_safety"):
        return None
    srcs = [_scrub(grounding_text)[:GROUND_SRC_MAX]]
    bad: list[str] = []
    try:
        for c in cases[:limit]:
            body = _scrub(f"{c.get('title', '')}. Steps: {' '.join(c.get('steps') or [])} Expected: {c.get('expected', '')}")[:GROUND_TEXT_MAX]
            res, _ = _cached(("ground", _h(body), _h(srcs[0])), lambda b=body: _c().groundedness(b, srcs))
            if res.ungrounded:
                bad.append(c.get("id") or c.get("title", "?"))
    except Exception as e:  # noqa: BLE001
        _unavailable("output", "groundedness", source, e)
        return None
    decision("output", "groundedness", "flagged" if bad else "passed", source, checked=min(len(cases), limit),
             skipped=max(0, len(cases) - limit), ungrounded=bad[:20])
    return bad


# ------------------------------------------------------------------------------ protected material
def protected_material(code: str, filename: str) -> Optional[ProtectedResult]:
    if len((code or "").strip()) < CODE_MIN or not _enabled("content_safety"):
        return None
    pieces = _chunks(_scrub(code), CODE_CHUNK)
    if len(pieces) > 1 and len(pieces[-1]) < CODE_MIN:          # a too-short tail is joined to the previous chunk
        pieces[-2:] = [pieces[-2] + pieces[-1]]
    found = ProtectedResult()
    try:
        for p in pieces[:CODE_MAX_CHUNKS]:
            res, _ = _cached(("code", _h(p)), lambda x=p: _c().protected_code(x))
            if res.detected:
                found.detected = True
                found.citations += [c for c in res.citations if c]
    except Exception as e:  # noqa: BLE001
        _unavailable("output", "protected_material", filename, e)
        return None
    decision("output", "protected_material", "flagged" if found.detected else "passed", filename,
             chunks=min(len(pieces), CODE_MAX_CHUNKS), citations=found.citations[:5])
    return found


# ----------------------------------------------------------------------------------------- PII
def pii_redact(text: str, source: str = "") -> Optional[tuple[str, dict[str, int]]]:
    """Call AFTER the local regex pass. Returns (text, counts) or None when Azure is not used / unreachable."""
    if not (text or "").strip() or not _enabled("language"):
        return None
    docs = _chunks(text, PII_DOC_CHARS)[:PII_MAX_DOCS]
    rest = text[PII_DOC_CHARS * PII_MAX_DOCS:]
    try:
        ents, was_cached = _cached(("pii", _h(text[:PII_DOC_CHARS * PII_MAX_DOCS])), lambda: _c().pii(docs))
    except Exception as e:  # noqa: BLE001
        _unavailable("input", "pii_detection", source, e)
        return None
    wanted = {c.strip().lower() for c in settings.azure_pii_categories.split(",") if c.strip()}
    counts: dict[str, int] = {}
    out_docs = []
    for doc, found in zip(docs, ents):
        keep = [e for e in found if len(e.text.strip()) >= 2 and e.confidence >= settings.azure_pii_min_confidence
                and (not wanted or e.category.lower().replace(" ", "") in wanted) and _plausible(e.category, e.text)]
        for e in sorted({(x.text, x.category) for x in keep}, key=lambda t: -len(t[0])):
            label = _PII_LABEL.get(e[1].lower().replace(" ", ""), e[1].upper())
            n = doc.count(e[0])
            if n:
                doc = doc.replace(e[0], f"<{label}>")
                counts[f"AZURE_{label}"] = counts.get(f"AZURE_{label}", 0) + n
        out_docs.append(doc)
    if counts or not was_cached:
        decision("input", "pii_detection", "redacted" if counts else "passed", source or "prompt", counts=counts,
                 chars=len(text), unscanned_chars=len(rest))
    return "".join(out_docs) + rest, counts
