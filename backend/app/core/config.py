"""
Application settings — single source of truth for environment config.

Settings are declared via pydantic-settings, which gives:
    - Type validation at instantiation (missing required vars fail fast)
    - IDE autocomplete and type-checking on every access
    - One declarative surface for all env-dependent configuration

load_dotenv() is called on import to populate os.environ from .env.
This is needed because third-party libraries (ChatOpenAI, yfinance, etc.)
read from os.environ directly and don't know about our Settings class.
With this single import-time side effect, the rest of the app needs no
further env-loading code.
"""

import warnings
from functools import lru_cache

from dotenv import load_dotenv
from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Populate os.environ from .env before any Settings instantiation
# or third-party library imports that depend on env vars.
load_dotenv()


class Settings(BaseSettings):
    """Typed application settings.

    Field rules:
        - No default value → required. Missing => ValidationError at boot.
        - With default value → optional. Override via env var or .env.

    Versioning:
        V1: OpenAI credentials only.
        V2: + DATABASE_URL (Postgres).
        V3: + TAVILY_API_KEY, + OPENAI_MODEL_SYNTHESIZER upgraded to gpt-4o.
        V7: + TELEGRAM_BOT_TOKEN, RESEND_API_KEY, FROM_EMAIL, PUBLIC_APP_BASE_URL, DUE_CHECK_INTERVAL_MINUTES (delivery + scheduler).
        V27: + LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY / LANGFUSE_BASE_URL (optional tracing).
        V31: + OPENAI_MODEL_DIGEST (daily pulse / weekly brief writer).
        V54: + APP_ENV, CORS_ORIGINS (deploy). APP_ENV=production turns the
             API docs off and refuses to boot with a weak or missing
             AUTH_SECRET or the dev database password.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,  # OPENAI_API_KEY and openai_api_key both match
        extra="ignore",  # don't error on unknown env vars
    )

    # ─── Required ───
    openai_api_key: str
    database_url: str
    tavily_api_key: str

    # ─── Optional with defaults ───
    openai_model_synthesizer: str = "gpt-4o-mini"
    # V31: the small model that phrases the daily pulse / weekly brief. It only
    # writes words; every number is computed in Python.
    openai_model_digest: str = "gpt-4o-mini"
    telegram_bot_token: str | None = None
    # V29: the bot's @username (without the @). Optional; when set, the link-code
    # endpoint also returns a t.me deep link that pre-fills "/start CODE".
    telegram_bot_username: str | None = None
    resend_api_key: str | None = None
    from_email: str = "PortfolioPilot <onboarding@resend.dev>"
    public_app_base_url: str = "http://localhost:3000"
    due_check_interval_minutes: int = 10
    # V30: shared secret for an EXTERNAL cron hitting POST /api/run-due-deliveries
    # (sent as the X-Cron-Secret header). Unset = the HTTP trigger is off; the
    # in-process scheduler calls dispatch_due() directly and never needs it.
    cron_secret: str | None = None
    # V9: shared secret for verifying the frontend-minted API token (HS256) —
    # the SAME value as the frontend's AUTH_SECRET. Optional so the app still
    # boots without it; the auth dependency 500s if a guarded route is hit while
    # it's unset (a deployment error, surfaced loudly).
    auth_secret: str | None = None
    # V16: optional Bank of Israel policy rate (percent). When set, it's surfaced
    # as Israeli-market context in the report; left unset by default so the line
    # only appears when configured.
    bank_of_israel_rate: float | None = None
    # V27: optional Langfuse tracing. Both keys set => every graph run is traced.
    # The langfuse SDK reads these (and LANGFUSE_BASE_URL) from os.environ
    # itself; they're declared here so "is tracing on?" has one typed answer.
    langfuse_public_key: str | None = None
    langfuse_secret_key: str | None = None
    langfuse_base_url: str | None = None
    # V34: official monthly fund returns (Capital Market Authority open data on
    # data.gov.il). Off switch + optional resource ids; an empty id is found by
    # searching the catalogue on first use.
    fund_returns_enabled: bool = True
    gemelnet_resource_id: str | None = None
    pensionnet_resource_id: str | None = None
    bituachnet_resource_id: str | None = None
    # V51: Web Push for the installed app. All three set => push is on. Make a
    # key pair with `python -m app.tools.push_sender genkeys`. The subject is a
    # contact the push services can reach (mailto: or https:).
    vapid_public_key: str | None = None
    vapid_private_key: str | None = None
    vapid_subject: str | None = None
    # V54: deployment. "production" on the server (set it in the Deployment's
    # env); anything else is development. Production hides /docs and /openapi.json
    # and fails fast on unsafe secrets (see _check_production below).
    app_env: str = "development"
    # V54: browser origins allowed by CORS, comma-separated. In production the
    # app and the API share one origin (the Ingress serves the API under /backend), so
    # CORS is not needed there; this stays for local dev on :3000 -> :8000.
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"
    # V54, for Kubernetes. Both default to on, so docker compose and a single
    # server keep working with no change.
    # SCHEDULER_ENABLED=false: the web process does not run the recurring jobs;
    # run them as CronJobs with `python -m app.jobs <name>` instead. Keep it on
    # if you run the jobs nowhere else, or nothing gets sent.
    scheduler_enabled: bool = True
    # MIGRATE_ON_STARTUP=false: the web process does not create tables or patch
    # columns at boot; run `python -m app.jobs migrate` as a Job first.
    migrate_on_startup: bool = True

    @property
    def is_production(self) -> bool:
        return self.app_env.strip().lower() == "production"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @model_validator(mode="after")
    def _check_production(self) -> "Settings":
        """Refuse to boot a production server with secrets that are unsafe."""
        if not self.is_production:
            return self
        problems: list[str] = []
        if not self.auth_secret or len(self.auth_secret) < 32:
            problems.append("AUTH_SECRET must be set and at least 32 characters")
        if ":portfoliopilot@" in self.database_url:
            problems.append("DATABASE_URL uses the dev password 'portfoliopilot'")
        if "*" in self.cors_origin_list:
            problems.append("CORS_ORIGINS must not be '*'")
        if self.public_app_base_url.startswith("http://"):
            problems.append("PUBLIC_APP_BASE_URL must be https:// in production")
        if problems:
            raise ValueError("Unsafe production settings: " + "; ".join(problems))
        return self


@lru_cache
def get_settings() -> Settings:
    """Return the singleton Settings instance.

    @lru_cache means .env is parsed and validated once on first call;
    every subsequent call returns the cached instance for free. This is
    the standard FastAPI pattern for settings shared across handlers.

    Use in FastAPI routes via:
        @app.get(...)
        def handler(settings: Settings = Depends(get_settings)):
            ...
    """
    return Settings()


warnings.filterwarnings(
    "ignore",
    message="Pydantic serializer warnings",
    category=UserWarning,
)
