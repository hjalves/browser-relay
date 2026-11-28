"""Session data models."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .states import SessionState

SESSION_ID_PATTERN = r"^[a-z0-9][a-z0-9._-]{0,63}$"


class HealthCheck(BaseModel):
    """How to decide whether a session is authenticated.

    The check is an HTTP request executed inside the session's browser. It
    should target a resource that only succeeds for an authenticated user.
    """

    model_config = ConfigDict(extra="forbid")

    url: str = Field("/", description="Absolute URL or path relative to the session origin")
    method: Literal["GET", "HEAD"] = "GET"
    expect_status: list[int] = Field([200], min_length=1)
    auth_required_status: list[int] = [401, 403]
    timeout: int | None = Field(None, ge=100, description="Timeout in milliseconds")


def _check_path(value: str) -> str:
    if not value.startswith("/") or value.startswith("//"):
        raise ValueError("must be a path starting with '/'")
    return value


class SessionSettings(BaseModel):
    """Per-session configuration stored alongside the session metadata."""

    model_config = ConfigDict(extra="forbid")

    allowed_origins: list[str] = Field(
        [], description="Additional origins requests may target (subject to CORS)"
    )
    start_path: str = Field(
        "/", description="Path opened for authentication and used as the execution page"
    )
    health_check: HealthCheck | None = None

    _validate_start_path = field_validator("start_path")(_check_path)


class SessionCreate(SessionSettings):
    id: str = Field(pattern=SESSION_ID_PATTERN)
    origin: str
    reuse_profile: bool = Field(
        False,
        description="Use a browser profile left behind by a session deleted with keep_profile=true",
    )


class SessionRecord(BaseModel):
    id: str
    origin: str
    status: SessionState
    profile_path: Path
    settings: SessionSettings
    created_at: datetime
    updated_at: datetime
    last_authenticated_at: datetime | None = None
    last_health_check_at: datetime | None = None
    last_error: str | None = None

    @property
    def permitted_origins(self) -> list[str]:
        return [self.origin, *self.settings.allowed_origins]

    @property
    def health_check(self) -> HealthCheck:
        return self.settings.health_check or HealthCheck(url=self.settings.start_path)
