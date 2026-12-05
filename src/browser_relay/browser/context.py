"""A running persistent browser context belonging to one session."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import AsyncIterator

from playwright.async_api import BrowserContext, Page
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from ..errors import ErrorCode, RelayError
from ..requests.validation import origin_of

log = logging.getLogger(__name__)


def _page_origin(page: Page) -> str | None:
    try:
        return origin_of(page.url)
    except RelayError:
        return None


class SessionBrowser:
    """Wraps a persistent Chromium context.

    Two kinds of pages are used:

    * the *auth page*, which a human uses through the remote desktop, and
    * the *worker page*, a page on the session origin in which requests are
      executed with ``fetch()``.

    The worker page keeps running the site's own scripts for as long as it is
    open, and long-lived pages of large sites grow to hundreds of megabytes. It
    is therefore replaced with a fresh page once it is ``worker_max_age``
    seconds old; the old page is closed when the requests still using it end.
    Cookies and other storage belong to the context, so this keeps the login.
    """

    def __init__(
        self,
        session_id: str,
        context: BrowserContext,
        navigation_timeout: int,
        worker_max_age: float = 0,
    ) -> None:
        self.session_id = session_id
        self.context = context
        self.navigation_timeout = navigation_timeout
        self.worker_max_age = worker_max_age
        self.closing = False
        self.closed = False
        self._worker: Page | None = None
        self._worker_opened = 0.0
        self._users: dict[Page, int] = {}
        self._auth_page: Page | None = None
        self._lock = asyncio.Lock()
        context.on("close", self._mark_closed)

    def _mark_closed(self, _context: BrowserContext) -> None:
        self.closed = True

    async def _close_page(self, page: Page) -> None:
        try:
            await page.close()
        except PlaywrightError as exc:
            log.debug("session %s: error closing page: %s", self.session_id, exc)

    def _worker_expired(self) -> bool:
        return (
            self.worker_max_age > 0
            and time.monotonic() - self._worker_opened >= self.worker_max_age
        )

    @contextlib.asynccontextmanager
    async def use_worker(self, origin: str, start_path: str) -> AsyncIterator[Page]:
        """Yield a page whose document is on ``origin``, for the duration of one use."""
        page = await self._acquire_worker(origin, start_path)
        try:
            yield page
        finally:
            remaining = self._users[page] - 1
            if remaining:
                self._users[page] = remaining
            else:
                del self._users[page]
                if page is not self._worker:  # replaced while in use
                    await self._close_page(page)

    async def _acquire_worker(self, origin: str, start_path: str) -> Page:
        async with self._lock:
            if self.closed:
                raise RelayError(ErrorCode.BROWSER_ERROR, "browser context is closed")
            page = self._worker
            retired: Page | None = None
            if page is not None and not page.is_closed() and self._worker_expired():
                log.info("session %s: replacing the worker page", self.session_id)
                retired, self._worker, page = page, None, None
            try:
                if page is None or page.is_closed():
                    page = await self.context.new_page()
                    self._worker = page
                    self._worker_opened = time.monotonic()
                # Close the old page only once the new one exists, so the window
                # always has a page. One still in use is closed when its use ends.
                if retired is not None and retired not in self._users:
                    await self._close_page(retired)
                if _page_origin(page) != origin:
                    await page.goto(
                        origin + start_path,
                        wait_until="domcontentloaded",
                        timeout=self.navigation_timeout,
                    )
            except PlaywrightTimeoutError as exc:
                raise RelayError(
                    ErrorCode.REQUEST_TIMEOUT, "timed out loading the session page"
                ) from exc
            except PlaywrightError as exc:
                if self.closed:
                    raise RelayError(ErrorCode.BROWSER_ERROR, "browser context is closed") from exc
                raise RelayError(
                    ErrorCode.UPSTREAM_ERROR, f"failed to load the session page: {exc.message}"
                ) from exc
            current = _page_origin(page)
            if current != origin:
                raise RelayError(
                    ErrorCode.AUTH_REQUIRED,
                    f"session page was redirected to {current or page.url}",
                )
            self._users[page] = self._users.get(page, 0) + 1
            return page

    async def close_other_pages(self) -> None:
        """Close every page except the worker page and pages still in use.

        Used once a session is authenticated: the page a human logged in with
        (and any page Chromium restored from the profile) is no longer needed.
        """
        async with self._lock:
            for page in list(self.context.pages):
                if page is self._worker or page in self._users or page.is_closed():
                    continue
                await self._close_page(page)
            self._auth_page = None

    async def open_auth_page(self, url: str) -> None:
        """Open ``url`` in a foreground tab for a human to authenticate."""
        page = self._auth_page
        try:
            if page is None or page.is_closed():
                page = next(
                    (p for p in self.context.pages if p is not self._worker and not p.is_closed()),
                    None,
                ) or await self.context.new_page()
                self._auth_page = page
            await page.goto(url, wait_until="commit", timeout=self.navigation_timeout)
            await page.bring_to_front()
        except PlaywrightError as exc:
            raise RelayError(
                ErrorCode.BROWSER_ERROR, f"failed to open authentication page: {exc.message}"
            ) from exc

    async def close(self) -> None:
        self.closing = True
        if self.closed:
            return
        try:
            await self.context.close()
        except PlaywrightError as exc:
            log.warning("error closing browser for session %s: %s", self.session_id, exc)
        self.closed = True
