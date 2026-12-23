"""Pydantic request and response schemas for the API."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class ChatRequest(BaseModel):
    """Request body for POST /api/chat."""

    session_id: str = Field(..., min_length=1, max_length=128, description="Client session ID.")
    message: str = Field(..., min_length=1, max_length=2000, description="User weather question.")


class ChatResponse(BaseModel):
    """Response body for POST /api/chat."""

    reply: str
    tools_used: list[str]
    sources: list[str]
    timestamp: str


class ChatHistoryMessage(BaseModel):
    """Serialized chat message returned by GET /api/chat/{session_id}."""

    id: int
    role: str
    content: str
    tools_used: list[str]
    sources: list[str]
    timestamp: str
    created_at: datetime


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
