"""Central configuration. Values come from environment variables (loaded from the repo-root .env)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parents[3]          # repo root (qaforge/)
BACKEND_DIR = ROOT_DIR / "backend"
APP_DIR = BACKEND_DIR / "app"

if not os.getenv("QAFORGE_SKIP_DOTENV"):          # the test suite sets this so a real .env never leaks into tests
    load_dotenv(ROOT_DIR / ".env", override=False)


def connections_file() -> Path:
    return Path(os.getenv("QAFORGE_DATA_DIR", ROOT_DIR / "data")) / "connections.json"


def _apply_saved_connections() -> None:
    """Values saved from the Connections page win over .env (see app/connections/store.py)."""
    try:
        import json
        f = connections_file()
        if f.exists():
            for k, v in (json.loads(f.read_text(encoding="utf-8")) or {}).items():
                if isinstance(v, str):
                    os.environ[k] = v
    except Exception:  # noqa: BLE001  (a damaged file must never stop QAForge from starting)
        pass


_apply_saved_connections()


def _bool(name: str, default: bool) -> bool:
    v = os.getenv(name)
    if v is None or v.strip() == "":
        return default
    return v.strip().lower() in {"1", "true", "yes", "on"}


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except ValueError:
        return default


@dataclass
class Settings:
    # --- general ---------------------------------------------------------------------------
    app_name: str = "QAForge"
    data_dir: Path = field(default_factory=lambda: Path(os.getenv("QAFORGE_DATA_DIR", ROOT_DIR / "data")))
    demo_mode: bool = field(default_factory=lambda: _bool("QAFORGE_DEMO_MODE", True))
    default_project: str = field(default_factory=lambda: os.getenv("QAFORGE_DEFAULT_PROJECT", "PAY"))
    api_port: int = field(default_factory=lambda: _int("QAFORGE_API_PORT", 8000))
    sample_app_port: int = field(default_factory=lambda: _int("SAMPLE_APP_PORT", 8100))
    frontend_origin: str = field(default_factory=lambda: os.getenv("FRONTEND_ORIGIN", "http://localhost:3000"))

    # --- providers (A8) --------------------------------------------------------------------
    genailab_base_url: str = field(default_factory=lambda: os.getenv("GENAILAB_BASE_URL", ""))
    genailab_api_key: str = field(default_factory=lambda: os.getenv("GENAILAB_API_KEY", ""))
    genailab_ssl_verify: bool = field(default_factory=lambda: _bool("GENAILAB_SSL_VERIFY", True))
    genailab_ca_bundle: str = field(default_factory=lambda: os.getenv("GENAILAB_CA_BUNDLE", ""))
    groq_api_key: str = field(default_factory=lambda: os.getenv("GROQ_API_KEY", ""))
    groq_base_url: str = field(default_factory=lambda: os.getenv("GROQ_BASE_URL", "https://api.groq.com/openai/v1"))
    gemini_api_key: str = field(default_factory=lambda: os.getenv("GEMINI_API_KEY", ""))
    gemini_base_url: str = field(default_factory=lambda: os.getenv(
        "GEMINI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai/"))
    # Azure AI Foundry / Azure OpenAI (key auth). Endpoint styles accepted:
    #   https://<resource>.openai.azure.com/openai/v1/          (v1 API, recommended)
    #   https://<resource>.services.ai.azure.com/openai/v1/     (Foundry resource, v1 API)
    #   https://<resource>.openai.azure.com/                    (classic, uses AZURE_FOUNDRY_API_VERSION)
    azure_endpoint: str = field(default_factory=lambda: os.getenv("AZURE_FOUNDRY_ENDPOINT", ""))
    azure_api_key: str = field(default_factory=lambda: os.getenv("AZURE_FOUNDRY_API_KEY", ""))
    azure_api_version: str = field(default_factory=lambda: os.getenv("AZURE_FOUNDRY_API_VERSION", "2025-04-01-preview"))
    azure_ca_bundle: str = field(default_factory=lambda: os.getenv("AZURE_FOUNDRY_CA_BUNDLE", ""))
    # Governance: is Azure inside the company's approved boundary? True = sensitive calls may use it.
    azure_internal: bool = field(default_factory=lambda: _bool("AZURE_FOUNDRY_INTERNAL", True))
    llm_timeout_s: int = field(default_factory=lambda: _int("LLM_TIMEOUT_S", 90))

    # External fallback (Groq / Gemini) takes data outside TCS GenAI Lab.
    # Default: on in demo mode, off otherwise. Can be forced with ALLOW_EXTERNAL_FALLBACK.
    allow_external_fallback: bool = field(default_factory=lambda: _bool(
        "ALLOW_EXTERNAL_FALLBACK", _bool("QAFORGE_DEMO_MODE", True)))
    llm_cache_enabled: bool = field(default_factory=lambda: _bool("LLM_CACHE_ENABLED", True))

    # --- guardrails ----------------------------------------------------------------------
    # Optional Azure AI Content Safety (text:analyze). Blocks user-facing text with severity >= threshold (0/2/4/6).
    content_safety_endpoint: str = field(default_factory=lambda: os.getenv("CONTENT_SAFETY_ENDPOINT", ""))
    content_safety_key: str = field(default_factory=lambda: os.getenv("CONTENT_SAFETY_KEY", ""))
    content_safety_threshold: int = field(default_factory=lambda: _int("CONTENT_SAFETY_THRESHOLD", 4))
    content_safety_fail_closed: bool = field(default_factory=lambda: _bool("CONTENT_SAFETY_FAIL_CLOSED", False))
    # GUARDRAIL_PROVIDER: local = regex guards only (default) | azure = Azure services decide where they cover the same
    # ground (injection); local regex stays the PII baseline | both = local AND Azure, block if either objects.
    # Azure being unreachable always falls back to the local guards. See docs/AZURE_GUARDRAILS.md.
    guardrail_provider: str = field(default_factory=lambda: os.getenv("GUARDRAIL_PROVIDER", "local").strip().lower() or "local")
    guardrail_timeout_s: int = field(default_factory=lambda: _int("GUARDRAIL_TIMEOUT_S", 8))
    content_safety_api_version: str = field(default_factory=lambda: os.getenv("CONTENT_SAFETY_API_VERSION", "2024-09-01"))
    content_safety_preview_api_version: str = field(default_factory=lambda: os.getenv("CONTENT_SAFETY_PREVIEW_API_VERSION", "2024-09-15-preview"))
    language_endpoint: str = field(default_factory=lambda: os.getenv("AZURE_LANGUAGE_ENDPOINT", ""))
    language_key: str = field(default_factory=lambda: os.getenv("AZURE_LANGUAGE_KEY", ""))
    language_api_version: str = field(default_factory=lambda: os.getenv("AZURE_LANGUAGE_API_VERSION", "2023-04-01"))
    azure_pii_categories: str = field(default_factory=lambda: os.getenv(
        "AZURE_PII_CATEGORIES", "Person,PhoneNumber,Email,Address,CreditCardNumber,InternationalBankingAccountNumber,IPAddress,Password"))
    azure_pii_min_confidence: float = field(default_factory=lambda: float(os.getenv("AZURE_PII_MIN_CONFIDENCE", "0.6") or 0.6))
    pii_engine: str = field(default_factory=lambda: os.getenv("PII_ENGINE", "regex"))  # regex | presidio
    injection_llm_check: bool = field(default_factory=lambda: _bool("INJECTION_LLM_CHECK", False))
    run_token_budget: int = field(default_factory=lambda: _int("RUN_TOKEN_BUDGET", 400_000))
    run_step_budget: int = field(default_factory=lambda: _int("RUN_STEP_BUDGET", 60))
    triage_confidence_threshold: float = field(default_factory=lambda: float(os.getenv("TRIAGE_CONFIDENCE_THRESHOLD", "0.7")))

    # --- integrations ----------------------------------------------------------------------
    # mock = built-in mocks; real systems: ATLASSIAN_MODE=cloud, TESTRAIL_MODE=real, CI_MODE=jenkins|github (cloud)
    atlassian_mode: str = field(default_factory=lambda: os.getenv("ATLASSIAN_MODE", "mock"))
    testrail_mode: str = field(default_factory=lambda: os.getenv("TESTRAIL_MODE", "mock"))
    ci_mode: str = field(default_factory=lambda: os.getenv("CI_MODE", "mock"))
    ci_poll_seconds: int = field(default_factory=lambda: _int("CI_POLL_SECONDS", 60))          # cloud CI cannot call us: we poll
    ci_auto_triage_hours: int = field(default_factory=lambda: _int("CI_AUTO_TRIAGE_HOURS", 6))  # only triage failures this fresh
    playwright_mcp_enabled: bool = field(default_factory=lambda: _bool("PLAYWRIGHT_MCP_ENABLED", False))
    project_context_file: str = field(default_factory=lambda: os.getenv("PROJECT_CONTEXT_FILE", ""))
    max_blocking_questions: int = field(default_factory=lambda: int(os.getenv("MAX_BLOCKING_QUESTIONS", "3")))
    app_under_test_url: str = field(default_factory=lambda: os.getenv("APP_UNDER_TEST_URL", "http://localhost:8100/"))
    run_generated_tests: bool = field(default_factory=lambda: _bool("RUN_GENERATED_TESTS", False))

    # --- governance ----------------------------------------------------------------------
    gov_environment: str = field(default_factory=lambda: os.getenv("GOV_ENVIRONMENT", "demo").lower())   # demo | production
    gov_enforce_roles: bool = field(default_factory=lambda: _bool("GOV_ENFORCE_ROLES", False))
    # Trust an identity header set by your SSO / reverse proxy (oauth2-proxy, Azure App Service auth...).
    gov_trust_proxy_user: bool = field(default_factory=lambda: _bool("GOV_TRUST_PROXY_USER", False))
    gov_policy_file: str = field(default_factory=lambda: os.getenv("GOVERNANCE_POLICY_FILE", ""))

    # --- sign-in (app/auth). QAFORGE_AUTH=off keeps the old behaviour (self-asserted name, no login) for local demos. -----
    auth_enabled: bool = field(default_factory=lambda: os.getenv("QAFORGE_AUTH", "on").strip().lower() not in ("off", "false", "0", "no"))
    secret_key: str = field(default_factory=lambda: os.getenv("QAFORGE_SECRET_KEY", ""))          # encrypts MFA secrets at rest
    cookie_secure: bool = field(default_factory=lambda: _bool("QAFORGE_COOKIE_SECURE", False))    # true when served over HTTPS
    cookie_samesite: str = field(default_factory=lambda: os.getenv("QAFORGE_COOKIE_SAMESITE", "lax").lower())   # lax | none (cross-site hosting, needs HTTPS)
    bootstrap_token: str = field(default_factory=lambda: os.getenv("QAFORGE_BOOTSTRAP_TOKEN", ""))  # needed to create the first admin from a non-local machine
    api_token: str = field(default_factory=lambda: os.getenv("QAFORGE_API_TOKEN", ""))            # service token (IDE plugin / scripts)
    webhook_token: str = field(default_factory=lambda: os.getenv("QAFORGE_WEBHOOK_TOKEN", ""))    # CI webhooks from other machines

    # --- observability ------------------------------------------------------------------
    otel_endpoint: str = field(default_factory=lambda: os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", ""))
    langfuse_public_key: str = field(default_factory=lambda: os.getenv("LANGFUSE_PUBLIC_KEY", ""))
    langfuse_secret_key: str = field(default_factory=lambda: os.getenv("LANGFUSE_SECRET_KEY", ""))
    langfuse_host: str = field(default_factory=lambda: os.getenv("LANGFUSE_HOST", "https://cloud.langfuse.com"))
    log_level: str = field(default_factory=lambda: os.getenv("LOG_LEVEL", "INFO"))

    @property
    def db_path(self) -> Path:
        return self.data_dir / "qaforge.db"

    @property
    def checkpoint_path(self) -> Path:
        return self.data_dir / "checkpoints.db"

    @property
    def mock_state_dir(self) -> Path:
        return self.data_dir / "mock_state"

    @property
    def evidence_dir(self) -> Path:
        return self.data_dir / "evidence"

    @property
    def sample_app_dir(self) -> Path:
        return ROOT_DIR / "sample-app"


settings = Settings()
settings.data_dir.mkdir(parents=True, exist_ok=True)
