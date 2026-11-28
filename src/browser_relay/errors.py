"""BrowserRelay error codes and the exception that carries them."""

from __future__ import annotations

from enum import StrEnum


class ErrorCode(StrEnum):
    UNAUTHORIZED = "UNAUTHORIZED"
    NOT_FOUND = "NOT_FOUND"
    METHOD_NOT_ALLOWED = "METHOD_NOT_ALLOWED"
    INVALID_REQUEST = "INVALID_REQUEST"
    HEADER_NOT_ALLOWED = "HEADER_NOT_ALLOWED"
    REQUEST_TOO_LARGE = "REQUEST_TOO_LARGE"
    SESSION_EXISTS = "SESSION_EXISTS"
    PROFILE_EXISTS = "PROFILE_EXISTS"
    SESSION_NOT_FOUND = "SESSION_NOT_FOUND"
    SESSION_NOT_READY = "SESSION_NOT_READY"
    AUTH_REQUIRED = "AUTH_REQUIRED"
    REQUEST_TIMEOUT = "REQUEST_TIMEOUT"
    ORIGIN_NOT_ALLOWED = "ORIGIN_NOT_ALLOWED"
    RESPONSE_TOO_LARGE = "RESPONSE_TOO_LARGE"
    BROWSER_ERROR = "BROWSER_ERROR"
    UPSTREAM_ERROR = "UPSTREAM_ERROR"


HTTP_STATUS: dict[ErrorCode, int] = {
    ErrorCode.UNAUTHORIZED: 401,
    ErrorCode.NOT_FOUND: 404,
    ErrorCode.METHOD_NOT_ALLOWED: 405,
    ErrorCode.INVALID_REQUEST: 422,
    ErrorCode.HEADER_NOT_ALLOWED: 400,
    ErrorCode.REQUEST_TOO_LARGE: 413,
    ErrorCode.SESSION_EXISTS: 409,
    ErrorCode.PROFILE_EXISTS: 409,
    ErrorCode.SESSION_NOT_FOUND: 404,
    ErrorCode.SESSION_NOT_READY: 409,
    ErrorCode.AUTH_REQUIRED: 409,
    ErrorCode.REQUEST_TIMEOUT: 504,
    ErrorCode.ORIGIN_NOT_ALLOWED: 403,
    ErrorCode.RESPONSE_TOO_LARGE: 502,
    ErrorCode.BROWSER_ERROR: 500,
    ErrorCode.UPSTREAM_ERROR: 502,
}


class RelayError(Exception):
    """An error reported to API clients with a BrowserRelay error code."""

    def __init__(self, code: ErrorCode, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message

    @property
    def status_code(self) -> int:
        return HTTP_STATUS[self.code]
