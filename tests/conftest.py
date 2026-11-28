"""Shared fixtures: local upstream test servers and a BrowserRelay app instance.

Tests never contact third-party websites. Two local HTTP servers act as two
different origins; "human authentication" is simulated by visiting /login in
the session's browser, which sets a cookie.
"""

from __future__ import annotations

import json
import os
import shutil
import threading
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi import FastAPI

from browser_relay.config import (
    BrowserConfig,
    Config,
    DesktopConfig,
    SecurityConfig,
    SessionsConfig,
    StorageConfig,
)
from browser_relay.main import create_app

API_KEY = "test-api-key-0123456789"
AUTH = {"Authorization": f"Bearer {API_KEY}"}


class UpstreamHandler(BaseHTTPRequestHandler):
    other_origin = ""  # set per server

    def log_message(self, *_args: object) -> None:
        pass

    def _send(self, status: int, body: bytes = b"", headers: dict[str, str] | None = None,
              content_type: str = "text/plain") -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status: int, data: object, headers: dict[str, str] | None = None) -> None:
        self._send(status, json.dumps(data).encode(), headers, "application/json")

    def _cookies(self) -> dict[str, str]:
        cookies = {}
        for part in self.headers.get("Cookie", "").split(";"):
            if "=" in part:
                name, value = part.strip().split("=", 1)
                cookies[name] = value
        return cookies

    def _handle(self) -> None:
        parts = urlsplit(self.path)
        query = parse_qs(parts.query)
        path = parts.path
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length).decode() if length else ""

        if path == "/":
            self._send(200, b"<html><body>home</body></html>", content_type="text/html")
        elif path == "/login":
            self._send(200, b"<html>logged in</html>", {"Set-Cookie": "auth=1; Path=/; Max-Age=3600"},
                       "text/html")
        elif path == "/logout":
            self._send(200, b"<html>bye</html>",
                       {"Set-Cookie": "auth=; Path=/; Max-Age=0"}, "text/html")
        elif path == "/protected":
            if self._cookies().get("auth") == "1":
                self._json(200, {"ok": True})
            else:
                self._json(403, {"ok": False})
        elif path == "/echo":
            self._json(200, {
                "method": self.command,
                "path": path,
                "query": parts.query,
                "headers": {k.lower(): v for k, v in self.headers.items()},
                "body": body,
            })
        elif path == "/cors-echo":
            origin = self.headers.get("Origin", "")
            self._json(200, {"method": self.command, "cookies": self._cookies()}, {
                "Access-Control-Allow-Origin": origin,
                "Access-Control-Allow-Credentials": "true",
            })
        elif path == "/redirect-same":
            self._send(302, headers={"Location": "/echo"})
        elif path == "/redirect-other":
            self._send(302, headers={"Location": f"{self.other_origin}/cors-echo"})
        elif path == "/big":
            self._send(200, b"a" * int(query.get("size", ["0"])[0]))
        elif path == "/slow":
            time.sleep(int(query.get("ms", ["1000"])[0]) / 1000)
            self._send(200, b"slow")
        elif path.startswith("/status/"):
            self._json(int(path.rsplit("/", 1)[1]), {"status": path})
        else:
            self._json(404, {"error": "not found"})

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = do_HEAD = _handle


@dataclass
class Upstreams:
    main: str
    other: str


def _serve(other_origin_ref: list[str]) -> tuple[ThreadingHTTPServer, str]:
    handler = type("Handler", (UpstreamHandler,), {})
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


@pytest.fixture(scope="session")
def upstreams() -> Upstreams:
    main_server, main = _serve([])
    other_server, other = _serve([])
    main_server.RequestHandlerClass.other_origin = other
    other_server.RequestHandlerClass.other_origin = main
    yield Upstreams(main=main, other=other)
    main_server.shutdown()
    other_server.shutdown()


def _chromium() -> Path | None:
    path = os.environ.get("BROWSER_RELAY_TEST_CHROMIUM") or shutil.which("chromium")
    return Path(path) if path else None


@pytest.fixture
def config(tmp_path: Path) -> Config:
    return Config(
        browser=BrowserConfig(
            headless=True,
            profile_dir=tmp_path / "browser-profiles",
            executable_path=_chromium(),
            default_timeout=5_000,
            max_timeout=20_000,
            navigation_timeout=5_000,
        ),
        desktop=DesktopConfig(enabled=False),
        storage=StorageConfig(database=tmp_path / "browser-relay.db"),
        # The upstream test servers are plain HTTP on 127.0.0.1.
        security=SecurityConfig(
            api_key_file=None,
            require_https=False,
            allow_private_networks=True,
            max_response_size=64 * 1024,
            max_request_size=16 * 1024,
        ),
        sessions=SessionsConfig(health_check_interval=0),
    )


@dataclass
class Relay:
    app: FastAPI
    client: httpx.AsyncClient


RelayFactory = Callable[[Config], "asynccontextmanager[Relay]"]


@asynccontextmanager
async def run_relay(config: Config) -> AsyncIterator[Relay]:
    app = create_app(config, api_key=API_KEY)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://relay/api/v1", headers=AUTH, timeout=60
        ) as client:
            yield Relay(app, client)


@pytest.fixture
async def relay(config: Config) -> AsyncIterator[Relay]:
    async with run_relay(config) as r:
        yield r


async def human_visit(relay: Relay, session_id: str, url: str) -> None:
    """Simulate a human using the session's browser."""
    browser = relay.app.state.sessions.browser(session_id)
    assert browser is not None, "session is not running"
    page = await browser.context.new_page()
    await page.goto(url)
    await page.close()
