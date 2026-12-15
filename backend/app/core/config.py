"""Central configuration. Values come from environment variables (loaded from the repo-root .env)."""
from __future__ import annotations

import os
import logging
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


# the tool-server registry selects on these; the real systems are the only choice
os.environ["ATLASSIAN_MODE"] = "cloud"
os.environ["CI_MODE"] = "github"


def _bool(name: str, default: bool) -> bool:
    v = os.getenv(name)
    if v is None or v.strip() == "":
        return default
    return v.strip().lower() in {"1", "true", "yes", "on"}


def insecure_tls() -> bool:
    """Opt in to unverified outbound TLS in a hackathon environment."""
    return _bool("QAFORGE_INSECURE_TLS", False)


if insecure_tls():
    # Git operations and MCP subprocesses inherit this QAForge process setting.
    os.environ["GIT_SSL_NO_VERIFY"] = "true"


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except ValueError:
        return default


@dataclass
class Settings:
    # --- general ---------------------------------------------------------------------------
    data_dir: Path = field(default_factory=lambda: Path(os.getenv("QAFORGE_DATA_DIR", ROOT_DIR / "data")))
    frontend_origin: str = field(default_factory=lambda: os.getenv("FRONTEND_ORIGIN", "http://localhost:3000"))

    # --- providers (A8) --------------------------------------------------------------------
    genailab_base_url: str = field(default_factory=lambda: os.getenv("GENAILAB_BASE_URL", ""))
    genailab_api_key: str = field(default_factory=lambda: os.getenv("GENAILAB_API_KEY", ""))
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

    # External fallback (Groq / Gemini) takes data outside the approved boundary. Off unless switched on.
    allow_external_fallback: bool = field(default_factory=lambda: _bool("ALLOW_EXTERNAL_FALLBACK", False))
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
    run_token_budget: int = field(default_factory=lambda: _int("RUN_TOKEN_BUDGET", 400_000))
    run_step_budget: int = field(default_factory=lambda: _int("RUN_STEP_BUDGET", 60))
    triage_confidence_threshold: float = field(default_factory=lambda: float(os.getenv("TRIAGE_CONFIDENCE_THRESHOLD", "0.7")))

    # --- integrations ----------------------------------------------------------------------
    ci_poll_seconds: int = field(default_factory=lambda: _int("CI_POLL_SECONDS", 60))          # cloud CI cannot call us: we poll
    ci_auto_triage_hours: int = field(default_factory=lambda: _int("CI_AUTO_TRIAGE_HOURS", 6))  # only triage failures this fresh
    playwright_mcp_enabled: bool = field(default_factory=lambda: _bool("PLAYWRIGHT_MCP_ENABLED", False))
    project_context_file: str = field(default_factory=lambda: os.getenv("PROJECT_CONTEXT_FILE", ""))
    max_blocking_questions: int = field(default_factory=lambda: int(os.getenv("MAX_BLOCKING_QUESTIONS", "3")))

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

    # --- observability ------------------------------------------------------------------
    log_level: str = field(default_factory=lambda: os.getenv("LOG_LEVEL", "INFO"))

    # Read-only facts: a system is either connected or not.
    @property
    def atlassian_mode(self) -> str:
        return "cloud" if os.getenv("ATLASSIAN_SITE_URL") and os.getenv("ATLASSIAN_API_TOKEN") else ""

    @property
    def ci_mode(self) -> str:
        return "github" if os.getenv("GITHUB_ACTIONS_TOKEN") else ""

    @property
    def db_path(self) -> Path:
        return self.data_dir / "qaforge.db"

    @property
    def checkpoint_path(self) -> Path:
        return self.data_dir / "checkpoints.db"


settings = Settings()
settings.data_dir.mkdir(parents=True, exist_ok=True)


def _apply_saved_connections() -> None:
    from app.connections.persistence import ConnectionStoreError, read

    try:
        values = read(connections_file(), migrate=True)
    except ConnectionStoreError as error:
        logging.getLogger(__name__).error("%s", error)
        return
    from app.connections.persistence import CONNECTION_ENV_KEYS

    os.environ.update({key: value for key, value in values.items() if key in CONNECTION_ENV_KEYS})


_apply_saved_connections()
