from functools import lru_cache
from typing import Any

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# libpq/psycopg-only query params that asyncpg.connect() does not accept and
# would raise on. Managed hosts (Neon, Supabase, …) append these to their
# copy-paste connection strings, so we strip them rather than fail at connect.
_LIBPQ_ONLY_PARAMS = frozenset(
    {
        "channel_binding",
        "gssencmode",
        "sslcert",
        "sslkey",
        "sslrootcert",
        "sslcrl",
        "options",
    }
)


class Settings(BaseSettings):
    """Application settings loaded from environment variables and .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Database
    database_url: str

    @field_validator("database_url")
    @classmethod
    def _use_async_driver(cls, value: str) -> str:
        """Normalize managed-host Postgres URLs for asyncpg.

        Managed hosts emit a bare ``postgres(ql)://`` URL that the app and
        Alembic must run on the asyncpg driver, so coerce the scheme. Their
        copy-paste strings (e.g. Neon) also carry libpq-only query params such
        as ``sslmode`` and ``channel_binding``; asyncpg does not understand
        those names and would raise on connect, so translate ``sslmode`` to
        asyncpg's ``ssl`` and drop the rest. TLS is preserved either way.
        """
        if not value.startswith(("postgresql://", "postgres://", "postgresql+")):
            return value
        if value.startswith("postgresql://"):
            value = value.replace("postgresql://", "postgresql+asyncpg://", 1)
        elif value.startswith("postgres://"):
            value = value.replace("postgres://", "postgresql+asyncpg://", 1)
        if "+asyncpg" in value.split("://", 1)[0]:
            value = cls._normalize_query_for_asyncpg(value)
        return value

    @classmethod
    def _normalize_query_for_asyncpg(cls, url: str) -> str:
        """Make a URL's query string safe for asyncpg.

        Renames ``sslmode`` to ``ssl`` (asyncpg's name for the same modes) and
        removes libpq-only params asyncpg rejects. Other params are preserved.
        """
        from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

        parts = urlsplit(url)
        if not parts.query:
            return url
        has_sslmode = "sslmode" in parts.query
        pairs = []
        for key, val in parse_qsl(parts.query, keep_blank_values=True):
            if key in _LIBPQ_ONLY_PARAMS:
                continue  # unsupported by asyncpg — drop
            if key == "sslmode":
                key = "ssl"
            elif key == "ssl" and has_sslmode:
                continue  # sslmode wins over any pre-existing ssl
            pairs.append((key, val))
        return urlunsplit(parts._replace(query=urlencode(pairs)))

    # JWT / Authentication
    jwt_secret_key: str
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 30
    # A refresh token just replaced by /auth/refresh still works for this many seconds, so
    # a phone that lost the refresh response (flaky network) is not logged out.
    refresh_token_reuse_grace_seconds: int = 60

    # Security — CORS, rate limiting, headers
    # Comma-separated allowed browser origins; empty means no cross-origin access.
    cors_allow_origins: str = ""
    rate_limit_enabled: bool = True
    rate_limit_default: str = "200/minute"
    security_headers_enabled: bool = True
    # Reject request bodies larger than this (abuse protection). Covers the
    # largest legitimate upload (voice/meeting audio) with headroom.
    max_request_body_bytes: int = 50 * 1024 * 1024

    # Observability
    log_json: bool = True
    sentry_dsn: str = ""

    # Timezone used to resolve meeting times until users have their own (IANA name)
    meeting_timezone: str = "Asia/Kolkata"

    # Background scheduler
    scheduler_enabled: bool = True
    reminder_sweep_seconds: int = 60
    email_sync_seconds: int = 600
    background_job_sweep_seconds: int = 30
    # How often to look for users whose morning briefing is due (in their own time).
    # Every 5 minutes, so it arrives within minutes of the time the user picked.
    briefing_sweep_seconds: int = 300
    # How often each user's day is closed in their own time: one-off tasks whose day
    # ended become failed, missed habit days are written down, habit reminders are set.
    task_day_sweep_seconds: int = 900

    # Push notifications (Firebase Cloud Messaging)
    fcm_project_id: str = ""
    fcm_credentials_path: str = ""

    # Embeddings (semantic memory retrieval)
    embedding_provider: str = "gemini"
    embedding_model: str = "gemini-embedding-001"

    # AI Provider
    ai_provider: str = "openai"
    openai_api_key: str = ""
    openai_model: str = "gpt-4o"
    openai_timeout_seconds: int = 15
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.0-flash"
    gemini_timeout_seconds: int = 15
    # Understanding requests: Gemini reads each message (with the last few turns) and says
    # what the user wants done. When it is off, unreachable or slow, the built-in pattern
    # parsers are used instead, so chat never stops working.
    request_understanding_enabled: bool = True
    request_understanding_model: str = "gemini-flash-lite-latest"  # empty: gemini_model
    request_understanding_timeout_seconds: float = 6.0
    groq_api_key: str = ""
    groq_model: str = "llama-3.3-70b-versatile"
    groq_timeout_seconds: int = 15
    open_router_api_key: str = ""
    open_router_model: str = "openai/gpt-4o-mini"
    open_router_timeout_seconds: int = 15
    hugging_face_api_key: str = ""
    hugging_face_model: str = "microsoft/Phi-3-mini-4k-instruct"
    hugging_face_timeout_seconds: int = 30
    github_token: str = ""
    github_model: str = "gpt-4o"
    github_timeout_seconds: int = 15
    # Hard per-provider deadline enforced by the failover chain. Bounds each
    # attempt so a hanging/slow provider fails over fast instead of stalling the
    # whole request (which previously had no effective ceiling).
    ai_request_timeout_seconds: int = 25
    # Deadline for a single embedding call; on timeout retrieval degrades to
    # keyword search instead of blocking the chat response.
    embedding_timeout_seconds: int = 8

    # Stripe configuration
    stripe_api_key: str = ""
    stripe_publishable_key: str = ""
    stripe_webhook_secret: str = ""

    # Razorpay configuration (interim/sideload billing, India — UPI/cards/netbanking)
    razorpay_key_id: str = ""
    razorpay_key_secret: str = ""
    razorpay_webhook_secret: str = ""
    # Maps our plan_id -> Razorpay plan_id (created in the Razorpay dashboard), e.g.
    # {"premium_monthly": "plan_XXXX", "premium_annual": "plan_YYYY"}.
    razorpay_plan_ids: dict[str, str] = Field(default_factory=dict)

    # Google Play Billing configuration (Play Store launch — digital subscriptions)
    google_play_package_name: str = ""
    # Service-account JSON (Google Play Developer API) as a string, or a file path.
    google_play_service_account_json: str = ""
    # Maps our plan_id -> Play product/subscription id, e.g.
    # {"premium_monthly": "raghvi_premium_monthly", "premium_annual": "raghvi_premium_annual"}.
    google_play_product_ids: dict[str, str] = Field(default_factory=dict)
    # Who may send Real-time Developer Notifications: the service account the Pub/Sub push
    # subscription signs in as, and the audience set on it. Both are needed to accept any.
    google_play_rtdn_service_account: str = ""
    google_play_rtdn_audience: str = ""

    # Payment adapter configuration. Options: "stripe", "razorpay", "google_play".
    payment_provider: str = "stripe"
    payment_provider_config: dict[str, Any] = Field(default_factory=dict)

    # Voice provider configuration
    elevenlabs_api_key: str = ""
    elevenlabs_model_id: str = "eleven_multilingual_v2"
    # Cloned "Raghvi" voice id in ElevenLabs. Used only for paid/subscribed users; free
    # users always get edge_tts. Empty falls back to the provider's default voice.
    elevenlabs_voice_id: str = ""

    cartesia_api_key: str = ""
    cartesia_model_id: str = "sonic"

    deepgram_api_key: str = ""
    deepgram_model: str = "aura-asteria-en"

    nvidia_api_key: str = ""
    nvidia_model: str = "fastpitch"

    # IndicF5 & Coqui inference service configuration
    indicf5_endpoint_url: str = ""
    indicf5_model_id: str = "ai4bharat/IndicF5"
    coqui_endpoint_url: str = ""
    coqui_model_name: str = "tts_models/multilingual/multi-dataset/xtts_v2"

    # Voice provider priority (comma-separated, will try in order)
    voice_provider_priority: str = "edge_tts,elevenlabs,cartesia,deepgram,coqui_xtts"

    # Voice synthesis settings
    voice_sample_rate: int = 44100
    voice_bit_depth: int = 16
    voice_channels: int = 1
    voice_format: str = "wav"

    # Voice limits
    voice_clone_min_duration: int = 45
    voice_clone_max_duration: int = 120
    voice_clone_max_file_size: int = 20 * 1024 * 1024

    # S3/AWS configuration (for voice samples)
    aws_access_key_id: str = ""
    aws_secret_access_key: str = ""
    s3_bucket: str = ""
    s3_region: str = "us-east-1"
    s3_voice_prefix: str = "voices/"

    # Redis cache
    redis_voice_cache_ttl: int = 30 * 60  # 30 minutes

    # Real Email Integration (IMAP / SMTP)
    email_imap_host: str = "imap.gmail.com"
    email_imap_port: int = 993
    email_smtp_host: str = "smtp.gmail.com"
    email_smtp_port: int = 465
    email_user: str = ""
    email_password: str = ""

    # Transactional email (account emails like password reset).
    # Brevo's HTTP API is preferred because hosts like Render's free tier block
    # outbound SMTP ports; the API uses HTTPS (443) which is always allowed.
    brevo_api_key: str = ""
    email_from: str = ""  # defaults to email_user when empty
    email_from_name: str = "Raghvi"

    # Google OAuth 2.0 (1-Click Gmail Sync)
    google_oauth_client_id: str = ""
    google_oauth_client_secret: str = ""
    google_oauth_redirect_uri: str = (
        "http://localhost:8000/connected-accounts/oauth/google/callback"
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Get cached settings instance.

    Cache is created once per app startup.
    To reload settings (e.g., in tests), call get_settings.cache_clear()
    """
    return Settings()
