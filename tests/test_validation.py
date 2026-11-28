"""Unit tests for destination and header validation (no browser needed)."""

import pytest

from browser_relay.errors import ErrorCode, RelayError
from browser_relay.requests.validation import (
    ensure_destination_allowed,
    normalize_origin,
    redact_url,
    resolve_url,
    validate_headers,
)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("https://Example.COM", "https://example.com"),
        ("https://example.com/", "https://example.com"),
        ("https://example.com:443", "https://example.com"),
        ("https://example.com:8443", "https://example.com:8443"),
        ("http://127.0.0.1:8080", "http://127.0.0.1:8080"),
        ("https://[::1]:9000", "https://[::1]:9000"),
    ],
)
def test_normalize_origin(value: str, expected: str) -> None:
    assert normalize_origin(value, require_https=False) == expected


@pytest.mark.parametrize(
    "value",
    [
        "https://example.com/path",
        "https://example.com?q=1",
        "https://user:pass@example.com",
        "ftp://example.com",
        "example.com",
        "https://example.com:99999",
    ],
)
def test_normalize_origin_invalid(value: str) -> None:
    with pytest.raises(RelayError) as exc:
        normalize_origin(value, require_https=False)
    assert exc.value.code is ErrorCode.INVALID_REQUEST


def test_normalize_origin_requires_https() -> None:
    with pytest.raises(RelayError):
        normalize_origin("http://example.com", require_https=True)


def test_resolve_url() -> None:
    base = "https://example.com"
    assert resolve_url("/api?x=1", base) == "https://example.com/api?x=1"
    assert resolve_url("https://other.example/a#frag", base) == "https://other.example/a"
    assert resolve_url("https://example.com", base) == "https://example.com/"
    for bad in ("api", "//evil.example/x", "javascript:alert(1)", "file:///etc/passwd"):
        with pytest.raises(RelayError):
            resolve_url(bad, base)


def test_redact_url() -> None:
    assert redact_url("https://example.com/a?token=x#f") == "https://example.com/a"


async def _allowed(url: str, origins: list[str], **kw: bool) -> None:
    opts = {"require_https": True, "allow_private_networks": False} | kw
    await ensure_destination_allowed(url, origins, **opts)


async def test_destination_allowlist() -> None:
    await _allowed("https://8.8.8.8/x", ["https://8.8.8.8"])
    with pytest.raises(RelayError) as exc:
        await _allowed("https://1.1.1.1/x", ["https://8.8.8.8"])
    assert exc.value.code is ErrorCode.ORIGIN_NOT_ALLOWED


async def test_https_required() -> None:
    with pytest.raises(RelayError) as exc:
        await _allowed("http://8.8.8.8/x", ["http://8.8.8.8"])
    assert exc.value.code is ErrorCode.ORIGIN_NOT_ALLOWED


@pytest.mark.parametrize(
    "origin",
    [
        "https://localhost",
        "https://app.localhost",
        "https://127.0.0.1",
        "https://10.1.2.3",
        "https://192.168.1.1",
        "https://169.254.169.254",
        "https://100.64.0.1",
        "https://[::1]",
        "https://[::ffff:127.0.0.1]",
        "https://[fd00::1]",
    ],
)
async def test_private_destinations_blocked(origin: str) -> None:
    with pytest.raises(RelayError) as exc:
        await _allowed(origin + "/", [origin])
    assert exc.value.code is ErrorCode.ORIGIN_NOT_ALLOWED
    await _allowed(origin + "/", [origin], allow_private_networks=True)


def test_validate_headers() -> None:
    assert validate_headers({"Accept": "application/json", "X-Api": "1"}) == {
        "Accept": "application/json",
        "X-Api": "1",
    }
    for name in ("Cookie", "HOST", "sec-ch-ua", "Proxy-Authorization", "Transfer-Encoding"):
        with pytest.raises(RelayError) as exc:
            validate_headers({name: "x"})
        assert exc.value.code is ErrorCode.HEADER_NOT_ALLOWED
    with pytest.raises(RelayError) as exc:
        validate_headers({"Bad Name": "x"})
    assert exc.value.code is ErrorCode.INVALID_REQUEST
