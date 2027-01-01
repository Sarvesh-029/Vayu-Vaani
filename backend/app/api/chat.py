"""Chat endpoints with SQLAlchemy session history persistence."""

import json
import logging
from datetime import UTC, datetime
from functools import lru_cache

from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent.orchestrator import LLMIntegrationError, WeatherOrchestrator
from app.api.conversations import (
    DEFAULT_CONVERSATION_TITLE,
    derive_title_from_message,
)
from app.config import Settings, get_settings
from app.db import get_db
from app.models.db_models import ChatMessage, Conversation, Message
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
    x_owner_id: str | None = Header(default=None, alias="X-Owner-Id"),
    db: Session = Depends(get_db),  # noqa: B008
    orchestrator: WeatherOrchestrator = Depends(get_orchestrator),  # noqa: B008
) -> ChatResponse:
    """Process a natural-language weather query and persist the turn in the database."""
    owner_id = x_owner_id.strip() if x_owner_id else ""
    use_conversation = bool(payload.conversation_id or owner_id)

    conversation: Conversation | None = None
    if use_conversation:
        if not owner_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="X-Owner-Id header is required when using conversation_id.",
            )
        if payload.conversation_id:
            conversation = db.scalar(
                select(Conversation).where(
                    Conversation.id == payload.conversation_id,
                    Conversation.owner_id == owner_id,
                )
            )
            if conversation is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Conversation not found.",
                )
            recent_rows = db.scalars(
                select(Message)
                .where(Message.conversation_id == conversation.id)
                .order_by(Message.id.desc())
                .limit(MAX_SESSION_MESSAGES)
            ).all()
            history = [{"role": row.role, "content": row.content} for row in reversed(recent_rows)]
        else:
            history = []
    else:
        if not payload.session_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Either conversation_id with X-Owner-Id or session_id is required.",
            )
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
            "Orchestrator failed for conversation/session %s: %s",
            payload.conversation_id or payload.session_id,
            type(exc).__name__,
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Failed to get a response from the language model.",
        ) from exc

    if use_conversation:
        now = datetime.now(UTC)
        if conversation is None:
            conversation = Conversation(
                owner_id=owner_id,
                title=derive_title_from_message(payload.message),
                created_at=now,
                updated_at=now,
            )
            db.add(conversation)
            db.flush()
        else:
            if conversation.title == DEFAULT_CONVERSATION_TITLE and not history:
                conversation.title = derive_title_from_message(payload.message)
            conversation.updated_at = now

        db.add(
            Message(
                conversation_id=conversation.id,
                role="user",
                content=payload.message,
            )
        )
        db.add(
            Message(
                conversation_id=conversation.id,
                role="assistant",
                content=result.reply,
                weather_data=result.weather_data,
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
            conversation_id=conversation.id,
            conversation_title=conversation.title,
            weather_data=result.weather_data,
        )

    assert payload.session_id is not None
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
        weather_data=result.weather_data,
    )
