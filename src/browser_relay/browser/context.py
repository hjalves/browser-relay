"""A running persistent browser context belonging to one session."""

from __future__ import annotations

import asyncio
import logging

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
    """

    def __init__(self, session_id: str, context: BrowserContext, navigation_timeout: int) -> None:
        self.session_id = session_id
        self.context = context
        self.navigation_timeout = navigation_timeout
        self.closing = False
        self.closed = False
        self._worker: Page | None = None
        self._auth_page: Page | None = None
        self._lock = asyncio.Lock()
        context.on("close", self._mark_closed)

    def _mark_closed(self, _context: BrowserContext) -> None:
        self.closed = True

    async def worker_page(self, origin: str, start_path: str) -> Page:
        """Return a page whose document is on ``origin``, navigating if needed."""
        async with self._lock:
            if self.closed:
                raise RelayError(ErrorCode.BROWSER_ERROR, "browser context is closed")
            page = self._worker
            try:
                if page is None or page.is_closed():
                    page = await self.context.new_page()
                    self._worker = page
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
            return page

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
