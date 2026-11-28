"""Execution of HTTP requests with ``fetch()`` inside an authenticated page."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Page

from ..errors import ErrorCode, RelayError

# Runs in the page. Cookies and other browser-managed state are applied by the
# browser itself (credentials: "include"); same-origin policy and CORS apply.
FETCH_SCRIPT = """
async ({url, method, headers, body, timeout, maxSize, permittedOrigins}) => {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeout);
    try {
        const resp = await fetch(url, {
            method, headers, body: body === null ? undefined : body,
            credentials: "include", redirect: "follow", cache: "no-store",
            signal: controller.signal,
        });
        const finalOrigin = resp.url ? new URL(resp.url).origin : null;
        if (finalOrigin !== null && !permittedOrigins.includes(finalOrigin)) {
            controller.abort();
            return {ok: false, error: "ORIGIN", message: `redirected to disallowed origin ${finalOrigin}`};
        }
        const chunks = [];
        let size = 0;
        if (resp.body) {
            const reader = resp.body.getReader();
            for (;;) {
                const {done, value} = await reader.read();
                if (done) break;
                size += value.byteLength;
                if (size > maxSize) {
                    controller.abort();
                    return {ok: false, error: "TOO_LARGE", message: `response exceeds ${maxSize} bytes`};
                }
                chunks.push(value);
            }
        }
        const buffer = new Uint8Array(size);
        let offset = 0;
        for (const chunk of chunks) { buffer.set(chunk, offset); offset += chunk.byteLength; }
        return {
            ok: true,
            status: resp.status,
            statusText: resp.statusText,
            url: resp.url,
            redirected: resp.redirected,
            headers: Object.fromEntries(resp.headers),
            body: new TextDecoder().decode(buffer),
        };
    } catch (e) {
        if (e && e.name === "AbortError") {
            return {ok: false, error: "TIMEOUT", message: `request timed out after ${timeout} ms`};
        }
        return {ok: false, error: "NETWORK", message: String(e) + " (network error or blocked by CORS)"};
    } finally {
        clearTimeout(timer);
    }
}
"""

_SCRIPT_ERRORS = {
    "TIMEOUT": ErrorCode.REQUEST_TIMEOUT,
    "NETWORK": ErrorCode.UPSTREAM_ERROR,
    "TOO_LARGE": ErrorCode.RESPONSE_TOO_LARGE,
    "ORIGIN": ErrorCode.ORIGIN_NOT_ALLOWED,
}

# Extra time allowed on the Python side beyond the in-page timeout.
_GRACE_SECONDS = 5.0


@dataclass(frozen=True)
class FetchResult:
    status: int
    status_text: str
    url: str
    redirected: bool
    headers: dict[str, str]
    body: str


async def browser_fetch(
    page: Page,
    *,
    url: str,
    method: str,
    headers: dict[str, str],
    body: str | None,
    timeout_ms: int,
    max_response_size: int,
    permitted_origins: list[str],
) -> FetchResult:
    params = {
        "url": url,
        "method": method,
        "headers": headers,
        "body": body,
        "timeout": timeout_ms,
        "maxSize": max_response_size,
        "permittedOrigins": permitted_origins,
    }
    try:
        raw = await asyncio.wait_for(
            page.evaluate(FETCH_SCRIPT, params), timeout=timeout_ms / 1000 + _GRACE_SECONDS
        )
    except TimeoutError as exc:
        raise RelayError(ErrorCode.REQUEST_TIMEOUT, "browser did not respond in time") from exc
    except PlaywrightError as exc:
        raise RelayError(ErrorCode.BROWSER_ERROR, f"browser execution failed: {exc.message}") from exc
    if not raw.get("ok"):
        code = _SCRIPT_ERRORS.get(raw.get("error"), ErrorCode.BROWSER_ERROR)
        raise RelayError(code, raw.get("message", "request failed"))
    return FetchResult(
        status=raw["status"],
        status_text=raw["statusText"],
        url=raw["url"],
        redirected=raw["redirected"],
        headers=raw["headers"],
        body=raw["body"],
    )
