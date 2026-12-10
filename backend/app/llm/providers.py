"""LLM providers. TCS GenAI Lab, Groq and Gemini all expose OpenAI-compatible APIs, so one client class
serves all three. There is no offline or mock mode: QAForge always calls real models."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Optional

import openai

from app.core.config import settings

try:  # openai>=3 ships with httpx2; older versions use httpx
    import httpx2 as _httpx  # type: ignore
except Exception:  # pragma: no cover
    import httpx as _httpx  # type: ignore

log = logging.getLogger("qaforge.llm")

# Errors that trigger retry / fallback (timeouts, connection problems, 429, 5xx)
RETRIABLE_ERRORS: tuple = (openai.APITimeoutError, openai.APIConnectionError, openai.RateLimitError,
                           openai.InternalServerError)


def is_retriable(e: Exception) -> bool:
    if isinstance(e, RETRIABLE_ERRORS):
        return True
    status = getattr(e, "status_code", None)
    return isinstance(status, int) and status >= 500


def is_unavailable(e: Exception) -> bool:
    """The provider refuses THIS caller or model (401 bad key, 403 no access or quota, 404 model retired or not deployed).
    It says nothing about the request itself, so the next model in the chain may well work. A 400 or 422 still stops the
    chain: those mean the request is bad and would fail the same way everywhere."""
    status = getattr(e, "status_code", None)
    return isinstance(status, int) and status in (401, 403, 404, 408)


def is_content_filter(e: Exception) -> bool:
    """Azure / OpenAI content-filter refusals (HTTP 400, code content_filter). Never retried on another provider:
    falling back would bypass the filter that just blocked the text."""
    text = f"{type(e).__name__} {e} {getattr(e, 'body', '')} {getattr(e, 'code', '')}"
    return "content_filter" in text or "ResponsibleAIPolicyViolation" in text


@dataclass
class ChatResponse:
    text: str
    tokens_in: int
    tokens_out: int


class OpenAICompatProvider:
    def __init__(self, name: str, base_url: str, api_key: str, verify: Any = True):
        self.name = name
        self.base_url = base_url
        self.api_key = api_key
        self._verify = verify
        self._client: Optional[openai.OpenAI] = None

    @property
    def configured(self) -> bool:
        return bool(self.base_url and self.api_key)

    @property
    def client(self) -> openai.OpenAI:
        if self._client is None:
            http_client = _httpx.Client(verify=self._verify, timeout=settings.llm_timeout_s)
            self._client = openai.OpenAI(base_url=self.base_url, api_key=self.api_key, max_retries=0,
                                         timeout=settings.llm_timeout_s, http_client=http_client)
        return self._client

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
        text = resp.choices[0].message.content or ""
        usage = getattr(resp, "usage", None)
        return ChatResponse(text=text,
                            tokens_in=getattr(usage, "prompt_tokens", 0) or 0,
                            tokens_out=getattr(usage, "completion_tokens", 0) or 0)

    def embed(self, model: str, texts: list[str]) -> tuple[list[list[float]], int]:
        resp = self.client.embeddings.create(model=model, input=texts)
        usage = getattr(resp, "usage", None)
        return [d.embedding for d in resp.data], getattr(usage, "prompt_tokens", 0) or 0

    def transcribe(self, model: str, filename: str, data: bytes) -> str:
        resp = self.client.audio.transcriptions.create(model=model, file=(filename, data))
        return getattr(resp, "text", str(resp))

    def list_models(self) -> list[str]:
        return sorted(m.id for m in self.client.models.list())


def _tls_for(bundle: str):
    """CA bundle if given, else the operating system's trust store (corporate TLS inspection), else default."""
    if bundle:
        return bundle
    try:
        import ssl

        import truststore
        return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except Exception:  # pragma: no cover - truststore is optional
        return True


class AzureFoundryProvider(OpenAICompatProvider):
    """Azure AI Foundry / Azure OpenAI with an API key. `model` in a call is the DEPLOYMENT name.

    * endpoint containing /openai/v1  -> the v1 API through the standard OpenAI client
    * any other endpoint              -> classic AzureOpenAI client with AZURE_FOUNDRY_API_VERSION"""

    def __init__(self) -> None:
        super().__init__("azure", settings.azure_endpoint.rstrip("/"), settings.azure_api_key,
                         _tls_for(settings.azure_ca_bundle or settings.genailab_ca_bundle))

    @property
    def v1(self) -> bool:
        return "/openai/v1" in self.base_url

    @property
    def client(self):  # type: ignore[override]
        if self._client is None:
            http_client = _httpx.Client(verify=self._verify, timeout=settings.llm_timeout_s)
            if self.v1:
                self._client = openai.OpenAI(base_url=self.base_url + "/", api_key=self.api_key, max_retries=0,
                                             timeout=settings.llm_timeout_s, http_client=http_client)
            else:
                self._client = openai.AzureOpenAI(azure_endpoint=self.base_url, api_key=self.api_key,
                                                  api_version=settings.azure_api_version, max_retries=0,
                                                  timeout=settings.llm_timeout_s, http_client=http_client)
        return self._client

    def list_models(self) -> list[str]:
        """Azure lists base models, not your deployments, so the smoke test cannot check deployment names."""
        try:
            return super().list_models()
        except Exception:
            return []


EXTERNAL_PROVIDERS = {"groq", "gemini"}


def is_external(provider: str) -> bool:
    """True when data leaves the company-approved boundary (governance: AZURE_FOUNDRY_INTERNAL)."""
    if provider == "azure":
        return not settings.azure_internal
    return provider in EXTERNAL_PROVIDERS


def _genailab_verify():
    if settings.genailab_ca_bundle:
        return settings.genailab_ca_bundle
    if not settings.genailab_ssl_verify:
        log.warning("GENAILAB_SSL_VERIFY=false: TLS verification is DISABLED for TCS GenAI Lab")
        return False
    return True


@lru_cache(maxsize=None)
def get_provider(name: str) -> OpenAICompatProvider:
    if name == "genailab":
        # Used exactly as given. If your gateway serves under /v1, include it in GENAILAB_BASE_URL.
        base = settings.genailab_base_url.rstrip("/")
        return OpenAICompatProvider("genailab", base, settings.genailab_api_key, _genailab_verify())
    if name == "azure":
        return AzureFoundryProvider()
    if name == "groq":
        return OpenAICompatProvider("groq", settings.groq_base_url, settings.groq_api_key)
    if name == "gemini":
        return OpenAICompatProvider("gemini", settings.gemini_base_url, settings.gemini_api_key)
    raise ValueError(f"Unknown provider '{name}'")
