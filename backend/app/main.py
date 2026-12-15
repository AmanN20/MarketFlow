from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
import redis
from sqlalchemy import text

from app.api.v1 import analytics, audit, auth, campaigns, configuration, lineage, notifications, operations, partners, client_instructions, member_populations, pipelines, runs, sandbox, users, widget_registry
from app.core.config import settings
from app.core.logging import configure_logging, logger
from app.db.seed import init_db
from app.db.session import engine

configure_logging()


@asynccontextmanager
async def lifespan(_: FastAPI):
    """Initialize DB schema and seed initial configuration on startup."""
    init_db()
    yield


app = FastAPI(
    title="MarketFlow Platform API",
    version="0.1.0",
    description="Enterprise marketing data hygiene, postal processing, tolerance control, and DBM platform.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(pipelines.router)
app.include_router(auth.router)
app.include_router(partners.router)
app.include_router(campaigns.router)
app.include_router(users.router)
app.include_router(audit.router)
app.include_router(configuration.router)
app.include_router(sandbox.router)
app.include_router(runs.router)
app.include_router(lineage.router)
app.include_router(operations.router)
app.include_router(analytics.router)
app.include_router(notifications.router)
app.include_router(member_populations.router)
app.include_router(client_instructions.router)
app.include_router(widget_registry.router)


@app.get("/health", tags=["Operations"])
def health_check() -> dict:
    """Check API, PostgreSQL, and Redis health."""
    db_status = "ok"
    redis_status = "ok"

    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as exc:
        db_status = f"error: {type(exc).__name__}"
        logger.warning("health_check_db_failed", error=str(exc))

    try:
        r = redis.from_url(settings.redis_url, socket_connect_timeout=2)
        r.ping()
    except Exception as exc:
        redis_status = f"error: {type(exc).__name__}"
        logger.warning("health_check_redis_failed", error=str(exc))

    overall = "healthy" if db_status == "ok" and redis_status == "ok" else "degraded"
    logger.info("health_check_completed", status=overall, postgres=db_status, redis=redis_status)
    return {
        "status": overall,
        "environment": settings.environment,
        "services": {"postgres": db_status, "redis": redis_status},
    }


@app.get("/api/v1/info", tags=["Operations"])
def api_info() -> dict:
    """Return basic service metadata."""
    return {"app": settings.app_name, "environment": settings.environment, "version": "0.1.0"}
