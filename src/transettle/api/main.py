
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, status
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from transettle.api.routes.payments import router as payments_router
from transettle.core.config import get_settings
from transettle.core.logging import configure_logging, get_logger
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
    yield
    logger.info("application_stopped")


app = FastAPI(
    title=settings.app_name,
    description="UPI Payment Event Intelligence & Reliability Platform",
    version="0.1.0",
    lifespan=lifespan,
)

app.include_router(payments_router)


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
        logger.error("database_readiness_check_failed", error=str(error))
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database is unavailable",
        ) from None

    if result != 1:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database readiness check returned an unexpected result",
        )

    return {
        "status": "ready",
        "database": "available",
    }