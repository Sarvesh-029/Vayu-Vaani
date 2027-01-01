"""FastAPI application entrypoint for Vayu-Vaani."""

import logging
import sys
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.api.chat import get_openmeteo_client
from app.api.chat import router as chat_router
from app.api.conversations import router as conversations_router
from app.api.dashboard import router as dashboard_router
from app.api.health import router as health_router
from app.api.locations import router as locations_router
from app.api.tasks import router as tasks_router
from app.config import Settings, get_settings
from app.db import init_db
from app.models import db_models as _db_models  # noqa: F401
from app.services.telegram_alerts import start_alert_scheduler


class ErrorResponse(BaseModel):
    """Consistent JSON error response shape."""

    error: str
    detail: str | None = None
    status_code: int


def configure_logging(level: str) -> None:
    """Configure structured console logging without exposing secrets."""
    numeric_level = getattr(logging, level.upper(), logging.INFO)
    logging.basicConfig(
        level=numeric_level,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S%z",
        stream=sys.stdout,
        force=True,
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manage application startup and shutdown lifecycle."""
    settings = get_settings()
    configure_logging(settings.log_level)
    logger = logging.getLogger("vayu_vaani")
    logger.info(
        "Starting %s v%s (env=%s, model=%s)",
        settings.app_name,
        settings.app_version,
        settings.app_env,
        settings.groq_model,
    )
    om_client = get_openmeteo_client(settings)
    scheduler = start_alert_scheduler(
        settings=settings,
        session_factory=app.state.session_factory,
        om_client=om_client,
    )
    yield
    if scheduler is not None:
        scheduler.shutdown(wait=False)
    logger.info("Shutting down %s", settings.app_name)


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    resolved_settings = settings or get_settings()

    app = FastAPI(
        title=resolved_settings.app_name,
        version=resolved_settings.app_version,
        description="Grounded conversational weather assistant powered by Groq and Open-Meteo.",
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(HTTPException)
    async def http_exception_handler(_request: Request, exc: HTTPException) -> JSONResponse:
        payload = ErrorResponse(
            error="http_error",
            detail=str(exc.detail),
            status_code=exc.status_code,
        )
        return JSONResponse(status_code=exc.status_code, content=payload.model_dump())

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(_request: Request, exc: Exception) -> JSONResponse:
        logging.getLogger("vayu_vaani").exception("Unhandled server error: %s", type(exc).__name__)
        payload = ErrorResponse(
            error="internal_server_error",
            detail="An unexpected error occurred.",
            status_code=500,
        )
        return JSONResponse(status_code=500, content=payload.model_dump())

    app.state.session_factory = init_db(resolved_settings.database_url)

    app.include_router(health_router, prefix="/api")
    app.include_router(chat_router, prefix="/api")
    app.include_router(conversations_router, prefix="/api")
    app.include_router(locations_router, prefix="/api")
    app.include_router(dashboard_router, prefix="/api")
    app.include_router(tasks_router, prefix="/api")

    return app


app = create_app()
