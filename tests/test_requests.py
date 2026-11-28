import json
from collections.abc import AsyncIterator

import pytest

from browser_relay.storage.repositories import RequestLogRepository

from .conftest import Relay, Upstreams


@pytest.fixture
async def ready(relay: Relay, upstreams: Upstreams) -> AsyncIterator[Relay]:
    resp = await relay.client.post("/sessions", json={"id": "site", "origin": upstreams.main})
    assert resp.status_code == 201
    assert (await relay.client.post("/sessions/site/start")).json()["status"] == "ready"
    yield relay


async def _execute(relay: Relay, **body: object):
    return await relay.client.post("/sessions/site/requests", json=body)


def _echo(resp) -> dict:
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["status"] == 200
    return json.loads(data["body"])


async def test_get_relative_url(ready: Relay, upstreams: Upstreams) -> None:
    resp = await _execute(ready, url="/echo?x=1")
    data = resp.json()
    assert data["execution_id"].startswith("req_")
    assert data["url"] == upstreams.main + "/echo?x=1"
    assert data["redirected"] is False
    assert data["headers"]["content-type"] == "application/json"
    assert isinstance(data["duration_ms"], int)
    echo = _echo(resp)
    assert echo["method"] == "GET"
    assert echo["query"] == "x=1"


async def test_absolute_url(ready: Relay, upstreams: Upstreams) -> None:
    assert _echo(await _execute(ready, url=upstreams.main + "/echo"))["method"] == "GET"


async def test_post_json(ready: Relay) -> None:
    echo = _echo(await _execute(ready, method="POST", url="/echo", json={"example": True}))
    assert echo["method"] == "POST"
    assert echo["headers"]["content-type"] == "application/json"
    assert json.loads(echo["body"]) == {"example": True}


async def test_json_null_is_a_body(ready: Relay) -> None:
    echo = _echo(await _execute(ready, method="POST", url="/echo", json=None))
    assert echo["body"] == "null"


@pytest.mark.parametrize("method", ["PUT", "PATCH", "DELETE"])
async def test_raw_body_and_headers(ready: Relay, method: str) -> None:
    echo = _echo(
        await _execute(
            ready,
            method=method,
            url="/echo",
            body="a=1&b=2",
            headers={"Content-Type": "application/x-www-form-urlencoded", "X-Custom": "yes"},
        )
    )
    assert echo["method"] == method
    assert echo["body"] == "a=1&b=2"
    assert echo["headers"]["content-type"] == "application/x-www-form-urlencoded"
    assert echo["headers"]["x-custom"] == "yes"


async def test_browser_cookies_are_sent(ready: Relay, upstreams: Upstreams) -> None:
    from .conftest import human_visit

    await human_visit(ready, "site", upstreams.main + "/login")
    echo = _echo(await _execute(ready, url="/echo"))
    assert "auth=1" in echo["headers"]["cookie"]


async def test_head(ready: Relay) -> None:
    resp = await _execute(ready, method="HEAD", url="/echo")
    assert resp.json()["status"] == 200
    assert resp.json()["body"] == ""


async def test_upstream_errors_preserve_status(ready: Relay) -> None:
    for code in (403, 404, 500):
        resp = await _execute(ready, url=f"/status/{code}")
        assert resp.status_code == 200
        assert resp.json()["status"] == code
    # A 403 on a request is not interpreted as an expired session.
    assert (await ready.client.get("/sessions/site")).json()["status"] == "ready"


@pytest.mark.parametrize(
    "header", ["Cookie", "host", "Origin", "Referer", "Sec-Fetch-Site", "Content-Length"]
)
async def test_forbidden_headers(ready: Relay, header: str) -> None:
    resp = await _execute(ready, url="/echo", headers={header: "x"})
    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "HEADER_NOT_ALLOWED"


