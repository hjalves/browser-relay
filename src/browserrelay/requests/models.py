"""Request execution models."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Method = Literal["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"]


class ExecuteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    method: Method = "GET"
    url: str = Field(min_length=1, max_length=8192, description="Absolute URL or path")
    headers: dict[str, str] = {}
    json_body: Any = Field(None, alias="json", description="JSON request body")
    body: str | None = Field(None, description="Raw request body")
    timeout: int | None = Field(None, ge=1, description="Timeout in milliseconds")

    @property
    def has_json(self) -> bool:
        return "json_body" in self.model_fields_set

    @model_validator(mode="after")
    def _check_body(self) -> ExecuteRequest:
        if self.has_json and self.body is not None:
            raise ValueError("'json' and 'body' are mutually exclusive")
        if self.method in ("GET", "HEAD") and (self.has_json or self.body is not None):
            raise ValueError(f"{self.method} requests cannot have a body")
        return self


class ExecuteResponse(BaseModel):
    execution_id: str
    status: int
    status_text: str
    url: str = Field(description="Final URL after redirects")
    redirected: bool
    headers: dict[str, str]
    body: str
    duration_ms: int
