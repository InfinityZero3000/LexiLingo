"""
Application configuration

Using Pydantic settings for type-safe configuration
"""

import json
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

from dotenv import load_dotenv
from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

# Get project root directory and load environment files explicitly.
# Always load .env first, then override with .env.production in production mode.
PROJECT_ROOT = Path(__file__).parent.parent.parent
load_dotenv(PROJECT_ROOT / ".env")
if os.getenv("APP_ENV", "").lower() == "production":
    # Do not use override=True here because it overwrites real container environment variables!
    load_dotenv(PROJECT_ROOT / ".env.production", override=False)

# Empty or exactly MAJOR.MINOR.PATCH.
AppVersionStr = Annotated[str, Field(pattern=r"^(\d+\.\d+\.\d+)?$")]


class Settings(BaseSettings):
    """Application settings."""

    RECSYS_ROLLOUT_PERCENT: int = Field(default=0, ge=0, le=100)

    # Application
    APP_NAME: str = "LexiLingo Backend Service"
    APP_VERSION: str = "1.18.4"
    APP_ENV: str = "development"
    API_V1_PREFIX: str = "/api/v1"
    DEBUG: bool = False
    PORT: int = 8000

    # A campaign is a fixed enrollment cohort; existing participants keep their
    # seven-day follow-up when recruitment closes. No dates means closed in prod.
    LEARNING_EVAL_CAMPAIGN_ID: str = ""
    LEARNING_EVAL_REMINDERS_ENABLED: bool = False
    LEARNING_EVAL_ENROLLMENT_OPENS_AT: datetime | None = None
    LEARNING_EVAL_ENROLLMENT_CLOSES_AT: datetime | None = None

    @field_validator(
        "LEARNING_EVAL_ENROLLMENT_OPENS_AT",
        "LEARNING_EVAL_ENROLLMENT_CLOSES_AT",
        "LEARNER_STATE_INTERNAL_TOKEN_PREVIOUS_EXPIRES_AT",
        mode="before",
    )
    @classmethod
    def empty_optional_datetime(cls, value):
        return None if value == "" else value

    @model_validator(mode="after")
    def validate_learning_campaign(self):
        start, end = self.LEARNING_EVAL_ENROLLMENT_OPENS_AT, self.LEARNING_EVAL_ENROLLMENT_CLOSES_AT
        if bool(start) != bool(end):
            raise ValueError("Both learning-eval enrollment dates are required")
        if start is not None and end is not None:
            if start.utcoffset() is None or end.utcoffset() is None:
                raise ValueError("Learning-eval enrollment dates must include a timezone")
            if end <= start or not self.LEARNING_EVAL_CAMPAIGN_ID.strip():
                raise ValueError("Learning-eval campaign needs an ID and closes after it opens")
        return self

    @field_validator("DEBUG", mode="before")
    @classmethod
    def parse_debug_flag(cls, value):
        """Accept Flutter-style build mode strings used by local env files."""
        if isinstance(value, str):
            normalized = value.strip().lower()
            if normalized == "release":
                return False
            if normalized == "debug":
                return True
        return value

    @field_validator("LEARNER_STATE_INTERNAL_TOKEN_PREVIOUS_EXPIRES_AT")
    @classmethod
    def validate_previous_token_expiry(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("previous learner-state token expiry must include a timezone")
        return value.astimezone(UTC)

    @field_validator("LEARNER_STATE_MAX_BODY_BYTES")
    @classmethod
    def validate_learner_state_body_limit(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("LEARNER_STATE_MAX_BODY_BYTES must be positive")
        return value

    # Database
    DATABASE_URL: str
    DB_ECHO: bool = False
    REDIS_SOCKET_TIMEOUT: float = 1.0
    DB_POOL_SIZE: int = 15
    DB_MAX_OVERFLOW: int = 5

    @property
    def async_database_url(self) -> str:
        """
        Return an async-compatible DATABASE_URL.

        Render/Supabase/Heroku often provide ``postgres://`` or
        ``postgresql://`` URLs.  SQLAlchemy async requires the
        ``postgresql+asyncpg://`` scheme.  This property normalises that so
        env-vars from hosting providers work without manual editing.
        """
        url = self.DATABASE_URL
        if url.startswith("postgres://"):
            url = url.replace("postgres://", "postgresql+asyncpg://", 1)
        elif url.startswith("postgresql://") and "+asyncpg" not in url:
            url = url.replace("postgresql://", "postgresql+asyncpg://", 1)
        return url

    # Request limits
    MAX_REQUEST_BODY_BYTES: int = 10 * 1024 * 1024  # 10 MB

    @property
    def effective_pool_size(self) -> int:
        """Per-worker pool; UVICORN_WORKERS x (pool + overflow) must stay below postgres max_connections (100)."""
        return self.DB_POOL_SIZE

    @property
    def effective_max_overflow(self) -> int:
        """Return larger overflow in production."""
        return self.DB_MAX_OVERFLOW

    # Security
    SECRET_KEY: str
    ALGORITHM: str = "HS256"
    JWT_ISSUER: str = "lexilingo-backend"
    JWT_AUDIENCE: str = "lexilingo-services"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    # Idle lifetime: every refresh rotates the token and restarts the clock, so a learner who
    # opens the app at least once in this window never signs in again. 7 days signed out
    # everyone who took a week off; mobile apps keep people signed in for months.
    REFRESH_TOKEN_EXPIRE_DAYS: int = 90
    # Accounts that can change other people's data (admin, super_admin) get a shorter idle
    # window. The admin web keeps its token in localStorage, and a dormant admin session is
    # worth far more to an attacker than a dormant learner's. Never longer than the setting above.
    REFRESH_TOKEN_EXPIRE_DAYS_PRIVILEGED: int = Field(default=7, ge=1)
    REFRESH_REUSE_GRACE_SECONDS: int = 30

    # CORS
    # ENABLE_APP_CORS: explicit override (takes priority over GATEWAY_HANDLES_CORS).
    # GATEWAY_HANDLES_CORS: set true only when an Nginx/Kong gateway sits in front
    #   and emits CORS headers via proxy_hide_header + add_header. The gateway's
    #   proxy_hide_header strips backend CORS headers, preventing duplicates.
    #   Default false (safe for direct Render/PaaS deployments without a gateway).
    ENABLE_APP_CORS: bool | None = None
    GATEWAY_HANDLES_CORS: bool = False
    ALLOWED_ORIGINS: str = (
        "https://lexilingo.me,https://www.lexilingo.me,https://admin.lexilingo.me"
    )
    # The only origins allowed to hold an admin session cookie. Local hosts also pass outside production.
    ADMIN_WEB_ORIGINS: str = "https://admin.lexilingo.me"
    # Password and emailed-code sign-in to the admin panel. The admin web signs in with Google,
    # so these stay off unless an operator needs them.
    ADMIN_CODE_LOGIN_ENABLED: bool = False
    CORS_ALLOW_ORIGIN_REGEX: str = r"https://(www\.|admin\.)?lexilingo\.me"
    ALLOWED_HOSTS: Annotated[list[str], NoDecode] = [
        "api.lexilingo.me",
        "*.lexilingo.me",
        "lexilingo-backend.onrender.com",
    ]

    @field_validator("ALLOWED_HOSTS", mode="before")
    @classmethod
    def parse_allowed_hosts(cls, value):
        """Accept either JSON/list values or a comma-separated env var."""
        if isinstance(value, str):
            if value.lstrip().startswith("["):
                return json.loads(value)
            return [host.strip() for host in value.split(",") if host.strip()]
        return value

    @property
    def admin_web_origins(self) -> list[str]:
        return [o.strip().rstrip("/") for o in self.ADMIN_WEB_ORIGINS.split(",") if o.strip()]

    @property
    def cors_origins(self) -> list[str]:
        """Parse ALLOWED_ORIGINS string to list"""
        return [origin.strip() for origin in self.ALLOWED_ORIGINS.split(",") if origin.strip()]

    @model_validator(mode="after")
    def validate_production_security(self):
        """Fail fast on unsafe production security settings."""
        if not self.is_production:
            return self

        if self.DEBUG:
            raise ValueError("DEBUG must be false when APP_ENV=production")

        if self.PREMIUM_FORCE_ENABLED:
            raise ValueError("PREMIUM_FORCE_ENABLED must be false when APP_ENV=production")

        if self.SECRET_KEY.strip().lower().startswith(("your-secret", "change_me", "replace_")):
            raise ValueError("SECRET_KEY must be a real secret when APP_ENV=production")

        if self.enable_app_cors:
            origins = self.cors_origins
            local_origins = [
                origin for origin in origins if "localhost" in origin or "127.0.0.1" in origin
            ]
            if "*" in origins:
                raise ValueError(
                    "Wildcard CORS origins are not allowed with credentials in production"
                )
            if local_origins:
                raise ValueError("Localhost CORS origins are not allowed when APP_ENV=production")
            # CORS_ALLOW_ORIGIN_REGEX is a regex pattern, so literal dots are
            # usually escaped ("devtunnels\.ms") — strip backslashes before
            # substring-matching or this check silently never fires.
            unescaped_regex = self.CORS_ALLOW_ORIGIN_REGEX.replace("\\", "")
            if "devtunnels.ms" in unescaped_regex or "github.dev" in unescaped_regex:
                raise ValueError("Broad development tunnel CORS regex is not allowed in production")
            if re.search(r"[*+]\)?\.?(vercel|netlify)\.app", unescaped_regex):
                raise ValueError(
                    "CORS regex must not allow every *.vercel.app / *.netlify.app site: "
                    "anyone can host a page there and call the API with credentials. "
                    "List the exact origin in ALLOWED_ORIGINS instead."
                )

        if self.CONTENT_AGENT_ENABLED and not self.CONTENT_AGENT_SERVICE_TOKEN.strip():
            raise ValueError(
                "CONTENT_AGENT_SERVICE_TOKEN is required when the content agent is enabled"
            )

        if not (self.GOOGLE_CLIENT_ID or "").strip():
            raise ValueError(
                "GOOGLE_CLIENT_ID must be set when APP_ENV=production — without it, "
                "Google login falls back to verifying tokens with no audience "
                "restriction, accepting a token issued for any Google app."
            )
        if not (self.GOOGLE_ADMIN_CLIENT_ID or "").strip():
            raise ValueError(
                "GOOGLE_ADMIN_CLIENT_ID must be set when APP_ENV=production "
                "(required for admin OAuth audience verification)"
            )

        if self.LEARNER_STATE_ENABLED and not self.LEARNER_STATE_INTERNAL_TOKEN.strip():
            raise ValueError(
                "LEARNER_STATE_INTERNAL_TOKEN is required when learner state is enabled"
            )
        if self.LEARNER_STATE_ENABLED:
            if len(self.LEARNER_STATE_INTERNAL_TOKEN) < 32:
                raise ValueError("LEARNER_STATE_INTERNAL_TOKEN must be at least 32 characters")
            if not self.LEARNER_STATE_INTERNAL_AUDIENCE.strip():
                raise ValueError("LEARNER_STATE_INTERNAL_AUDIENCE must not be empty")
            previous = self.LEARNER_STATE_INTERNAL_TOKEN_PREVIOUS
            if previous:
                if previous == self.LEARNER_STATE_INTERNAL_TOKEN:
                    raise ValueError("current and previous learner-state tokens must differ")
                if self.LEARNER_STATE_INTERNAL_TOKEN_PREVIOUS_EXPIRES_AT is None:
                    raise ValueError("previous learner-state token requires an expiry")

        if self.FIREBASE_CREDENTIALS_FILE:
            resolved = (PROJECT_ROOT / self.FIREBASE_CREDENTIALS_FILE).resolve()
            if PROJECT_ROOT.resolve() in resolved.parents or resolved == PROJECT_ROOT.resolve():
                raise ValueError(
                    "FIREBASE_CREDENTIALS_FILE must not point inside the project source "
                    "tree in production — use a runtime secret mount and an absolute path "
                    "outside the repo (e.g. /run/secrets/firebase.json)"
                )

        return self

    # Logging
    LOG_LEVEL: str = "INFO"

    # Error Tracking
    SENTRY_DSN: str | None = None

    # Email (SMTP)
    SMTP_HOST: str | None = None
    SMTP_PORT: int = 587
    SMTP_USERNAME: str | None = None
    SMTP_PASSWORD: str | None = None
    SMTP_USE_TLS: bool = True
    SMTP_USE_SSL: bool = False
    SMTP_TIMEOUT: int = 10
    EMAIL_FROM: str = "noreply@lexilingo.me"
    EMAIL_FROM_NAME: str = "LexiLingo"
    # Where replies go; leave empty to let replies hit EMAIL_FROM.
    EMAIL_REPLY_TO: str | None = None
    EMAIL_ASSET_BASE_URL: str = "https://api.lexilingo.me/email-assets"
    PASSWORD_RESET_URL_BASE: str = "https://www.lexilingo.me/#/reset-password"
    PASSWORD_RESET_URL_BASE_PRODUCTION: str | None = None
    EMAIL_VERIFICATION_URL_BASE: str = "https://www.lexilingo.me/#/verify-email"
    EMAIL_VERIFICATION_URL_BASE_PRODUCTION: str | None = None
    EMAIL_VERIFICATION_TTL_DAYS: int = 7

    # Dev/test only: treat every user as premium. Rejected when APP_ENV=production.
    PREMIUM_FORCE_ENABLED: bool = False

    # AI Service (optional)
    AI_SERVICE_URL: str = "https://api.lexilingo.me/api/v1"
    AI_AUDIT_INGEST_SECRET: str = ""
    LEARNER_STATE_ENABLED: bool = False
    # off | shadow | feedback. Shadow stores the ai-service rubric grade of written lesson answers; feedback also
    # shows the learner quotes and bands (never a score). Nothing scores from it. An unknown value means off.
    LESSON_PRODUCTIVE_GRADING_MODE: str = "off"
    # Shadow gradings per UTC day; the rest are skipped so shadow cannot starve chat of Groq quota.
    LESSON_PRODUCTIVE_GRADING_DAILY_CAP: int = 300
    # Per-learner cap on server-synthesised exercise/game audio; off until abuse shows up.
    TTS_RATE_LIMIT_ENABLED: bool = False
    TTS_RATE_LIMIT_PER_MINUTE: int = 30
    # Tapped-word lookups that miss the cache, so each one costs an LLM call from the quota chat uses.
    # About 200 tokens each: the day's total has to stay well under one Groq org's 200k tokens a day.
    TRANSLATE_LOOKUPS_PER_HOUR_PER_IP: int = 60
    TRANSLATE_LOOKUPS_PER_DAY_PER_IP: int = 150
    TRANSLATE_LOOKUPS_PER_DAY: int = 500
    LEARNER_STATE_INTERNAL_TOKEN: str = ""
    LEARNER_STATE_INTERNAL_TOKEN_PREVIOUS: str = ""
    LEARNER_STATE_INTERNAL_TOKEN_PREVIOUS_EXPIRES_AT: datetime | None = None
    LEARNER_STATE_INTERNAL_AUDIENCE: str = "lexilingo-backend"
    LEARNER_STATE_MAX_BODY_BYTES: int = 512 * 1024
    LEARNER_STATE_OUTBOX_BATCH_SIZE: int = 100
    LEARNER_STATE_OUTBOX_POLL_MS: int = 100
    # Only chat observations and retries reach the outbox (graded evidence applies inline), and one
    # process polls it (OutboxLeader), so a 5 s idle ceiling costs nothing a learner can see.
    LEARNER_STATE_OUTBOX_IDLE_MAX_MS: int = 5000
    LEARNER_STATE_OUTBOX_LEASE_SECONDS: int = 30
    LEARNER_STATE_OUTBOX_MAX_ATTEMPTS: int = 10
    LEARNER_STATE_STATEMENT_TIMEOUT_MS: int = 100
    CONTENT_AGENT_ENABLED: bool = False
    CONTENT_AGENT_SERVICE_TOKEN: str = ""
    CONTENT_AGENT_UPLOAD_TTL_DAYS: int = 7
    CONTENT_AGENT_AI_TIMEOUT_SECONDS: float = 120.0
    # One lesson: word entries, the lesson itself, the blind check, and rate-limit waits.
    CONTENT_AGENT_GENERATE_TIMEOUT_SECONDS: float = 300.0
    CONTENT_AGENT_MAX_ACTIVE_JOBS_PER_ADMIN: int = 5

    # Ranking / Gamification Agent
    RANKING_AGENT_ENABLED: bool = True
    RANKING_AGENT_MAX_ACTIVE_JOBS_PER_ADMIN: int = 3
    RANKING_AGENT_AI_INSIGHTS_TIMEOUT_SECONDS: float = 30.0

    # `false` in the env file (and a worker recreate) stops deletion: the task then only counts.
    RETENTION_DELETE_ENABLED: bool = True

    # Notification Campaign Agent
    # Sends the tasks in celery_app.LONG_TASKS to the `long` queue. Turn on only while
    # backend-long-worker runs: nobody else reads that queue.
    CELERY_LONG_QUEUE_ENABLED: bool = False
    NOTIFICATION_CAMPAIGN_ENABLED: bool = True
    NOTIFICATION_CAMPAIGN_MAX_ACTIVE_JOBS_PER_ADMIN: int = 3
    NOTIFICATION_CAMPAIGN_AI_TIMEOUT_SECONDS: float = 30.0

    # Google OAuth
    GOOGLE_CLIENT_ID: str | None = None
    GOOGLE_ADMIN_CLIENT_ID: str | None = None
    ADMIN_EMAIL_WHITELIST: str = ""
    SUPER_ADMIN_EMAIL_WHITELIST: str = ""

    # Sign in with Apple: identity tokens are verified against Apple's JWKS. CLIENT_IDS is the
    # accepted `aud` list (iOS bundle id, web Service ID); unset means Apple sign-in answers 503.
    # TEAM_ID / KEY_ID are only for the authorization-code exchange, which is not implemented.
    APPLE_CLIENT_IDS: str = ""
    APPLE_TEAM_ID: str | None = None
    APPLE_KEY_ID: str | None = None

    @property
    def apple_client_ids(self) -> list[str]:
        return [item.strip() for item in self.APPLE_CLIENT_IDS.split(",") if item.strip()]

    # RevenueCat (server-side entitlement verification)
    REVENUECAT_SECRET_API_KEY: str | None = None
    REVENUECAT_TIMEOUT_SECONDS: float = 5.0
    # The exact Authorization header value set on the RevenueCat webhook. Unset: the
    # webhook refuses every call (503 revenuecat_not_configured).
    REVENUECAT_WEBHOOK_SECRET: str | None = None
    # Sandbox purchases (store review, TestFlight) grant premium. Set false once real
    # products are live if sandbox events must not reach production users.
    REVENUECAT_ACCEPT_SANDBOX: bool = True

    @staticmethod
    def _parse_email_list(raw_value: str) -> list[str]:
        """Normalize a comma-separated email allowlist."""
        return [email.strip().lower() for email in raw_value.split(",") if email.strip()]

    @property
    def admin_email_whitelist(self) -> list[str]:
        """Emails allowed to access the admin application."""
        return self._parse_email_list(self.ADMIN_EMAIL_WHITELIST)

    @property
    def super_admin_email_whitelist(self) -> list[str]:
        """Emails that should receive super_admin on first Google login."""
        return self._parse_email_list(self.SUPER_ADMIN_EMAIL_WHITELIST)

    def get_admin_role_for_email(self, email: str | None) -> str | None:
        """Return the allowlisted admin role for an email, if any."""
        if not email:
            return None

        normalized_email = email.strip().lower()
        if normalized_email in self.super_admin_email_whitelist:
            return "super_admin"
        if normalized_email in self.admin_email_whitelist:
            return "admin"
        return None

    # Firebase (optional, for ID token verification from Flutter app)
    FIREBASE_PROJECT_ID: str | None = None
    # Option 1: Paste JSON directly (escape quotes/newlines)
    FIREBASE_CREDENTIALS_JSON: str | None = None
    # Option 2: Path to service account JSON file (recommended)
    FIREBASE_CREDENTIALS_FILE: str | None = None

    # Redis
    REDIS_URL: str = "redis://localhost:6379/0"
    REDIS_PASSWORD: str | None = None
    # Trusted reverse-proxy IPs (comma-separated) allowed to set X-Forwarded-For.
    # Set to your load balancer IP(s) in production; leave empty for dev/direct deployments.
    TRUSTED_PROXIES: str = ""
    RATE_LIMIT_PER_MINUTE: int = 600
    RATE_LIMIT_PER_HOUR: int = 20000
    RATE_LIMIT_ALLOWLIST: str = ""

    # Groq (vocabulary auto-translation; comma-separated pool like ai-service)
    GROQ_API_KEYS: str | None = None
    GROQ_API_KEY: str | None = None
    VOCAB_AUDIO_ENABLED: bool = False
    VOCAB_AUTO_TRANSLATE_ENABLED: bool = True
    # The worker runs concurrency=1 and also sends reminders; keep a sweep to ~1-2 min.
    VOCAB_ENRICH_SWEEP_BATCH: int = 10
    VOCAB_ENRICH_DELAY_SECONDS: float = 6.0
    # Private reference corpus export; empty disables the daily export task.
    REFERENCE_CORPUS_DIR: str = ""

    # Reminder scheduler (disabled by default for safe rollout)
    REMINDERS_ENABLED: bool = False
    REMINDER_DRY_RUN: bool = True
    REMINDER_SCAN_BATCH_SIZE: int = 250
    REMINDER_SCAN_INTERVAL_SECONDS: int = 300
    REMINDER_MAX_LATENESS_MINUTES: int = 180
    REMINDER_DEFAULT_TIMEZONE: str = "Asia/Ho_Chi_Minh"
    # The zone of a learner who never sent one (users.timezone NULL); see app/core/learner_time.py.
    # Never change it after CUTOVER: every such learner's day would jump with no rule keeping it
    # monotonic. Move learners with set_learner_timezone instead. Setting it to UTC is a kill
    # switch only before CUTOVER.
    LEARNER_DEFAULT_TIMEZONE: str = "Asia/Ho_Chi_Minh"

    # Comma-separated default recipients of error reports; the admin setting overrides it.
    OPS_ERROR_REPORT_RECIPIENTS: str = "support@lexilingo.me"

    # The sign-up page advertises learner counts only above this floor.
    PUBLIC_STATS_MIN_LEARNERS: int = 1000
    PUBLIC_STATS_CACHE_SECONDS: int = 600

    # Activation / streak-at-risk / weekly-summary mail. Off: the tasks run and
    # log how many they would have sent, and send nothing.
    NURTURE_EMAILS_ENABLED: bool = False
    NURTURE_START_ROUTE: str = "/courses"
    NURTURE_STREAK_LOCAL_HOUR: int = 20
    WORD_OF_DAY_LOCAL_HOUR: int = 8
    NURTURE_WEEKLY_LOCAL_HOUR: int = 18
    NURTURE_MAX_PER_RUN: int = 200
    # Resend's free tier is 100 a day and shares it with verification and
    # password-reset mail, so nurture may use only part of it.
    NURTURE_DAILY_BUDGET: int = 60
    # Resend allows 2 requests a second by default.
    NURTURE_SEND_DELAY_SECONDS: float = 0.6

    # Event Worker — drains the content_interaction Redis Stream and
    # recomputes recommender insights off the request path.
    EVENT_WORKER_DRAIN_INTERVAL_SECONDS: int = 10
    EVENT_WORKER_DRAIN_BATCH_SIZE: int = 500
    REMINDER_REVIEW_ROUTE: str = "/vocabulary/review"

    # Most gems one admin gift (or one manual wallet adjustment) may move.
    ADMIN_GIFT_MAX_GEMS: int = 1_000_000
    SUPER_ADMIN_GIFT_MAX_GEMS: int = 1_000_000
    # Gems one admin may hand out per UTC day (gifts plus manual adjustments).
    ADMIN_GIFT_DAILY_BUDGET_GEMS: int = 1_000_000
    SUPER_ADMIN_GIFT_DAILY_BUDGET_GEMS: int = 1_000_000
    ADMIN_GIFT_MAX_ITEM_QTY: int = 100
    # Where scripts/backup-prod.sh and verify-backup.sh leave their status files (mounted read-only).
    BACKUP_STATE_DIR: str = "/var/lib/lexilingo"
    # Host of links a learner follows (referral, emails). www, not the apex: Vercel redirects the
    # apex to www, and App Links / Universal Links fail verification behind a redirect.
    APP_PUBLIC_URL: str = "https://www.lexilingo.me"
    # Oldest app version allowed to run, per platform ("1.19.0"). Empty blocks nobody. Installed builds
    # below it show only an update screen, so raise it after that version is live in the store.
    APP_MIN_VERSION_IOS: AppVersionStr = ""
    APP_MIN_VERSION_ANDROID: AppVersionStr = ""
    APP_LATEST_VERSION_IOS: AppVersionStr = ""
    APP_LATEST_VERSION_ANDROID: AppVersionStr = ""
    # Where the update button goes; empty hides it.
    APP_STORE_URL_IOS: str = ""
    APP_STORE_URL_ANDROID: str = "https://play.google.com/store/apps/details?id=com.lexilingo.lexilingo_app"
    # Origin of this API as a mail client reaches it; the one-click unsubscribe link is built on it.
    API_PUBLIC_URL: str = "https://api.lexilingo.me"
    # Signs unsubscribe links. Empty derives a key from SECRET_KEY; changing it revokes every link already sent.
    EMAIL_UNSUBSCRIBE_SECRET: str = ""
    # Origin that serves /media (e.g. https://api.lexilingo.me); empty falls back to the request's own origin.
    MEDIA_PUBLIC_BASE_URL: str = ""

    # Deep-link / Universal Links
    # SHA-256 fingerprint of the Android signing certificate (colon-separated hex).
    # Debug key is pre-filled; replace with release key in production .env.
    ANDROID_SHA256_FINGERPRINT: str = "A4:B6:A1:51:F6:7E:AA:A0:61:0C:BC:51:55:43:E6:AA:45:4B:58:9D:73:77:CF:02:75:F2:25:F7:99:1B:B1:89"
    IOS_TEAM_ID: str = "LN798L6Y6X"
    IOS_BUNDLE_ID: str = "com.lexilingo.lexilingoApp"

    # Celery. Falls back to REDIS_URL when unset.
    CELERY_BROKER_URL: str | None = None
    CELERY_RESULT_BACKEND: str | None = None

    @property
    def effective_celery_broker_url(self) -> str:
        return self.CELERY_BROKER_URL or self.REDIS_URL

    @property
    def effective_celery_result_backend(self) -> str:
        return self.CELERY_RESULT_BACKEND or self.REDIS_URL

    # ── External API Keys (Phase 0+ Content Features) ──
    YOUTUBE_API_KEY: str | None = None  # YouTube Data API v3
    YOUTUBE_TRANSCRIPT_PROXY_URL: str | None = None
    NEWSAPI_KEY: str | None = None  # NewsAPI.org
    NEWSDATA_KEY: str | None = None  # NewsData.io (fallback)
    PODCASTINDEX_KEY: str | None = None  # PodcastIndex.org
    PODCASTINDEX_SECRET: str | None = None  # PodcastIndex.org secret
    DICTIONARY_API_BASE_URL: str = "https://api.dictionaryapi.dev/api/v2/entries/en"

    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"), case_sensitive=True, extra="ignore"
    )

    @property
    def is_development(self) -> bool:
        """Check if running in development mode."""
        return self.APP_ENV == "development"

    @property
    def is_production(self) -> bool:
        """Check if running in production mode."""
        return self.APP_ENV == "production"

    @property
    def enable_app_cors(self) -> bool:
        """Whether backend should emit CORS headers directly.

        Default: on (safe for direct PaaS deployments).
        Set GATEWAY_HANDLES_CORS=true to disable when an Nginx/Kong gateway
        handles CORS via proxy_hide_header, preventing duplicate headers.
        """
        if self.ENABLE_APP_CORS is not None:
            return self.ENABLE_APP_CORS
        return not self.GATEWAY_HANDLES_CORS

    @property
    def effective_password_reset_url_base(self) -> str:
        """Return reset URL base according to current environment."""
        if self.is_production and self.PASSWORD_RESET_URL_BASE_PRODUCTION:
            return self.PASSWORD_RESET_URL_BASE_PRODUCTION
        return self.PASSWORD_RESET_URL_BASE

    @property
    def effective_email_verification_url_base(self) -> str:
        """Return email verification URL base according to current environment."""
        if self.is_production and self.EMAIL_VERIFICATION_URL_BASE_PRODUCTION:
            return self.EMAIL_VERIFICATION_URL_BASE_PRODUCTION
        return self.EMAIL_VERIFICATION_URL_BASE


# Global settings instance
settings = Settings()  # pyright: ignore[reportCallIssue]