async def test_invalid_header(ready: Relay) -> None:
    resp = await _execute(ready, url="/echo", headers={"X-Bad": "a\r\nInjected: 1"})
    assert resp.status_code == 422


@pytest.mark.parametrize(
    "body",
    [
        {"method": "POST", "url": "/echo", "json": {}, "body": "x"},
        {"method": "GET", "url": "/echo", "body": "x"},
        {"method": "TRACE", "url": "/echo"},
        {"url": "echo"},
        {"url": "//evil.example/echo"},
        {"url": "/echo", "timeout": 999_999},
    ],
)
async def test_invalid_requests(ready: Relay, body: dict) -> None:
    resp = await _execute(ready, **body)
    assert resp.status_code == 422, resp.text
    assert resp.json()["error"]["code"] == "INVALID_REQUEST"


async def test_origin_not_allowed(ready: Relay, upstreams: Upstreams) -> None:
    for url in (upstreams.other + "/cors-echo", "https://example.com/"):
        resp = await _execute(ready, url=url)
        assert resp.status_code == 403
        assert resp.json()["error"]["code"] == "ORIGIN_NOT_ALLOWED"


async def test_redirect_same_origin(ready: Relay, upstreams: Upstreams) -> None:
    resp = await _execute(ready, url="/redirect-same")
    data = resp.json()
    assert data["redirected"] is True
    assert data["url"] == upstreams.main + "/echo"


async def test_redirect_to_disallowed_origin(ready: Relay) -> None:
    resp = await _execute(ready, url="/redirect-other")
    assert resp.status_code == 403
    assert resp.json()["error"]["code"] == "ORIGIN_NOT_ALLOWED"


async def test_allowed_cross_origin(relay: Relay, upstreams: Upstreams) -> None:
    resp = await relay.client.post(
        "/sessions",
        json={"id": "site", "origin": upstreams.main, "allowed_origins": [upstreams.other]},
    )
    assert resp.json()["allowed_origins"] == [upstreams.other]
    await relay.client.post("/sessions/site/start")
    resp = await _execute(relay, url=upstreams.other + "/cors-echo")
    assert resp.json()["status"] == 200
    # A server without CORS headers cannot be read cross-origin.
    resp = await _execute(relay, url=upstreams.other + "/echo")
    assert resp.status_code == 502
    assert resp.json()["error"]["code"] == "UPSTREAM_ERROR"


async def test_response_size_limit(ready: Relay) -> None:
    assert (await _execute(ready, url="/big?size=1000")).json()["body"] == "a" * 1000
    resp = await _execute(ready, url="/big?size=100000")
    assert resp.status_code == 502
    assert resp.json()["error"]["code"] == "RESPONSE_TOO_LARGE"


async def test_request_size_limit(ready: Relay) -> None:
    resp = await _execute(ready, method="POST", url="/echo", body="x" * 20_000)
    assert resp.status_code == 413
    assert resp.json()["error"]["code"] == "REQUEST_TOO_LARGE"


async def test_timeout(ready: Relay) -> None:
    resp = await _execute(ready, url="/slow?ms=2000", timeout=300)
    assert resp.status_code == 504
    assert resp.json()["error"]["code"] == "REQUEST_TIMEOUT"
    # The session keeps working afterwards.
    assert (await _execute(ready, url="/echo")).json()["status"] == 200


async def test_request_logs_redact_query(ready: Relay, upstreams: Upstreams) -> None:
    await _execute(ready, url="/echo?token=secret")
    await _execute(ready, url="/status/404")
    await _execute(ready, url=upstreams.other + "/echo")
    logs = RequestLogRepository(ready.app.state.db).list_for_session("site")
    assert [(entry.url, entry.status_code, entry.error_code) for entry in logs] == [
        (upstreams.other + "/echo", None, "ORIGIN_NOT_ALLOWED"),
        (upstreams.main + "/status/404", 404, None),
        (upstreams.main + "/echo", 200, None),
    ]
