"""Playwright lifecycle and persistent Chromium context creation."""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

from playwright.async_api import Playwright, async_playwright

from ..config import BrowserConfig, DesktopConfig
from .context import SessionBrowser

log = logging.getLogger(__name__)

DEFAULT_ARGS = [
    "--no-first-run",
    "--no-default-browser-check",
    "--hide-crash-restore-bubble",
]


class BrowserManager:
    def __init__(self, browser: BrowserConfig, desktop: DesktopConfig) -> None:
        self._config = browser
        self._desktop = desktop
        self._playwright: Playwright | None = None

    async def start(self) -> None:
        self._playwright = await async_playwright().start()

    async def stop(self) -> None:
        if self._playwright is not None:
            await self._playwright.stop()
            self._playwright = None

    def _launch_options(self) -> dict[str, Any]:
        cfg = self._config
        options: dict[str, Any] = {
            "headless": cfg.headless,
            "args": [*DEFAULT_ARGS, *([] if cfg.headless else ["--start-maximized"]), *cfg.args],
            "accept_downloads": False,
            "chromium_sandbox": cfg.sandbox,
            # Let the window size follow the desktop when a human uses it.
            "no_viewport": not cfg.headless,
        }
        if cfg.executable_path is not None:
            options["executable_path"] = str(cfg.executable_path)
        if not cfg.headless and self._desktop.enabled:
            options["env"] = {**os.environ, "DISPLAY": self._desktop.display}
        return options

    async def launch(
        self,
        session_id: str,
        profile_path: Path,
        on_close: Callable[[SessionBrowser], None],
    ) -> SessionBrowser:
        if self._playwright is None:
            raise RuntimeError("browser manager is not started")
        profile_path.mkdir(parents=True, exist_ok=True, mode=0o700)
        log.info("launching browser for session %s", session_id)
        context = await self._playwright.chromium.launch_persistent_context(
            str(profile_path), **self._launch_options()
        )
        browser = SessionBrowser(
            session_id,
            context,
            self._config.navigation_timeout,
            worker_max_age=self._config.worker_page_max_age,
        )
        context.on("close", lambda _ctx: on_close(browser))
        return browser
