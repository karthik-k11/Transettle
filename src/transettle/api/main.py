
from contextlib import asynccontextmanager

from fastapi import FastAPI

from transettle.api.routes.payments import router as payments_router
from transettle.core.config import get_settings
from transettle.core.logging import configure_logging, get_logger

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