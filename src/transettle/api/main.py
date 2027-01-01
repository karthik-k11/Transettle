
from contextlib import asynccontextmanager
from typing import Annotated
from uuid import uuid4

import structlog
from fastapi import Depends, FastAPI, HTTPException, Request, Response, status
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from transettle.api.auth import router as auth_router
from transettle.api.dependencies import (
    require_authenticated_user,
    require_monitoring_access,
)
from transettle.api.routes.payments import router as payments_router
from transettle.core.config import get_settings
from transettle.core.logging import configure_logging, get_logger
from transettle.core.metrics import application_metrics
from transettle.db.engine import engine
from transettle.db.session import get_db_session

settings = get_settings()

configure_logging(settings.log_level)
logger = get_logger("transettle.api")


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info(
        "application_started",
        app=settings.app_name,
        environment=settings.app_env,
    )
    try:
        yield
    finally:
        logger.info("application_stopped")
        engine.dispose()


app = FastAPI(
    title=settings.app_name,
    description="UPI Payment Event Intelligence & Reliability Platform",
    version="0.1.0",
    lifespan=lifespan,
)

app.include_router(payments_router)
app.include_router(auth_router)


@app.middleware("http")
async def collect_http_metrics(request: Request, call_next):
    from time import monotonic

    request_id = request.headers.get("X-Request-ID", "").strip()
    if not request_id or len(request_id) > 128:
        request_id = str(uuid4())
    structlog.contextvars.clear_contextvars()
    structlog.contextvars.bind_contextvars(
        request_id=request_id,
        http_method=request.method,
        http_path=request.url.path,
    )

    started_at = monotonic()
    try:
        response = await call_next(request)
    except Exception as error:
        duration = monotonic() - started_at
        logger.error(
            "http_request_failed",
            duration_seconds=round(duration, 6),
            error=str(error),
        )
        raise
    finally:
        duration = monotonic() - started_at
        route = getattr(request.scope.get("route"), "path", request.url.path)
        if "response" in locals():
            application_metrics.observe_request(
                method=request.method,
                route=route,
                status_code=response.status_code,
                duration_seconds=duration,
            )

    response.headers["X-Request-ID"] = request_id
    logger.info(
        "http_request_completed",
        status_code=response.status_code,
        duration_seconds=round(duration, 6),
    )
    structlog.contextvars.clear_contextvars()
    return response


@app.get("/health", tags=["Health"])
async def health_check():
    return {
        "status": "healthy",
        "application": settings.app_name,
        "environment": settings.app_env,
    }


@app.get("/ready", tags=["Health"])
async def readiness_check(
    db: Annotated[Session, Depends(get_db_session)],
) -> dict[str, str]:
    try:
        result = db.execute(text("SELECT 1")).scalar_one()
    except SQLAlchemyError as error:
        application_metrics.set_database_ready(False)
        logger.error("database_readiness_check_failed", error=str(error))
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database is unavailable",
        ) from None

    if result != 1:
        application_metrics.set_database_ready(False)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database readiness check returned an unexpected result",
        )

    application_metrics.set_database_ready(True)
    return {
        "status": "ready",
        "database": "available",
    }


@app.get(
    "/metrics",
    tags=["Health"],
    include_in_schema=True,
    dependencies=[Depends(require_monitoring_access)],
)
async def prometheus_metrics():
    return Response(
        content=application_metrics.prometheus(),
        media_type="text/plain",
        headers={"Cache-Control": "no-store"},
    )


@app.get(
    "/observability",
    tags=["Health"],
    dependencies=[Depends(require_monitoring_access)],
)
async def observability_summary():
    return application_metrics.snapshot()