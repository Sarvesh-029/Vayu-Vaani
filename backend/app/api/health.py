"""Health check endpoint."""

from datetime import UTC, datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.config import Settings, get_settings

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    """Response payload for the service health check."""

    status: str
    app_name: str
    version: str
    environment: str
    model: str
    gemini_configured: bool
    timestamp: str


@router.get("/health", response_model=HealthResponse, summary="Service health check")
async def health_check(settings: Settings = Depends(get_settings)) -> HealthResponse:  # noqa: B008
    """Return service health status and non-sensitive runtime configuration."""
    return HealthResponse(
        status="ok",
        app_name=settings.app_name,
        version=settings.app_version,
        environment=settings.app_env,
        model=settings.gemini_model,
        gemini_configured=bool(settings.gemini_api_key.strip()),
        timestamp=datetime.now(UTC).isoformat(),
    )
