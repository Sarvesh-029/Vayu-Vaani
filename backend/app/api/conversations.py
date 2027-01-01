"""Conversation CRUD endpoints with owner-scoped access control."""

import json
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Header, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models.db_models import Conversation, Message
from app.models.schemas import (
    ConversationCreateRequest,
    ConversationDetailResponse,
    ConversationRenameRequest,
    ConversationResponse,
    MessageResponse,
)

router = APIRouter(prefix="/conversations", tags=["conversations"])

DEFAULT_CONVERSATION_TITLE = "New chat"
MAX_AUTO_TITLE_LEN = 60


def derive_title_from_message(message: str) -> str:
    """Create a concise conversation title from the first user message."""
    cleaned = " ".join(message.strip().split())
    if not cleaned:
        return DEFAULT_CONVERSATION_TITLE
    if len(cleaned) <= MAX_AUTO_TITLE_LEN:
        return cleaned
    return f"{cleaned[: MAX_AUTO_TITLE_LEN - 1].rstrip()}…"


def get_owner_id(
    x_owner_id: str | None = Header(default=None, alias="X-Owner-Id"),
) -> str:
    """Extract and validate the anonymous or authenticated owner ID from headers."""
    if not x_owner_id or not x_owner_id.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="X-Owner-Id header is required.",
        )
    owner = x_owner_id.strip()
    if len(owner) > 128:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="X-Owner-Id header exceeds maximum length.",
        )
    return owner


def _get_owned_conversation(
    db: Session, conversation_id: str, owner_id: str
) -> Conversation:
    """Fetch a conversation belonging to owner_id or raise 404."""
    conversation = db.scalar(
        select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.owner_id == owner_id,
        )
    )
    if conversation is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation not found.",
        )
    return conversation


def _serialize_message(row: Message) -> MessageResponse:
    return MessageResponse(
        id=row.id,
        conversation_id=row.conversation_id,
        role=row.role,
        content=row.content,
        weather_data=row.weather_data,
        tools_used=json.loads(row.tools_used_json or "[]"),
        sources=json.loads(row.sources_json or "[]"),
        timestamp=row.timestamp_label,
        created_at=row.created_at,
    )


@router.get(
    "",
    response_model=list[ConversationResponse],
    summary="List conversations for the current owner",
)
def list_conversations(
    owner_id: str = Depends(get_owner_id),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[ConversationResponse]:
    """Return owner's conversations sorted by latest activity."""
    rows = db.scalars(
        select(Conversation)
        .where(Conversation.owner_id == owner_id)
        .order_by(Conversation.updated_at.desc(), Conversation.created_at.desc())
    ).all()
    return [ConversationResponse.model_validate(row) for row in rows]


@router.post(
    "",
    response_model=ConversationResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new conversation",
)
def create_conversation(
    payload: ConversationCreateRequest | None = None,
    owner_id: str = Depends(get_owner_id),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> ConversationResponse:
    """Create an empty conversation owned by the caller."""
    raw_title = payload.title.strip() if payload and payload.title else ""
    title = raw_title or DEFAULT_CONVERSATION_TITLE
    convo = Conversation(owner_id=owner_id, title=title)
    db.add(convo)
    db.commit()
    db.refresh(convo)
    return ConversationResponse.model_validate(convo)


@router.get(
    "/{conversation_id}",
    response_model=ConversationDetailResponse,
    summary="Fetch a conversation and its messages",
)
def get_conversation(
    conversation_id: str,
    owner_id: str = Depends(get_owner_id),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> ConversationDetailResponse:
    """Return a single owned conversation with its chronological messages."""
    convo = _get_owned_conversation(db, conversation_id, owner_id)
    messages = db.scalars(
        select(Message)
        .where(Message.conversation_id == convo.id)
        .order_by(Message.id.asc())
    ).all()
    return ConversationDetailResponse(
        id=convo.id,
        owner_id=convo.owner_id,
        title=convo.title,
        created_at=convo.created_at,
        updated_at=convo.updated_at,
        messages=[_serialize_message(m) for m in messages],
    )


@router.patch(
    "/{conversation_id}",
    response_model=ConversationResponse,
    summary="Rename a conversation",
)
def rename_conversation(
    conversation_id: str,
    payload: ConversationRenameRequest,
    owner_id: str = Depends(get_owner_id),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> ConversationResponse:
    """Rename an owned conversation."""
    convo = _get_owned_conversation(db, conversation_id, owner_id)
    convo.title = payload.title
    convo.updated_at = datetime.now(UTC)
    db.commit()
    db.refresh(convo)
    return ConversationResponse.model_validate(convo)


@router.delete(
    "/{conversation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a conversation and all its messages",
)
def delete_conversation(
    conversation_id: str,
    owner_id: str = Depends(get_owner_id),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> Response:
    """Delete an owned conversation and cascade delete its messages."""
    convo = _get_owned_conversation(db, conversation_id, owner_id)
    db.delete(convo)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
