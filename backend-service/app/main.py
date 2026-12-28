"""
LexiLingo Backend App
FastAPI application for user management, courses, and progress tracking

Architecture: Clean Architecture
- Models: SQLAlchemy (PostgreSQL)
- Schemas: Pydantic validation
- Routes: API endpoints
- Services: Business logic
- Middleware: Rate limiting, error handling, request logging
"""

import asyncio
import logging
import sentry_sdk
from sentry_sdk.integrations.fastapi import FastApiIntegration
from sentry_sdk.integrations.sqlalchemy import SqlalchemyIntegration
from contextlib import asynccontextmanager, suppress
from fastapi import FastAPI
from app.core.cors import HttpsOnlyCORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.core.config import settings
from app.core.cache import sweep_fallback_caches
from app.core.database import init_db, close_db
from app.core.redis import RedisClient
from app.core.logging_config import RedactSecretsLogFilter, RequestIDLogFilter
from app.core.middleware import (
    RateLimitMiddleware,
    RequestLoggingMiddleware,
    RequestIDMiddleware,
    PrivateNetworkAccessMiddleware,
    SecurityHeadersMiddleware,
    ForwardedProtoMiddleware,
    RequestBodyLimitMiddleware,
)
from app.core.exceptions import (
    http_exception_handler,
    validation_exception_handler,
    unhandled_exception_handler
)
from fastapi.exceptions import RequestValidationError
from fastapi import Depends, HTTPException
from app.routes import (
    health_router,
    auth_router,
    users_router,
    courses_router,
    integrations_router,
    progress_router,
    vocabulary_router,
    gamification_router,
)
from app.routes.learning import router as learning_router
from app.routes.learning_roadmap import router as learning_roadmap_router
from app.routes.admin_courses import router as admin_courses_router
from app.routes.admin_course_import import router as admin_course_import_router
from app.routes.admin_grammar import router as admin_grammar_router
from app.routes.admin_questions import router as admin_questions_router
from app.routes.admin_uploads import router as admin_uploads_router
from app.routes.admin_vocabulary import router as admin_vocabulary_router
from app.routes.admin_course_quality import router as admin_course_quality_router
from app.routes.admin_content_evidence import router as admin_content_evidence_router
from app.routes.admin_kg_prerequisites import router as admin_kg_prerequisites_router
from app.routes.admin_productive_labels import router as admin_productive_labels_router
from app.routes.internal_kg import router as internal_kg_router
from app.routes.admin_ielts import MAX_AUDIO_REQUEST_BYTES, router as admin_ielts_router
from app.routes.ielts import router as ielts_router
from app.routes.admin_gamification import router as admin_gamification_router
from app.routes.admin_system import router as admin_system_router
from app.routes.admin_ops import router as admin_ops_router
from app.routes.admin_ops_errors import router as admin_ops_errors_router
from app.routes.internal_ops import router as internal_ops_router
from app.routes.admin_user_support import router as admin_user_support_router
from app.routes.admin_gem_ledger import router as admin_gem_ledger_router
from app.routes.admin_partner_keys import router as admin_partner_keys_router
from app.routes.content_agent import router as content_agent_router
from app.routes.notification_campaign import router as notification_campaign_router
from app.routes.ranking_agent import router as ranking_agent_router
from app.routes.devices import router as devices_router
from app.routes.challenges import router as challenges_router
from app.routes.course_categories import router as course_categories_router
from app.routes.banners import router as banners_router
from app.routes.internal_entitlements import router as internal_entitlements_router
from app.routes.proficiency import router as proficiency_router
from app.routes.level_exam import router as level_exam_router
from app.routes.learning_eval import admin_router as learning_eval_admin_router
from app.routes.learning_eval import router as learning_eval_router
from app.routes.entitlements import router as entitlements_router
from app.routes.rbac import router as rbac_router
from app.routes.admin_ai_proxy import router as admin_ai_proxy_router
from app.routes.analytics import router as analytics_router
from app.routes.user_management import router as user_management_router
from app.routes.youtube import router as youtube_router
from app.routes.news import router as news_router
from app.routes.podcasts import router as podcasts_router
from app.routes.game_sessions import router as game_sessions_router
from app.routes.games import router as games_router
from app.routes.xp import router as xp_router
from app.routes.books import router as books_router
from app.routes.content_quiz import router as content_quiz_router
from app.routes.ai_audit import router as ai_audit_router
from app.routes.monitoring import router as monitoring_router
from app.routes.notifications import router as notifications_router
from app.routes.reminders import router as reminders_router
from app.routes.email_unsubscribe import router as email_unsubscribe_router
from app.routes.referral import router as referral_router
from app.routes.app_version import router as app_version_router
from app.routes.public_stats import router as public_stats_router
from app.routes.learner_card import router as learner_card_router
from app.routes.learner_state import router as learner_state_router
from app.routes.concepts import router as concepts_router
from app.core.admin_audit_middleware import AdminAuditMiddleware
from app.routes.ai_reports import router as ai_reports_router
from app.routes.grammar import router as grammar_router
from app.routes.mistakes import router as mistakes_router
from app.routes.well_known import router as well_known_router
from app.routes.product_events import router as product_events_router
from app.routes.recommendations import router as recommendations_router
from app.core.partner_auth import require_partner_api_key
from app.clients.ai_service_client import AIServiceClient

