"""Pydantic request and response models for Phase 1 API."""

from datetime import datetime
from typing import Any
from uuid import UUID
from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    """Health check response."""

    status: str
    database: str


class ItemCreate(BaseModel):
    """Payload to create a memory item."""

    department: str = Field(..., min_length=1, max_length=50)
    kind: str = Field(..., min_length=1, max_length=50)
    title: str = Field(..., min_length=1, max_length=300)
    summary: str = ""
    content: str = ""
    tags: list[str] = Field(default_factory=list)
    labels: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ItemResponse(BaseModel):
    """Stored memory item returned by the API."""

    id: UUID
    user_id: str
    department: str
    kind: str
    title: str
    summary: str
    content: str
    state: str
    created_at: datetime
    last_touched_at: datetime
    tags: list[str]
    labels: list[str]
    compressed: bool
    drive_file_id: str | None
    metadata: dict[str, Any]
