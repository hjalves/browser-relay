"""Application factory and command-line entry point."""

from __future__ import annotations

import argparse
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import __version__
from .api.routes import health, index, requests, sessions
from .api.routes.index import API_PREFIX
from .browser.manager import BrowserManager
from .config import Config, load_api_key, load_config
from .errors import ErrorCode, RelayError
from .requests.executor import RequestExecutor
from .sessions.manager import SessionManager
from .storage.database import Database
from .storage.repositories import RequestLogRepository, SessionRepository

def _error(
    status: int,
    code: str,
    message: str,
    headers: dict[str, str] | None = None,
    **extra: object,
) -> JSONResponse:
    if status == 401:
        headers = {**(headers or {}), "WWW-Authenticate": "Bearer"}
    return JSONResponse(
        status_code=status,
        content={"error": {"code": code, "message": message, **extra}},
        headers=headers,
    )


def create_app(config: Config | None = None, api_key: str | None = None) -> FastAPI:
    """Create the application. Configuration is loaded at startup when not given."""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        cfg = config or load_config()
        app.state.config = cfg
        app.state.api_key = api_key or load_api_key(cfg)

        db = Database(cfg.storage.database)
        db.connect()
        browsers = BrowserManager(cfg.browser, cfg.desktop)
        await browsers.start()
        manager = SessionManager(cfg, SessionRepository(db), browsers)
        app.state.db = db
        app.state.sessions = manager
        app.state.executor = RequestExecutor(cfg, manager, RequestLogRepository(db))
        try:
            await manager.startup()
            yield
        finally:
            await manager.shutdown()
            await browsers.stop()
            db.close()

    app = FastAPI(
        title="BrowserRelay",
        version=__version__,
        description="Human-assisted authenticated browser sessions for automated HTTP requests.",
        lifespan=lifespan,
    )

    @app.exception_handler(RelayError)
    async def relay_error_handler(_request: Request, exc: RelayError) -> JSONResponse:
        return _error(exc.status_code, exc.code.value, exc.message)

    @app.exception_handler(StarletteHTTPException)
    async def http_error_handler(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
        # Errors raised by the framework itself (unknown path, wrong method)
        codes = {404: ErrorCode.NOT_FOUND.value, 405: ErrorCode.METHOD_NOT_ALLOWED.value}
        code = codes.get(exc.status_code, f"HTTP_{exc.status_code}")
        message = exc.detail if isinstance(exc.detail, str) else "HTTP error"
        return _error(exc.status_code, code, message, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        # Leave out the offending input: it may contain secrets.
        details = [
            {"loc": list(e.get("loc", ())), "msg": e.get("msg", ""), "type": e.get("type", "")}
            for e in exc.errors()
        ]
        return _error(422, ErrorCode.INVALID_REQUEST.value, "invalid request", details=details)

    app.include_router(index.router)
    for router in (health.router, sessions.router, requests.router):
        app.include_router(router, prefix=API_PREFIX)
    return app


app = create_app()


def cli() -> None:
    parser = argparse.ArgumentParser(prog="browser-relay", description=__doc__)
    parser.add_argument("-c", "--config", help="path to config.toml")
    parser.add_argument("--host", help="override server.host")
    parser.add_argument("--port", type=int, help="override server.port")
    parser.add_argument("--log-level", default="info")
    args = parser.parse_args()

    import uvicorn

    logging.basicConfig(
        level=args.log_level.upper(), format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    cfg = load_config(args.config)
    uvicorn.run(
        create_app(cfg),
        host=args.host or cfg.server.host,
        port=args.port or cfg.server.port,
        log_level=args.log_level,
    )


if __name__ == "__main__":
    cli()