# Setup logging
logging.basicConfig(
    level=getattr(logging, settings.LOG_LEVEL),
    format='%(asctime)s - %(name)s - %(levelname)s - [%(request_id)s] - %(message)s'
)
_root_logger = logging.getLogger()
_root_logger.addFilter(RequestIDLogFilter())
_root_logger.addFilter(RedactSecretsLogFilter())
for _handler in _root_logger.handlers:
    _handler.addFilter(RequestIDLogFilter())
    _handler.addFilter(RedactSecretsLogFilter())
logger = logging.getLogger(__name__)

# Sentry — only active when DSN is configured
if settings.SENTRY_DSN:
    sentry_sdk.init(
        dsn=settings.SENTRY_DSN,
        environment=settings.APP_ENV,
        integrations=[FastApiIntegration(), SqlalchemyIntegration()],
        traces_sample_rate=0.2,
        send_default_pii=False,
    )
    logger.info("Sentry error tracking enabled")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Lifespan context manager for startup/shutdown events."""
    # Startup
    logger.info(f"Starting {settings.APP_NAME}...")
    logger.info(f"Environment: {settings.APP_ENV}")
    logger.info(f"Debug mode: {settings.DEBUG}")
    from app.core.learner_time import log_cutover

    log_cutover()
    
    # Initialize database (for development)
    # In production, use Alembic migrations
    if settings.is_development:
        try:
            await init_db()
            logger.info("Database initialized")
        except Exception as e:
            logger.error(f"Failed to initialize database: {e}")
    else:
        # Production migrations are handled by scripts/entrypoint.sh before Uvicorn starts.
        # Running Alembic from inside an active event loop can emit noisy coroutine warnings.
        logger.info("Skipping runtime Alembic check; migrations are managed by entrypoint")
    
    try:
        from app.core.database import engine as db_engine
        from app.services.schema_drift import check_schema_drift

        drift = await check_schema_drift(db_engine)
        for issue in drift["issues"]:
            logger.warning("Schema drift: %(kind)s %(table)s %(detail)s", issue)
    except Exception as e:
        logger.warning(f"Schema drift check could not run: {e}")

    # Initialize Redis (rate limiting, token blacklist, caching)
    try:
        await RedisClient.connect()
    except Exception as e:
        logger.warning(f"Redis unavailable — rate limiting will use in-memory fallback: {e}")

    if settings.LEARNER_STATE_ENABLED:
        from app.services.learner_state_outbox import (
            start_learner_state_outbox_worker,
        )

        start_learner_state_outbox_worker()

    # Pre-warm the OpenAPI schema cache so the first request to
    # /integrations/openapi.json doesn't trigger a concurrent rebuild.
    try:
        app.openapi()
        logger.info("OpenAPI schema cache pre-warmed")
    except Exception as e:  # pragma: no cover
        logger.warning(f"Could not pre-warm OpenAPI schema: {e}")

    AIServiceClient.start()
    cache_sweeper = asyncio.create_task(sweep_fallback_caches())
    try:
        yield
    finally:
        # Shutdown
        logger.info("Shutting down...")
        cache_sweeper.cancel()
        with suppress(asyncio.CancelledError):
            await cache_sweeper
        if settings.LEARNER_STATE_ENABLED:
            from app.services.learner_state_outbox import stop_learner_state_outbox_worker

            await stop_learner_state_outbox_worker()
        await AIServiceClient.close()
        await RedisClient.close()
        await close_db()
        logger.info("Shutdown complete")


# Create FastAPI app
app = FastAPI(
    title=settings.APP_NAME,
    description="""
    ## LexiLingo Backend Service
    
    RESTful API service for user management, courses, vocabulary, and progress tracking.
    
    ### Features:
    * **Authentication**: JWT-based auth with register/login
    * **User Management**: Profile management and preferences
    * **Courses**: Course catalog and lessons
    * **Progress Tracking**: User learning progress and streaks
    * **Vocabulary**: Personal vocabulary library
    
    ### Architecture:
    * **Database**: PostgreSQL with SQLAlchemy ORM
    * **Auth**: JWT tokens with bcrypt password hashing
    * **API**: RESTful endpoints with OpenAPI docs
    
    ### Related Services:
    * **AI Service**: Handles AI chat, pronunciation analysis (separate service)
    
    ### Documentation:
    * **Swagger UI**: `/docs` (you are here)
    * **ReDoc**: `/redoc`
    """,
    version=settings.APP_VERSION,
    docs_url=None if settings.is_production else "/docs",
    redoc_url=None if settings.is_production else "/redoc",
    openapi_url=None if settings.is_production else "/openapi.json",
    lifespan=lifespan,
    swagger_ui_parameters={
        "defaultModelsExpandDepth": -1,
        "docExpansion": "none",
        "filter": True,
        "syntaxHighlight.theme": "monokai"
    },
    contact={
        "name": "LexiLingo Team",
        "url": "https://github.com/InfinityZero3000/LexiLingo",
    },
    license_info={
        "name": "MIT License",
        "url": "https://opensource.org/licenses/MIT"
    }
)


# ===== MIDDLEWARE CONFIGURATION =====
# Order matters! Last added = outermost (executes first for requests).
# 
# Execution order (request): PNA → CORS → RateLimit → RequestID → Logging → App
# Execution order (response): App → Logging → RequestID → RateLimit → CORS → PNA
#
# KEY: CORS must be OUTSIDE RateLimit and Logging so error responses get CORS headers.
# PNA must be OUTSIDE CORS so it can add PNA headers to CORS preflight responses.

# 1. Trusted Host - Security (innermost, closest to app)
if settings.is_production:
    app.add_middleware(
        TrustedHostMiddleware,
        # Prometheus reads each backend container by its own name; the shared name would mix their counters.
        allowed_hosts=[*settings.ALLOWED_HOSTS, "lexilingo-backend-service", "lexilingo-backend-service-b"],
    )

# 1b. Admin audit - one generic row per successful admin write (innermost custom layer)
app.add_middleware(AdminAuditMiddleware)

# 2. Request Logging - Log all requests
app.add_middleware(RequestLoggingMiddleware)

# 3. Request ID - Add unique ID to each request
app.add_middleware(RequestIDMiddleware)

# 4. Rate Limiting - Prevent abuse (Phase 1: Security)
# Higher limits in development to avoid blocking local testing
_rate_rpm = 300 if settings.is_development else settings.RATE_LIMIT_PER_MINUTE
_rate_rph = 5000 if settings.is_development else settings.RATE_LIMIT_PER_HOUR
app.add_middleware(
    RateLimitMiddleware,
    requests_per_minute=_rate_rpm,
    requests_per_hour=_rate_rph,
)

# 5. CORS - Must be OUTSIDE RateLimit so error responses get CORS headers
if settings.enable_app_cors:
    _cors_origin_regex = settings.CORS_ALLOW_ORIGIN_REGEX or ""
    _lexilingo_origin_regex = r"https://(www\.|admin\.)?lexilingo\.me"
    if _cors_origin_regex:
        _cors_origin_regex = f"{_cors_origin_regex}|{_lexilingo_origin_regex}"
    else:
        _cors_origin_regex = _lexilingo_origin_regex

    app.add_middleware(
        HttpsOnlyCORSMiddleware,
        https_only=settings.is_production,
        allow_origins=settings.cors_origins,
        allow_origin_regex=_cors_origin_regex,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "X-Api-Key",
            "X-Admin-Key",
            "X-Request-Id",
            "X-Idempotency-Key",
            "X-AI-Service-Secret",
        ],
        expose_headers=[
            "X-Request-Id", "Retry-After",
            "X-RateLimit-Limit-Minute", "X-RateLimit-Remaining-Minute",
            "X-RateLimit-Limit-Hour", "X-RateLimit-Remaining-Hour",
        ],
        allow_private_network=not settings.is_production,
    )
    logger.info("App-level CORS middleware enabled")
else:
    logger.info("App-level CORS middleware disabled (edge handles CORS)")

# 6. Private Network Access - Chrome CORS-RFC1918 (outermost)
app.add_middleware(PrivateNetworkAccessMiddleware)

# 7. Security Headers Middleware (outermost for security fallback)
app.add_middleware(SecurityHeadersMiddleware)

# ===== EXCEPTION HANDLERS =====
app.add_exception_handler(HTTPException, http_exception_handler)
app.add_exception_handler(RequestValidationError, validation_exception_handler)
app.add_exception_handler(Exception, unhandled_exception_handler)


app.add_middleware(ForwardedProtoMiddleware)


# ===== Request Body Size Limit (Phase 4) =====
def request_body_limit(path: str) -> int:
    """Largest body a path may send; every other route gets MAX_REQUEST_BODY_BYTES."""
    if path.startswith(f"{settings.API_V1_PREFIX}/internal/learner-state"):
        return settings.LEARNER_STATE_MAX_BODY_BYTES
    if path == f"{settings.API_V1_PREFIX}/admin/ielts/upload-audio":
        return MAX_AUDIO_REQUEST_BYTES
    return settings.MAX_REQUEST_BODY_BYTES


app.add_middleware(RequestBodyLimitMiddleware, limit_for=request_body_limit)

# Partner-only OpenAPI document protected by the same key as integration routes.
# Schema is pre-warmed at startup; this handler only filters + re-wraps the cache.
@app.get(
    f"{settings.API_V1_PREFIX}/integrations/openapi.json",
    include_in_schema=False,
    dependencies=[Depends(require_partner_api_key)],
)
async def integrations_openapi() -> JSONResponse:
    full_schema = app.openapi()  # always returns cached result after startup
    integration_prefix = f"{settings.API_V1_PREFIX}/integrations/"
    schema = {
        **full_schema,
        "info": {
            **full_schema["info"],
            "title": "LexiLingo Partner Integrations API",
        },
        # Narrow the server list so partner SDKs point to the integrations
        # sub-path rather than the full API root.
        "servers": [
            {"url": f"{settings.API_V1_PREFIX}/integrations", "description": "Partner Integrations"}
        ],
        "paths": {
            path: definition
            for path, definition in full_schema.get("paths", {}).items()
            if path.startswith(integration_prefix)
        },
    }
    return JSONResponse(schema)


# Include routers
app.include_router(well_known_router)
app.include_router(health_router, tags=["Health"])
app.include_router(auth_router, prefix=f"{settings.API_V1_PREFIX}/auth", tags=["Authentication"])
from app.routes.bootstrap import router as bootstrap_router
app.include_router(bootstrap_router, prefix=f"{settings.API_V1_PREFIX}/users", tags=["Users"])
app.include_router(users_router, prefix=f"{settings.API_V1_PREFIX}/users", tags=["Users"])
app.include_router(courses_router, prefix=f"{settings.API_V1_PREFIX}/courses", tags=["Courses"])
app.include_router(
    integrations_router,
    prefix=f"{settings.API_V1_PREFIX}/integrations",
    tags=["Partner Integrations"],
)
app.include_router(course_categories_router, prefix=f"{settings.API_V1_PREFIX}/categories", tags=["Course Categories"])
app.include_router(banners_router, prefix=f"{settings.API_V1_PREFIX}", tags=["Banners"])
app.include_router(internal_entitlements_router, prefix=f"{settings.API_V1_PREFIX}", tags=["Internal Entitlements"])
app.include_router(progress_router, prefix=f"{settings.API_V1_PREFIX}", tags=["Progress"])
app.include_router(learning_router, prefix=f"{settings.API_V1_PREFIX}", tags=["Learning Sessions"])
app.include_router(learning_roadmap_router, prefix=f"{settings.API_V1_PREFIX}", tags=["Learning Sessions"])
app.include_router(vocabulary_router, prefix=f"{settings.API_V1_PREFIX}/vocabulary", tags=["Vocabulary"])
app.include_router(concepts_router, prefix=f"{settings.API_V1_PREFIX}/concepts", tags=["Concepts"])
app.include_router(gamification_router, prefix=f"{settings.API_V1_PREFIX}", tags=["Gamification"])
app.include_router(challenges_router, prefix=f"{settings.API_V1_PREFIX}", tags=["Challenges"])
app.include_router(admin_courses_router, prefix=f"{settings.API_V1_PREFIX}", tags=["Admin"])
app.include_router(admin_course_import_router, prefix=f"{settings.API_V1_PREFIX}", tags=["Admin"])
app.include_router(admin_grammar_router, prefix=f"{settings.API_V1_PREFIX}", tags=["Admin"])
app.include_router(admin_questions_router, prefix=f"{settings.API_V1_PREFIX}", tags=["Admin"])
app.include_router(admin_uploads_router, prefix=f"{settings.API_V1_PREFIX}", tags=["Admin"])
app.include_router(admin_vocabulary_router, prefix=f"{settings.API_V1_PREFIX}", tags=["Admin"])
app.include_router(admin_course_quality_router, prefix=f"{settings.API_V1_PREFIX}")
app.include_router(admin_content_evidence_router, prefix=f"{settings.API_V1_PREFIX}")
app.include_router(admin_kg_prerequisites_router, prefix=f"{settings.API_V1_PREFIX}")
app.include_router(admin_productive_labels_router, prefix=f"{settings.API_V1_PREFIX}")
app.include_router(internal_kg_router, prefix=f"{settings.API_V1_PREFIX}")
app.include_router(admin_ielts_router, prefix=f"{settings.API_V1_PREFIX}", tags=["Admin IELTS"])
app.include_router(ielts_router, prefix=f"{settings.API_V1_PREFIX}", tags=["IELTS"])
app.include_router(admin_gamification_router, prefix=f"{settings.API_V1_PREFIX}", tags=["Admin"])
app.include_router(admin_system_router, prefix=f"{settings.API_V1_PREFIX}", tags=["Admin"])
app.include_router(admin_ops_router, prefix=f"{settings.API_V1_PREFIX}")
app.include_router(admin_ops_errors_router, prefix=f"{settings.API_V1_PREFIX}")
app.include_router(internal_ops_router, prefix=f"{settings.API_V1_PREFIX}")
app.include_router(admin_user_support_router, prefix=f"{settings.API_V1_PREFIX}")
app.include_router(admin_gem_ledger_router, prefix=f"{settings.API_V1_PREFIX}")
app.include_router(admin_partner_keys_router, prefix=f"{settings.API_V1_PREFIX}")
app.include_router(content_agent_router, prefix=f"{settings.API_V1_PREFIX}")
app.include_router(notification_campaign_router, prefix=f"{settings.API_V1_PREFIX}")
app.include_router(ranking_agent_router, prefix=f"{settings.API_V1_PREFIX}")
app.include_router(devices_router, prefix=f"{settings.API_V1_PREFIX}", tags=["Devices"])
app.include_router(proficiency_router, prefix=f"{settings.API_V1_PREFIX}", tags=["Proficiency Assessment"])
app.include_router(level_exam_router, prefix=f"{settings.API_V1_PREFIX}", tags=["Proficiency Assessment"])
app.include_router(learning_eval_router, prefix=f"{settings.API_V1_PREFIX}", tags=["Learning Evaluation"])
app.include_router(learning_eval_admin_router, prefix=f"{settings.API_V1_PREFIX}", tags=["Learning Evaluation"])
app.include_router(entitlements_router, prefix=f"{settings.API_V1_PREFIX}", tags=["Entitlements"])
app.include_router(rbac_router, prefix=f"{settings.API_V1_PREFIX}", tags=["RBAC Management"])
app.include_router(admin_ai_proxy_router, prefix=f"{settings.API_V1_PREFIX}", tags=["Admin AI Proxy"])
app.include_router(analytics_router, prefix=f"{settings.API_V1_PREFIX}", tags=["Analytics"])
app.include_router(user_management_router, prefix=f"{settings.API_V1_PREFIX}", tags=["User Management"])
app.include_router(reminders_router, prefix=f"{settings.API_V1_PREFIX}", tags=["Reminder Preferences"])
app.include_router(email_unsubscribe_router, prefix=f"{settings.API_V1_PREFIX}")
app.include_router(notifications_router, prefix=f"{settings.API_V1_PREFIX}/notifications", tags=["Notifications"])
app.include_router(ai_reports_router, prefix=f"{settings.API_V1_PREFIX}")
app.include_router(grammar_router, prefix=f"{settings.API_V1_PREFIX}")
app.include_router(mistakes_router, prefix=f"{settings.API_V1_PREFIX}", tags=["Mistakes"])

# Content Features
app.include_router(youtube_router, prefix=f"{settings.API_V1_PREFIX}", tags=["YouTube"])
app.include_router(news_router, prefix=f"{settings.API_V1_PREFIX}", tags=["News"])
app.include_router(podcasts_router, prefix=f"{settings.API_V1_PREFIX}", tags=["Podcasts"])

# Phase 3: English Games + XP System
app.include_router(games_router, prefix=f"{settings.API_V1_PREFIX}", tags=["Games"])
app.include_router(game_sessions_router, prefix=f"{settings.API_V1_PREFIX}", tags=["Games"])
app.include_router(xp_router, prefix=f"{settings.API_V1_PREFIX}", tags=["XP System"])

# Phase 5: Book Reading
app.include_router(books_router, prefix=f"{settings.API_V1_PREFIX}", tags=["Books"])
app.include_router(content_quiz_router, prefix=f"{settings.API_V1_PREFIX}")
app.include_router(ai_audit_router, prefix=f"{settings.API_V1_PREFIX}", tags=["AI Audit"])
app.include_router(monitoring_router, prefix=f"{settings.API_V1_PREFIX}", tags=["Admin Monitoring"])
app.include_router(public_stats_router, prefix=f"{settings.API_V1_PREFIX}/public", tags=["Public"])
app.include_router(app_version_router, prefix=f"{settings.API_V1_PREFIX}/public", tags=["Public"])
app.include_router(referral_router, prefix=f"{settings.API_V1_PREFIX}", tags=["Referral"])
app.include_router(learner_state_router, prefix=f"{settings.API_V1_PREFIX}")
app.include_router(learner_card_router, prefix=f"{settings.API_V1_PREFIX}")
app.include_router(product_events_router, prefix=f"{settings.API_V1_PREFIX}")
app.include_router(recommendations_router, prefix=f"{settings.API_V1_PREFIX}", tags=["Recommendations"])

# Prometheus metrics — exposed at /metrics, scraped by Prometheus server
try:
    from prometheus_fastapi_instrumentator import Instrumentator

    Instrumentator(
        should_group_status_codes=True,
        excluded_handlers=["/health", "/metrics"],
    ).instrument(app).expose(app, endpoint="/metrics", include_in_schema=False)
    logger.info("Prometheus metrics enabled at /metrics")
except ImportError:
    logger.warning("prometheus-fastapi-instrumentator not installed; /metrics disabled")

# Images the transactional emails link to (hosted, so Gmail does not list them as attachments)
from pathlib import Path as _Path


class _EmailAssets(StaticFiles):
    """Cached for a year by Cloudflare and the mail clients' image proxies, so
    a bulk send does not reach this server once per open. A file is therefore
    never changed in place: a new image gets a new name, and old names stay so
    mails already sent keep their pictures."""

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        if response.status_code == 200:
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response


app.mount(
    "/email-assets",
    _EmailAssets(directory=_Path(__file__).parent / "templates" / "assets"),
    name="email-assets",
)

# Serve uploaded/imported media files
import os
import re as _re
from app.core.media_paths import MEDIA_DIR as _media_dir

_CONTENT_ADDRESSED_NAME = _re.compile(
    r"^(?:[0-9a-f]{32}|[0-9a-f-]{36}-[0-9a-f]{12})\.[a-z0-9]+$"
)


class _MediaFiles(StaticFiles):
    """Uploads are named by a random id and never rewritten, so a learner's
    device (and Cloudflare) may keep them for a year; any other name keeps a
    short lifetime because a script may replace the file in place. ETag and
    Last-Modified from StaticFiles still allow a cheap 304 afterwards."""

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        if response.status_code == 200:
            name = path.rsplit("/", 1)[-1]
            response.headers["Cache-Control"] = (
                "public, max-age=31536000, immutable"
                if _CONTENT_ADDRESSED_NAME.match(name)
                else "public, max-age=3600"
            )
        return response


if os.path.isdir(_media_dir):
    app.mount("/media", _MediaFiles(directory=_media_dir), name="media")


@app.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
async def root():
    """Root endpoint. Supports HEAD for Render/load-balancer health probes."""
    return {
        "message": f"Welcome to {settings.APP_NAME}",
        "version": settings.APP_VERSION,
        "docs": "/docs",
        "health": "/health"
    }


if __name__ == "__main__":
    import multiprocessing
    import uvicorn

    workers = 1 if settings.DEBUG else (multiprocessing.cpu_count() * 2 + 1)
    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=settings.PORT,
        reload=settings.DEBUG,
        workers=1 if settings.DEBUG else workers,
        timeout_keep_alive=5,
    )
