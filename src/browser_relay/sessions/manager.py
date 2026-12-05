"""Session lifecycle: creation, start/stop, health checks and recovery."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import shutil
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path

from ..browser.context import SessionBrowser
from ..browser.manager import BrowserManager
from ..browser.page import browser_fetch
from ..config import Config
from ..errors import ErrorCode, RelayError
from ..requests.validation import ensure_destination_allowed, normalize_origin, resolve_url
from ..storage.repositories import SessionRepository, utcnow
from .models import SessionCreate, SessionRecord, SessionSettings
from .states import SessionState

log = logging.getLogger(__name__)


@dataclass
class _Runtime:
    semaphore: asyncio.Semaphore
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    browser: SessionBrowser | None = None


class SessionManager:
    def __init__(self, config: Config, repo: SessionRepository, browsers: BrowserManager) -> None:
        self._config = config
        self._repo = repo
        self._browsers = browsers
        self._runtimes: dict[str, _Runtime] = {}
        self._health_task: asyncio.Task[None] | None = None

    # -- queries -----------------------------------------------------------

    def get(self, session_id: str) -> SessionRecord:
        record = self._repo.get(session_id)
        if record is None:
            raise RelayError(ErrorCode.SESSION_NOT_FOUND, f"session not found: {session_id}")
        return record

    def list(self) -> list[SessionRecord]:
        return self._repo.list()

    def browser(self, session_id: str) -> SessionBrowser | None:
        runtime = self._runtimes.get(session_id)
        return runtime.browser if runtime else None

    def is_running(self, session_id: str) -> bool:
        browser = self.browser(session_id)
        return browser is not None and not browser.closed

    # -- internals ---------------------------------------------------------

    def _runtime(self, session_id: str) -> _Runtime:
        runtime = self._runtimes.get(session_id)
        if runtime is None:
            runtime = _Runtime(asyncio.Semaphore(self._config.sessions.max_concurrent_requests))
            self._runtimes[session_id] = runtime
        return runtime

    def _set_status(self, session_id: str, status: SessionState, **fields: object) -> None:
        self._repo.update(session_id, status=status, **fields)

    def _on_browser_closed(self, session_id: str, browser: SessionBrowser) -> None:
        runtime = self._runtimes.get(session_id)
        if runtime is not None and runtime.browser is browser:
            runtime.browser = None
        if browser.closing:
            return
        log.warning("browser for session %s closed unexpectedly", session_id)
        if self._repo.get(session_id) is not None:
            self._set_status(
                session_id, SessionState.ERROR, last_error="browser closed unexpectedly"
            )

    async def _check_destination(self, record: SessionRecord, url: str) -> None:
        security = self._config.security
        await ensure_destination_allowed(
            url,
            record.permitted_origins,
            require_https=security.require_https,
            allow_private_networks=security.allow_private_networks,
        )

    # -- lifecycle ---------------------------------------------------------

    async def create(self, request: SessionCreate) -> SessionRecord:
        require_https = self._config.security.require_https
        origin = normalize_origin(request.origin, require_https=require_https)
        allowed = [normalize_origin(o, require_https=require_https) for o in request.allowed_origins]
        settings = SessionSettings(
            allowed_origins=[o for o in dict.fromkeys(allowed) if o != origin],
            start_path=request.start_path,
            health_check=request.health_check,
        )
        now = utcnow()
        record = SessionRecord(
            id=request.id,
            origin=origin,
            status=SessionState.STOPPED,
            profile_path=self._config.browser.profile_dir / request.id,
            settings=settings,
            created_at=now,
            updated_at=now,
        )
        await self._check_destination(record, resolve_url(record.health_check.url, origin))
        if self._repo.get(request.id) is not None:
            raise RelayError(ErrorCode.SESSION_EXISTS, f"session already exists: {request.id}")
        if self._profile_exists(record.profile_path) and not request.reuse_profile:
            raise RelayError(
                ErrorCode.PROFILE_EXISTS,
                f"a browser profile for {request.id!r} is left from a deleted session and may hold"
                " its logins; set reuse_profile to use it, or pick another id",
            )
        if not self._repo.insert(record):
            raise RelayError(ErrorCode.SESSION_EXISTS, f"session already exists: {request.id}")
        log.info("created session %s for %s", record.id, record.origin)
        return record

    async def start(self, session_id: str) -> SessionRecord:
        runtime = self._runtime(session_id)
        async with runtime.lock:
            record = self.get(session_id)
            if runtime.browser is not None and not runtime.browser.closed:
                return record
            self._set_status(session_id, SessionState.STARTING, last_error=None)
            try:
                browser = await self._browsers.launch(
                    session_id,
                    record.profile_path,
                    on_close=partial(self._on_browser_closed, session_id),
                )
            except Exception as exc:
                log.exception("failed to launch browser for session %s", session_id)
                self._set_status(session_id, SessionState.ERROR, last_error=str(exc))
                raise RelayError(ErrorCode.BROWSER_ERROR, f"failed to launch browser: {exc}") from exc
            runtime.browser = browser
            self._set_status(session_id, SessionState.AUTH_REQUIRED)
            await self._check_locked(self.get(session_id), browser)
            return self.get(session_id)

    async def stop(self, session_id: str) -> SessionRecord:
        runtime = self._runtime(session_id)
        async with runtime.lock:
            self.get(session_id)
            browser, runtime.browser = runtime.browser, None
            if browser is not None:
                await browser.close()
            self._set_status(session_id, SessionState.STOPPED)
            log.info("stopped session %s", session_id)
            return self.get(session_id)

    @staticmethod
    def _profile_exists(path: Path) -> bool:
        return path.is_dir() and any(path.iterdir())

    async def delete(self, session_id: str, *, keep_profile: bool = False) -> None:
        """Stop and unregister a session and, unless kept, delete its browser profile."""
        record = await self.stop(session_id)
        self._repo.delete(session_id)
        self._runtimes.pop(session_id, None)
        if not keep_profile:
            profile_root = self._config.browser.profile_dir.resolve()
            profile = record.profile_path.resolve()
            if profile.parent == profile_root:
                shutil.rmtree(profile, ignore_errors=True)
            else:
                log.warning("not purging profile outside %s: %s", profile_root, profile)
        log.info("deleted session %s", session_id)

    async def authenticate(self, session_id: str) -> SessionRecord:
        """Start the session if needed and open its origin for a human to log in."""
        record = await self.start(session_id)
        runtime = self._runtime(session_id)
        async with runtime.lock:
            if runtime.browser is None:
                raise RelayError(ErrorCode.SESSION_NOT_READY, "session browser is not running")
            if self._config.browser.headless:
                log.warning("session %s: browser is headless; nobody can authenticate", session_id)
            await runtime.browser.open_auth_page(record.origin + record.settings.start_path)
        return self.get(session_id)

    async def check(self, session_id: str) -> SessionRecord:
        runtime = self._runtime(session_id)
        async with runtime.lock:
            record = self.get(session_id)
            if runtime.browser is None or runtime.browser.closed:
                raise RelayError(
                    ErrorCode.SESSION_NOT_READY, f"session is {record.status}; start it first"
                )
            await self._check_locked(record, runtime.browser)
            return self.get(session_id)

    async def _check_locked(self, record: SessionRecord, browser: SessionBrowser) -> None:
        health = record.health_check
        cfg = self._config
        error: str | None = None
        try:
            url = resolve_url(health.url, record.origin)
            await self._check_destination(record, url)
            async with browser.use_worker(record.origin, record.settings.start_path) as page:
                result = await browser_fetch(
                    page,
                    url=url,
                    method=health.method,
                    headers={},
                    body=None,
                    timeout_ms=health.timeout or cfg.browser.default_timeout,
                    max_response_size=cfg.security.max_response_size,
                    permitted_origins=record.permitted_origins,
                )
        except RelayError as exc:
            if browser.closed:
                return  # the close handler records the failure
            error = exc.message
            status = (
                SessionState.AUTH_REQUIRED
                if exc.code in (ErrorCode.AUTH_REQUIRED, ErrorCode.ORIGIN_NOT_ALLOWED)
                else SessionState.DEGRADED
            )
        else:
            if result.status in health.expect_status:
                status = SessionState.READY
            elif result.status in health.auth_required_status:
                status = SessionState.AUTH_REQUIRED
                error = f"health check returned HTTP {result.status}"
            else:
                status = SessionState.DEGRADED
                error = f"health check returned unexpected HTTP {result.status}"

        now = utcnow()
        fields: dict[str, object] = {"last_health_check_at": now, "last_error": error}
        if status is SessionState.READY and record.status not in (
            SessionState.READY,
            SessionState.DEGRADED,
        ):
            fields["last_authenticated_at"] = now
        self._set_status(record.id, status, **fields)
        if status is not record.status:
            log.info("session %s: %s -> %s", record.id, record.status, status)
            if status is SessionState.READY and cfg.browser.close_pages_when_ready:
                await browser.close_other_pages()

    def mark_auth_required(self, session_id: str, reason: str) -> None:
        self._set_status(session_id, SessionState.AUTH_REQUIRED, last_error=reason)

    @contextlib.asynccontextmanager
    async def acquire(self, session_id: str) -> AsyncIterator[tuple[SessionRecord, SessionBrowser]]:
        """Reserve a request slot on a READY session."""
        record = self.get(session_id)
        runtime = self._runtime(session_id)
        if record.status is SessionState.AUTH_REQUIRED:
            raise RelayError(ErrorCode.AUTH_REQUIRED, "session requires human authentication")
        browser = runtime.browser
        if record.status is not SessionState.READY or browser is None or browser.closed:
            raise RelayError(ErrorCode.SESSION_NOT_READY, f"session is {record.status}")
        async with runtime.semaphore:
            yield record, browser

    # -- service startup/shutdown -------------------------------------------

    async def startup(self) -> None:
        records = [r for r in self.list() if r.status is not SessionState.STOPPED]
        if self._config.sessions.restore_on_startup:
            results = await asyncio.gather(
                *(self.start(r.id) for r in records), return_exceptions=True
            )
            for record, result in zip(records, results):
                if isinstance(result, BaseException):
                    log.error("failed to restore session %s: %s", record.id, result)
        else:
            for record in records:
                self._set_status(record.id, SessionState.STOPPED)
        if self._config.sessions.health_check_interval > 0:
            self._health_task = asyncio.create_task(self._health_loop())

    async def shutdown(self) -> None:
        """Close all browsers, keeping session states so they are restored on startup."""
        if self._health_task is not None:
            self._health_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._health_task
            self._health_task = None
        for runtime in self._runtimes.values():
            browser, runtime.browser = runtime.browser, None
            if browser is not None:
                await browser.close()

    async def _health_loop(self) -> None:
        interval = self._config.sessions.health_check_interval
        while True:
            await asyncio.sleep(interval)
            for record in self.list():
                try:
                    if self.is_running(record.id):
                        await self.check(record.id)
                    elif record.status is SessionState.ERROR:
                        log.info("attempting to recover session %s", record.id)
                        await self.start(record.id)
                except RelayError as exc:
                    log.warning("health check for session %s failed: %s", record.id, exc.message)
                except Exception:
                    log.exception("health check for session %s failed", record.id)
