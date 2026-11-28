"""FastAPI dependencies."""

from __future__ import annotations

import secrets

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from ..errors import ErrorCode, RelayError
from ..requests.executor import RequestExecutor
from ..sessions.manager import SessionManager

bearer_scheme = HTTPBearer(auto_error=False)


def check_api_key(request: Request, credentials: HTTPAuthorizationCredentials | None) -> None:
    expected: str = request.app.state.api_key
    if credentials is None or not secrets.compare_digest(
        credentials.credentials.encode(), expected.encode()
    ):
        raise RelayError(ErrorCode.UNAUTHORIZED, "missing or invalid API key")


async def require_api_key(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> None:
    check_api_key(request, credentials)


def get_sessions(request: Request) -> SessionManager:
    return request.app.state.sessions


def get_executor(request: Request) -> RequestExecutor:
    return request.app.state.executor
