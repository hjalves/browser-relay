"""API response schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel

from ..sessions.models import HealthCheck, SessionRecord
from ..sessions.states import SessionState


class SessionResponse(BaseModel):
    id: str
    status: SessionState
    origin: str
    allowed_origins: list[str]
    start_path: str
    health_check: HealthCheck
    browser: str
    persistent: bool
    running: bool
    authenticated: bool
    created_at: datetime
    updated_at: datetime
    last_authenticated_at: datetime | None
    last_health_check_at: datetime | None
    last_error: str | None

    @classmethod
    def from_record(cls, record: SessionRecord, *, running: bool) -> SessionResponse:
        return cls(
            id=record.id,
            status=record.status,
            origin=record.origin,
            allowed_origins=record.settings.allowed_origins,
            start_path=record.settings.start_path,
            health_check=record.health_check,
            browser="chromium",
            persistent=True,
            running=running,
            authenticated=record.status is SessionState.READY,
            created_at=record.created_at,
            updated_at=record.updated_at,
            last_authenticated_at=record.last_authenticated_at,
            last_health_check_at=record.last_health_check_at,
            last_error=record.last_error,
        )


class IndexResponse(BaseModel):
    name: str
    api: str
    docs: str
    health: str


class HealthResponse(BaseModel):
    status: str


class VersionResponse(BaseModel):
    name: str
    version: str


class ErrorBody(BaseModel):
    code: str
    message: str
    details: list[dict[str, Any]] | None = None


class ErrorResponse(BaseModel):
    error: ErrorBody
