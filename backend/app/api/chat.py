"""Chat endpoint for conversational weather queries."""

import logging
from collections import defaultdict
from functools import lru_cache

from fastapi import APIRouter, Depends, HTTPException, status

from app.agent.orchestrator import WeatherOrchestrator
from app.config import Settings, get_settings
from app.models.schemas import ChatRequest, ChatResponse
from app.services.openmeteo_client import OpenMeteoClient

logger = logging.getLogger("vayu_vaani.api.chat")

router = APIRouter(tags=["chat"])

# Phase 1 in-memory session history (replaced by SQLite persistence in Phase 2).
_session_history: dict[str, list[dict[str, str]]] = defaultdict(list)
MAX_SESSION_MESSAGES = 20


@lru_cache
def _shared_openmeteo_client(
    timeout_seconds: float,
    max_retries: int,
    cache_ttl_seconds: int,
) -> OpenMeteoClient:
    """Return a shared OpenMeteoClient so the TTL cache persists across requests."""
    return OpenMeteoClient(
        timeout_seconds=timeout_seconds,
        max_retries=max_retries,
        cache_ttl_seconds=cache_ttl_seconds,
    )


def get_openmeteo_client(
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> OpenMeteoClient:
    """FastAPI dependency returning the shared OpenMeteoClient."""
    return _shared_openmeteo_client(
        settings.request_timeout_seconds,
        settings.max_retries,
        settings.cache_ttl_seconds,
    )


def get_orchestrator(
    settings: Settings = Depends(get_settings),  # noqa: B008
    openmeteo_client: OpenMeteoClient = Depends(get_openmeteo_client),  # noqa: B008
) -> WeatherOrchestrator:
    """FastAPI dependency constructing WeatherOrchestrator from settings."""
    if not settings.gemini_api_key.strip():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="GEMINI_API_KEY is not configured on the server.",
        )
    return WeatherOrchestrator(
        api_key=settings.gemini_api_key,
        model_name=settings.gemini_model,
        openmeteo_client=openmeteo_client,
    )


@router.post("/chat", response_model=ChatResponse, summary="Ask a weather question")
async def chat(
    payload: ChatRequest,
    orchestrator: WeatherOrchestrator = Depends(get_orchestrator),  # noqa: B008
) -> ChatResponse:
    """Process a natural-language weather query using Gemini function calling."""
    history = _session_history[payload.session_id]

    try:
        result = await orchestrator.run(message=payload.message, history=history)
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception(
            "Orchestrator failed for session %s: %s", payload.session_id, type(exc).__name__
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Failed to get a response from the language model.",
        ) from exc

    history.append({"role": "user", "content": payload.message})
    history.append({"role": "assistant", "content": result.reply})
    if len(history) > MAX_SESSION_MESSAGES:
        _session_history[payload.session_id] = history[-MAX_SESSION_MESSAGES:]

    return ChatResponse(
        reply=result.reply,
        tools_used=result.tools_used,
        sources=result.sources,
        timestamp=result.timestamp,
    )
