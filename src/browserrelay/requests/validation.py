"""Validation of request destinations and headers.

These checks keep BrowserRelay from becoming an open proxy or an SSRF vector:
only explicitly permitted origins are reachable, HTTPS is required by default,
private-network destinations are rejected and browser-controlled headers cannot
be overridden.
"""

from __future__ import annotations

import asyncio
import ipaddress
import re
import socket
from urllib.parse import urlsplit, urlunsplit

from ..errors import ErrorCode, RelayError

FORBIDDEN_HEADERS = frozenset(
    {
        "accept-charset",
        "accept-encoding",
        "connection",
        "content-length",
        "cookie",
        "cookie2",
        "date",
        "dnt",
        "expect",
        "host",
        "keep-alive",
        "origin",
        "referer",
        "te",
        "trailer",
        "transfer-encoding",
        "upgrade",
        "via",
    }
)
FORBIDDEN_HEADER_PREFIXES = ("sec-", "proxy-", "access-control-request-")
_HEADER_NAME_RE = re.compile(r"^[!#$%&'*+.^_`|~0-9A-Za-z-]+$")
_DEFAULT_PORTS = {"http": 80, "https": 443}


def _invalid(message: str) -> RelayError:
    return RelayError(ErrorCode.INVALID_REQUEST, message)


def _split_origin(value: str) -> tuple[str, str, int | None]:
    parts = urlsplit(value.strip())
    scheme = parts.scheme.lower()
    if scheme not in _DEFAULT_PORTS or not parts.hostname:
        raise _invalid(f"not an http(s) URL: {value!r}")
    if parts.username is not None or parts.password is not None:
        raise _invalid("URLs must not contain credentials")
    try:
        port = parts.port
    except ValueError as exc:
        raise _invalid(f"invalid port in {value!r}") from exc
    host = parts.hostname.lower()
    try:
        host = host.encode("idna").decode("ascii")
    except UnicodeError:
        pass
    if port == _DEFAULT_PORTS[scheme]:
        port = None
    return scheme, host, port


def _format_origin(scheme: str, host: str, port: int | None) -> str:
    netloc = f"[{host}]" if ":" in host else host
    if port is not None:
        netloc = f"{netloc}:{port}"
    return f"{scheme}://{netloc}"


def origin_of(url: str) -> str:
    """Return the normalized origin (``scheme://host[:port]``) of an http(s) URL."""
    return _format_origin(*_split_origin(url))


def normalize_origin(value: str, *, require_https: bool) -> str:
    """Validate and normalize a session origin such as ``https://example.com``."""
    parts = urlsplit(value.strip())
    if parts.path not in ("", "/") or parts.query or parts.fragment:
        raise _invalid(f"an origin must not have a path, query or fragment: {value!r}")
    scheme, host, port = _split_origin(value)
    if require_https and scheme != "https":
        raise _invalid(f"origin must use https: {value!r}")
    return _format_origin(scheme, host, port)


def resolve_url(url: str, base_origin: str) -> str:
    """Resolve a path relative to the session origin, or validate an absolute URL."""
    url = url.strip()
    if url.startswith("/") and not url.startswith("//"):
        url = base_origin + url
    elif "://" not in url:
        raise _invalid("url must be absolute or a path starting with '/'")
    _split_origin(url)
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, parts.path or "/", parts.query, ""))


def redact_url(url: str) -> str:
    """Strip query string and fragment, which may carry tokens, for logging."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return "<invalid>"
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))


def is_public_address(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast


async def ensure_public_host(host: str) -> None:
    """Reject hosts that are, or resolve to, non-public addresses."""
    if host == "localhost" or host.endswith(".localhost"):
        raise RelayError(ErrorCode.ORIGIN_NOT_ALLOWED, f"private destination not allowed: {host}")
    try:
        addresses = [ipaddress.ip_address(host)]
    except ValueError:
        loop = asyncio.get_running_loop()
        try:
            infos = await loop.getaddrinfo(host, None, type=socket.SOCK_STREAM)
        except socket.gaierror as exc:
            raise RelayError(ErrorCode.UPSTREAM_ERROR, f"cannot resolve {host}: {exc}") from exc
        addresses = [ipaddress.ip_address(info[4][0].split("%", 1)[0]) for info in infos]
    for address in addresses:
        if not is_public_address(address):
            raise RelayError(
                ErrorCode.ORIGIN_NOT_ALLOWED, f"private destination not allowed: {host}"
            )


async def ensure_destination_allowed(
    url: str,
    permitted_origins: list[str],
    *,
    require_https: bool,
    allow_private_networks: bool,
) -> None:
    scheme, host, port = _split_origin(url)
    if require_https and scheme != "https":
        raise RelayError(ErrorCode.ORIGIN_NOT_ALLOWED, "only https destinations are allowed")
    origin = _format_origin(scheme, host, port)
    if origin not in permitted_origins:
        raise RelayError(ErrorCode.ORIGIN_NOT_ALLOWED, f"origin not allowed: {origin}")
    if not allow_private_networks:
        await ensure_public_host(host)


def validate_headers(headers: dict[str, str]) -> dict[str, str]:
    """Reject malformed headers and headers controlled by the browser."""
    for name, value in headers.items():
        if not _HEADER_NAME_RE.match(name):
            raise _invalid(f"invalid header name: {name!r}")
        if "\r" in value or "\n" in value or "\0" in value:
            raise _invalid(f"invalid value for header {name!r}")
        lower = name.lower()
        if lower in FORBIDDEN_HEADERS or lower.startswith(FORBIDDEN_HEADER_PREFIXES):
            raise RelayError(ErrorCode.HEADER_NOT_ALLOWED, f"header not allowed: {name}")
    return dict(headers)
