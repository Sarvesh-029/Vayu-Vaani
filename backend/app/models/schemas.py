"""Pydantic request and response schemas for the API."""

from pydantic import BaseModel, Field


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
