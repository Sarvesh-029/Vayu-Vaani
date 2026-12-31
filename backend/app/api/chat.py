"""Chat endpoints with SQLAlchemy session history persistence."""

import json
import logging
from functools import lru_cache

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent.orchestrator import LLMIntegrationError, WeatherOrchestrator
from app.config import Settings, get_settings
from app.db import get_db
from app.models.db_models import ChatMessage
from app.models.schemas import ChatHistoryMessage, ChatRequest, ChatResponse
from app.services.openmeteo_client import OpenMeteoClient

logger = logging.getLogger("vayu_vaani.api.chat")

router = APIRouter(tags=["chat"])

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
    if not settings.groq_api_key.strip():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="GROQ_API_KEY is not configured on the server.",
        )
    return WeatherOrchestrator(
        api_key=settings.groq_api_key,
        model_name=settings.groq_model,
        openmeteo_client=openmeteo_client,
        timeout_seconds=settings.request_timeout_seconds,
    )


@router.get(
    "/chat/{session_id}",
    response_model=list[ChatHistoryMessage],
    summary="Fetch chat history for a session",
)
async def get_chat_history(
    session_id: str,
    db: Session = Depends(get_db),  # noqa: B008
) -> list[ChatHistoryMessage]:
    """Return persisted chat messages for session_id in chronological order."""
    rows = db.scalars(
        select(ChatMessage)
        .where(ChatMessage.session_id == session_id)
        .order_by(ChatMessage.id.asc())
    ).all()
    return [
        ChatHistoryMessage(
            id=row.id,
            role=row.role,
            content=row.content,
            tools_used=json.loads(row.tools_used_json or "[]"),
            sources=json.loads(row.sources_json or "[]"),
            timestamp=row.timestamp_label,
            created_at=row.created_at,
        )
        for row in rows
    ]


@router.post("/chat", response_model=ChatResponse, summary="Ask a weather question")
async def chat(
    payload: ChatRequest,
    db: Session = Depends(get_db),  # noqa: B008
    orchestrator: WeatherOrchestrator = Depends(get_orchestrator),  # noqa: B008
) -> ChatResponse:
    """Process a natural-language weather query and persist the turn in the database."""
    recent_rows = db.scalars(
        select(ChatMessage)
        .where(ChatMessage.session_id == payload.session_id)
        .order_by(ChatMessage.id.desc())
        .limit(MAX_SESSION_MESSAGES)
    ).all()
    history = [{"role": row.role, "content": row.content} for row in reversed(recent_rows)]

    try:
        default_loc = (
            payload.default_location.model_dump() if payload.default_location is not None else None
        )
        result = await orchestrator.run(
            message=payload.message,
            history=history,
            default_location=default_loc,
        )
    except LLMIntegrationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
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

    db.add(
        ChatMessage(
            session_id=payload.session_id,
            role="user",
            content=payload.message,
        )
    )
    db.add(
        ChatMessage(
            session_id=payload.session_id,
            role="assistant",
            content=result.reply,
            tools_used_json=json.dumps(result.tools_used),
            sources_json=json.dumps(result.sources),
            timestamp_label=result.timestamp,
        )
    )
    db.commit()

    return ChatResponse(
        reply=result.reply,
        tools_used=result.tools_used,
        sources=result.sources,
        timestamp=result.timestamp,
    )
