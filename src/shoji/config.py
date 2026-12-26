"""Runtime settings, loaded from environment variables and `.env`."""

from dataclasses import dataclass
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

from shoji.detect.ml import DEFAULT_MODEL

# Where `npm run build` in dashboard/ writes the React app.
DASHBOARD_BUILD = Path(__file__).parent / "static" / "dashboard"


@dataclass(frozen=True)
class Provider:
    """An OpenAI-compatible upstream."""

    name: str
    base_url: str
    api_key: str


# Known OpenAI-compatible endpoints. Adding a provider is one entry here plus a key setting.
PROVIDER_BASE_URLS: dict[str, str] = {
    "groq": "https://api.groq.com/openai/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
    "openrouter": "https://openrouter.ai/api/v1",
}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Where `python -m shoji` listens. 0.0.0.0 exposes it beyond this machine (containers).
    shoji_host: str = "127.0.0.1"
    shoji_port: int = 8000

    shoji_provider: str = "groq"
    # Replaces the provider's base URL, e.g. a local OpenAI-compatible server or a mock
    # upstream for benchmarks. The provider's API key is still used.
    shoji_base_url: str = ""
    shoji_upstream_timeout: float = 60.0
    # Retries for connection failures and 5xx responses, before any response is sent.
    shoji_upstream_retries: int = 1
    shoji_retry_backoff: float = 0.5
    # Used only when a request omits `model`.
    shoji_default_model: str | None = None

    # Redact personal data before forwarding and restore it in replies. Off = pass-through.
    shoji_redact: bool = True
    # Rule detections scoring below this are ignored (e.g. a bare 91+mobile run as Aadhaar,
    # 0.4). The NER model uses its own per-type thresholds below.
    shoji_min_score: float = 0.5

    # NER model for names, addresses and organisations (needs the [ml] extra). Off until
    # the merged detector is measured in Stage 6.
    shoji_ml: bool = False
    shoji_ml_model: str = DEFAULT_MODEL
    # Per-type overrides of shoji.detect.ml.DEFAULT_THRESHOLDS, as JSON: {"PERSON": 0.3}.
    shoji_ml_thresholds: dict[str, float] = {}

    # SQLite audit log of request metadata (never content or values); unset = off. Needed
    # for the dashboard's stats and history.
    shoji_audit_db: str = ""
    # Longest text the playground accepts, in characters.
    shoji_playground_max_chars: int = 5000

    # Public demo mode (see shoji/demo.py): proxy endpoint off; the playground sends only
    # the built-in synthetic samples to the LLM, with the default model, rate-limited.
    shoji_demo: bool = False
    shoji_demo_llm_per_ip_per_hour: int = 10
    shoji_demo_llm_per_minute: int = 15  # across all visitors
    shoji_demo_max_tokens: int = 400

    # Built dashboard served at /dashboard (see dashboard/README in the main README).
    shoji_dashboard_dir: Path = DASHBOARD_BUILD

    # Encrypted placeholder vault; unset key = no vault (see shoji/vault.py).
    shoji_vault_key: str = ""
    shoji_vault_path: str = "shoji_vault.db"
    shoji_vault_ttl_hours: float = 24.0

    groq_api_key: str = ""
    gemini_api_key: str = ""
    openrouter_api_key: str = ""

    def provider(self) -> Provider:
        name = self.shoji_provider.lower()
        if name not in PROVIDER_BASE_URLS:
            known = ", ".join(sorted(PROVIDER_BASE_URLS))
            raise ValueError(f"Unknown provider {name!r}; expected one of: {known}")
        api_key = getattr(self, f"{name}_api_key")
        base_url = self.shoji_base_url.rstrip("/") or PROVIDER_BASE_URLS[name]
        return Provider(name=name, base_url=base_url, api_key=api_key)
