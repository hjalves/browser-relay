"""Configuration loading (TOML file validated with Pydantic)."""

from __future__ import annotations

import logging
import os
import tomllib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

log = logging.getLogger(__name__)

DEFAULT_CONFIG_PATH = Path("/etc/browser-relay/config.toml")
CONFIG_ENV = "BROWSER_RELAY_CONFIG"
API_KEY_ENV = "BROWSER_RELAY_API_KEY"


class ConfigError(Exception):
    """Raised when the configuration or API key cannot be loaded."""


class _Section(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ServerConfig(_Section):
    host: str = "127.0.0.1"
    port: int = Field(8080, ge=1, le=65535)


class BrowserConfig(_Section):
    engine: Literal["chromium"] = "chromium"
    headless: bool = False
    profile_dir: Path = Path("/var/lib/browser-relay/browser-profiles")
    # Use a system Chromium instead of the Playwright-bundled one.
    executable_path: Path | None = None
    args: list[str] = []
    # Chromium's process sandbox. Playwright disables it by default; keep it on
    # unless the host cannot provide it (e.g. no unprivileged user namespaces).
    sandbox: bool = True
    # Request timeout (ms) used when a request does not specify one.
    default_timeout: int = Field(30_000, ge=100)
    # Upper bound (ms) for client-supplied request timeouts.
    max_timeout: int = Field(120_000, ge=100)
    # Timeout (ms) for loading a session's execution page.
    navigation_timeout: int = Field(30_000, ge=100)
    # Seconds after which a session's execution page is replaced with a fresh one,
    # releasing the memory the site's scripts accumulate (0 never replaces it).
    worker_page_max_age: int = Field(1800, ge=0)
    # Close the other pages (the one a human logged in with, pages restored from
    # the profile) when a session becomes ready.
    close_pages_when_ready: bool = True


class DesktopConfig(_Section):
    enabled: bool = True
    display: str = ":99"
    novnc_port: int = Field(6080, ge=1, le=65535)


class StorageConfig(_Section):
    database: Path = Path("/var/lib/browser-relay/browser-relay.db")


class SecurityConfig(_Section):
    api_key_file: Path | None = Path("/etc/browser-relay/api-key")
    require_https: bool = True
    # Allow destinations that resolve to loopback/private/link-local addresses.
    allow_private_networks: bool = False
    max_request_size: int = Field(1_048_576, ge=0)
    max_response_size: int = Field(10_485_760, ge=0)
    # Whether GET /health is reachable without an API key.
    public_health: bool = True


class SessionsConfig(_Section):
    # Restart sessions that were running when the service last stopped.
    restore_on_startup: bool = True
    # Seconds between background health checks (0 disables the loop).
    health_check_interval: int = Field(300, ge=0)
    # Concurrent requests executed per session.
    max_concurrent_requests: int = Field(4, ge=1)


class Config(_Section):
    server: ServerConfig = ServerConfig()
    browser: BrowserConfig = BrowserConfig()
    desktop: DesktopConfig = DesktopConfig()
    storage: StorageConfig = StorageConfig()
    security: SecurityConfig = SecurityConfig()
    sessions: SessionsConfig = SessionsConfig()


def load_config(path: str | os.PathLike[str] | None = None) -> Config:
    """Load configuration from ``path``, ``$BROWSER_RELAY_CONFIG`` or the default location.

    An explicitly requested file must exist. If no file is requested and the
    default file is missing, built-in defaults are used.
    """
    explicit = path or os.environ.get(CONFIG_ENV)
    config_path = Path(explicit) if explicit else DEFAULT_CONFIG_PATH
    if not config_path.exists():
        if explicit:
            raise ConfigError(f"configuration file not found: {config_path}")
        log.warning("no configuration file at %s; using defaults", config_path)
        return Config()
    try:
        with config_path.open("rb") as fh:
            data = tomllib.load(fh)
        return Config.model_validate(data)
    except (tomllib.TOMLDecodeError, ValidationError) as exc:
        raise ConfigError(f"invalid configuration in {config_path}: {exc}") from exc


def load_api_key(config: Config) -> str:
    """Return the API key from ``$BROWSER_RELAY_API_KEY`` or the configured key file."""
    key = os.environ.get(API_KEY_ENV, "").strip()
    if not key:
        key_file = config.security.api_key_file
        if key_file is None:
            raise ConfigError(f"no API key: set {API_KEY_ENV} or security.api_key_file")
        try:
            key = key_file.read_text().strip()
        except OSError as exc:
            raise ConfigError(f"cannot read API key file {key_file}: {exc}") from exc
    if len(key) < 16:
        raise ConfigError("API key must be at least 16 characters long")
    return key
