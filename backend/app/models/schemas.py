"""Pydantic request and response schemas for the API."""

from datetime import date as date_type
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class DefaultLocation(BaseModel):
    """Ephemeral client-provided default location (not persisted on server)."""

    name: str | None = Field(default=None, max_length=120)
    lat: float = Field(..., ge=-90.0, le=90.0)
    lon: float = Field(..., ge=-180.0, le=180.0)
    timezone: str | None = Field(default=None, max_length=64)


class ChatRequest(BaseModel):
    """Request body for POST /api/chat."""

    session_id: str | None = Field(
        default=None, min_length=1, max_length=128, description="Legacy client session ID."
    )
    conversation_id: str | None = Field(
        default=None, min_length=1, max_length=36, description="Conversation ID."
    )
    message: str = Field(..., min_length=1, max_length=2000, description="User weather question.")
    default_location: DefaultLocation | None = Field(
        default=None,
        description="Optional client-side default location used when no city is named.",
    )

    @model_validator(mode="after")
    def validate_session_or_conversation(self) -> ChatRequest:
        """Allow conversation_id, session_id, or auto-created conversation."""
        return self


class ChatResponse(BaseModel):
    """Response body for POST /api/chat."""

    reply: str
    tools_used: list[str]
    sources: list[str]
    timestamp: str
    conversation_id: str | None = None
    conversation_title: str | None = None
    weather_data: dict[str, Any] | None = None


class ChatHistoryMessage(BaseModel):
    """Serialized chat message returned by GET /api/chat/{session_id}."""

    id: int
    role: str
    content: str
    tools_used: list[str]
    sources: list[str]
    timestamp: str
    created_at: datetime


class ConversationCreateRequest(BaseModel):
    """Request body for POST /api/conversations."""

    title: str | None = Field(default=None, max_length=200)


class ConversationRenameRequest(BaseModel):
    """Request body for PATCH /api/conversations/{conversation_id}."""

    title: str = Field(..., min_length=1, max_length=200)

    @field_validator("title")
    @classmethod
    def strip_non_empty(cls, value: str) -> str:
        """Ensure title is not whitespace-only."""
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Title cannot be empty.")
        return cleaned


class ConversationResponse(BaseModel):
    """Serialized conversation summary."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    owner_id: str
    title: str
    created_at: datetime
    updated_at: datetime


class MessageResponse(BaseModel):
    """Serialized message within a conversation."""

    id: int
    conversation_id: str
    role: str
    content: str
    weather_data: dict[str, Any] | None = None
    tools_used: list[str]
    sources: list[str]
    timestamp: str
    created_at: datetime


class ConversationDetailResponse(ConversationResponse):
    """Conversation with its full chronological message list."""

    messages: list[MessageResponse]


class LocationCreateRequest(BaseModel):
    """Request body for POST /api/locations."""

    name: str = Field(..., min_length=1, max_length=120)
    lat: float | None = Field(default=None, ge=-90.0, le=90.0)
    lon: float | None = Field(default=None, ge=-180.0, le=180.0)
    state: str | None = Field(default=None, max_length=120)
    country: str | None = Field(default=None, max_length=120)
    timezone: str | None = Field(default=None, max_length=64)


class LocationResponse(BaseModel):
    """Serialized saved location."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    lat: float
    lon: float
    state: str | None = None
    country: str | None = None
    timezone: str
    created_at: datetime


def _validate_iso_date(value: str) -> str:
    date_type.fromisoformat(value)
    return value


class TaskCreateRequest(BaseModel):
    """Request body for POST /api/tasks."""

    title: str = Field(..., min_length=1, max_length=200)
    date: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    time: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    location_name: str = Field(..., min_length=1, max_length=120)
    lat: float = Field(..., ge=-90.0, le=90.0)
    lon: float = Field(..., ge=-180.0, le=180.0)
    timezone: str = Field(default="UTC", min_length=1, max_length=64)
    is_outdoor: bool = True
    completed: bool = False

    @field_validator("date")
    @classmethod
    def check_valid_date(cls, value: str) -> str:
        """Ensure date is a valid calendar YYYY-MM-DD."""
        return _validate_iso_date(value)


class TaskUpdateRequest(BaseModel):
    """Request body for PATCH /api/tasks/{task_id}."""

    title: str | None = Field(default=None, min_length=1, max_length=200)
    date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    time: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    clear_time: bool = False
    location_name: str | None = Field(default=None, min_length=1, max_length=120)
    lat: float | None = Field(default=None, ge=-90.0, le=90.0)
    lon: float | None = Field(default=None, ge=-180.0, le=180.0)
    timezone: str | None = Field(default=None, min_length=1, max_length=64)
    is_outdoor: bool | None = None
    completed: bool | None = None

    @field_validator("date")
    @classmethod
    def check_valid_date(cls, value: str | None) -> str | None:
        """Ensure date is a valid calendar YYYY-MM-DD when provided."""
        if value is None:
            return None
        return _validate_iso_date(value)


class TaskWeatherVerdict(BaseModel):
    """Weather suitability verdict for an open outdoor task."""

    status: Literal["good", "risky", "avoid", "no_forecast", "weather_error"]
    label: str
    reason: str | None = None


class TaskResponse(BaseModel):
    """Serialized planner task with computed group and optional weather verdict."""

    id: int
    title: str
    date: str
    time: str | None = None
    location_name: str
    lat: float
    lon: float
    timezone: str
    is_outdoor: bool
    completed: bool
    group: Literal["overdue", "today", "upcoming", "done"]
    weather: TaskWeatherVerdict | None = None
    created_at: datetime
    updated_at: datetime
