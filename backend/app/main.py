import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from slowapi.util import get_remote_address

from app.api.actions import router as actions_router
from app.api.auth import router as auth_router
from app.api.briefings import router as briefings_router
from app.api.calendar import router as calendar_router
from app.api.chat import router as chat_router
from app.api.communications import router as communications_router
from app.api.connected_accounts import router as connected_accounts_router
from app.api.creator import router as creator_router
from app.api.devices import router as devices_router
from app.api.health import router as health_router
from app.api.meetings import router as meetings_router
from app.api.memories import router as memories_router
from app.api.ready import router as ready_router
from app.api.subscriptions import router as subscriptions_router
from app.api.tasks import router as tasks_router
from app.api.users import router as users_router
from app.api.voices import router as voices_router
from app.api.webhooks import router as webhooks_router
from app.core.config import get_settings
from app.core.observability import init_sentry, setup_logging
from app.middleware.body_size_limit import BodySizeLimitMiddleware
from app.middleware.observability import RequestContextMiddleware
from app.middleware.security_headers import SecurityHeadersMiddleware
from app.services.creator_seed import ensure_creator_seeded_on_startup

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Lifespan events for FastAPI app."""
    # Verify DB connectivity. The schema is owned by Alembic migrations
    # (run at deploy time), not created here.
    from sqlalchemy import text

    from app.db.session import engine

    retries = 3
    db_ready = False
    while retries > 0:
        try:
            async with engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
            db_ready = True
            logger.info("Database connection verified on startup.")
            break
        except Exception as e:
            retries -= 1
            if retries > 0:
                logger.warning(
                    f"Database connection waiting on startup ({e}). "
                    f"Retrying in 1s ({retries} left)..."
                )
                await asyncio.sleep(1)
            else:
                logger.warning(
                    f"Database not available on startup ({e}). "
                    "Liveness (/health) active; readiness (/ready) will report status."
                )

    if db_ready:
        # Automatic creator profile seeding on startup across any environment
        await ensure_creator_seeded_on_startup()

        from app.core.config import get_settings
        from app.services.scheduler import start_scheduler

        if get_settings().scheduler_enabled:
            start_scheduler()

    yield

    from app.services.scheduler import shutdown_scheduler

    shutdown_scheduler()


app = FastAPI(
    title="Raghvi Backend",
    version="0.1.0",
    description="Personal AI assistant backend with chat, memories, and tasks",
    lifespan=lifespan,
)

_settings = get_settings()

setup_logging(json_logs=_settings.log_json)
init_sentry(_settings.sentry_dsn)

# Per-IP rate limiting (brute-force / abuse protection).
limiter = Limiter(
    key_func=get_remote_address,
    default_limits=[_settings.rate_limit_default],
    enabled=_settings.rate_limit_enabled,
)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
app.add_middleware(SlowAPIMiddleware)

# Reject oversized request bodies before any routing/parsing.
app.add_middleware(BodySizeLimitMiddleware, max_bytes=_settings.max_request_body_bytes)

if _settings.security_headers_enabled:
    app.add_middleware(SecurityHeadersMiddleware)

# CORS — explicit allowlist from config (no wildcard with credentials).
_cors_origins = [o.strip() for o in _settings.cors_allow_origins.split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=bool(_cors_origins),
    allow_methods=["*"],
    allow_headers=["*"],
)

# Correlation id, access logging, and metrics — added last so it is the
# outermost middleware and sees every request/response.
app.add_middleware(RequestContextMiddleware)

# Include all routers
app.include_router(auth_router)
app.include_router(actions_router)
app.include_router(briefings_router)
app.include_router(chat_router)
app.include_router(communications_router)
app.include_router(connected_accounts_router)
app.include_router(memories_router)
app.include_router(health_router)
app.include_router(ready_router)
app.include_router(creator_router)
app.include_router(devices_router)
app.include_router(meetings_router)
app.include_router(tasks_router)
app.include_router(calendar_router)
app.include_router(users_router)
app.include_router(subscriptions_router)
app.include_router(voices_router)
app.include_router(webhooks_router)


@app.get("/")
async def root() -> dict[str, str]:
    """Root endpoint."""
    return {"service": "raghvi-backend", "status": "running"}


@app.get("/metrics", include_in_schema=False)
async def metrics():
    """Prometheus metrics scrape endpoint."""
    from fastapi import Response
    from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.get("/connected-account-presets", tags=["connected-accounts"], include_in_schema=False)
@app.get("/connected-accounts-presets", tags=["connected-accounts"], include_in_schema=False)
async def get_provider_presets_alias():
    """Alias for /connected-accounts/presets to support both path conventions."""
    from app.services.connected_account_service import ConnectedAccountService

    return ConnectedAccountService.get_presets()
