"""Execution of client HTTP requests through authenticated sessions."""

from __future__ import annotations

import json
import logging
import secrets
import time

from ..browser.page import browser_fetch
from ..config import Config
from ..errors import ErrorCode, RelayError
from ..sessions.manager import SessionManager
from ..storage.repositories import RequestLog, RequestLogRepository, utcnow
from .models import ExecuteRequest, ExecuteResponse
from .validation import ensure_destination_allowed, redact_url, resolve_url, validate_headers

log = logging.getLogger(__name__)


class RequestExecutor:
    def __init__(
        self, config: Config, sessions: SessionManager, logs: RequestLogRepository
    ) -> None:
        self._config = config
        self._sessions = sessions
        self._logs = logs

    def _timeout(self, request: ExecuteRequest) -> int:
        cfg = self._config.browser
        timeout = request.timeout or cfg.default_timeout
        if timeout > cfg.max_timeout:
            raise RelayError(
                ErrorCode.INVALID_REQUEST, f"timeout exceeds the maximum of {cfg.max_timeout} ms"
            )
        return timeout

    def _body(self, request: ExecuteRequest, headers: dict[str, str]) -> str | None:
        if request.has_json:
            body = json.dumps(request.json_body, separators=(",", ":"))
            if not any(name.lower() == "content-type" for name in headers):
                headers["content-type"] = "application/json"
        else:
            body = request.body
        if body is not None and len(body.encode()) > self._config.security.max_request_size:
            raise RelayError(
                ErrorCode.REQUEST_TOO_LARGE,
                f"request body exceeds {self._config.security.max_request_size} bytes",
            )
        return body

    async def execute(self, session_id: str, request: ExecuteRequest) -> ExecuteResponse:
        record = self._sessions.get(session_id)
        execution_id = f"req_{secrets.token_hex(8)}"
        started = time.monotonic()
        logged_url = redact_url(request.url)
        status_code: int | None = None
        error_code: str | None = None
        try:
            url = resolve_url(request.url, record.origin)
            logged_url = redact_url(url)
            security = self._config.security
            await ensure_destination_allowed(
                url,
                record.permitted_origins,
                require_https=security.require_https,
                allow_private_networks=security.allow_private_networks,
            )
            headers = validate_headers(request.headers)
            body = self._body(request, headers)
            timeout = self._timeout(request)

            async with self._sessions.acquire(session_id) as (record, browser):
                try:
                    async with browser.use_worker(
                        record.origin, record.settings.start_path
                    ) as page:
                        result = await browser_fetch(
                            page,
                            url=url,
                            method=request.method,
                            headers=headers,
                            body=body,
                            timeout_ms=timeout,
                            max_response_size=security.max_response_size,
                            permitted_origins=record.permitted_origins,
                        )
                except RelayError as exc:
                    # Raised when the session page was redirected off the origin.
                    if exc.code is ErrorCode.AUTH_REQUIRED:
                        self._sessions.mark_auth_required(session_id, exc.message)
                    raise
            status_code = result.status
            return ExecuteResponse(
                execution_id=execution_id,
                status=result.status,
                status_text=result.status_text,
                url=result.url,
                redirected=result.redirected,
                headers=result.headers,
                body=result.body,
                duration_ms=int((time.monotonic() - started) * 1000),
            )
        except RelayError as exc:
            error_code = exc.code.value
            raise
        except Exception:
            error_code = ErrorCode.BROWSER_ERROR.value
            raise
        finally:
            duration_ms = int((time.monotonic() - started) * 1000)
            self._logs.add(
                RequestLog(
                    execution_id=execution_id,
                    session_id=session_id,
                    method=request.method,
                    url=logged_url,
                    status_code=status_code,
                    error_code=error_code,
                    duration_ms=duration_ms,
                    created_at=utcnow(),
                )
            )
            log.info(
                "%s session=%s %s %s -> %s (%d ms)",
                execution_id,
                session_id,
                request.method,
                logged_url,
                status_code if status_code is not None else error_code,
                duration_ms,
            )
