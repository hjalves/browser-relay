import httpx

from browser_relay import __version__

from .conftest import Relay, Upstreams


async def test_health_is_public(relay: Relay) -> None:
    resp = await relay.client.get("/health", headers={"Authorization": ""})
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def _anonymous(relay: Relay) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=relay.app), base_url="http://relay")


INDEX = {
    "name": "BrowserRelay",
    "api": "/api/v1",
    "docs": "/docs",
    "health": "/api/v1/health",
}


async def test_index_is_public(relay: Relay) -> None:
    async with _anonymous(relay) as anon:
        for path in ("/", "/api/v1"):
            resp = await anon.get(path)
            assert resp.status_code == 200, path
            assert resp.json() == INDEX
        # The links work
        assert (await anon.get(INDEX["health"])).status_code == 200
        assert (await anon.get(INDEX["docs"])).status_code == 200
        resp = await anon.get("/api/v1/", follow_redirects=True)
        assert resp.json() == INDEX


async def test_version_is_public(relay: Relay) -> None:
    async with _anonymous(relay) as anon:
        resp = await anon.get("/api/v1/version")
        schema = (await anon.get("/openapi.json")).json()
    assert resp.status_code == 200
    assert resp.json() == {"name": "browser-relay", "version": __version__}
    assert schema["info"]["version"] == __version__


async def test_wrong_api_key(relay: Relay) -> None:
    async with _anonymous(relay) as anon:
        resp = await anon.get("/api/v1/sessions", headers={"Authorization": "Bearer wrong-key"})
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "UNAUTHORIZED"
    assert resp.headers["www-authenticate"] == "Bearer"


async def test_framework_errors_use_error_format(relay: Relay) -> None:
    async with _anonymous(relay) as anon:
        resp = await anon.get("/nope")
        assert resp.status_code == 404
        assert resp.json() == {"error": {"code": "NOT_FOUND", "message": "Not Found"}}

        resp = await anon.delete("/api/v1/health")
        assert resp.status_code == 405
        assert resp.json()["error"]["code"] == "METHOD_NOT_ALLOWED"
        assert resp.headers["allow"] == "GET"


async def test_session_endpoints_require_api_key(relay: Relay) -> None:
    transport = httpx.ASGITransport(app=relay.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://relay/api/v1") as anon:
        assert (await anon.get("/sessions")).status_code == 401
        assert (await anon.post("/sessions/x/requests", json={"url": "/"})).status_code == 401


async def test_create_get_list_session(relay: Relay, upstreams: Upstreams) -> None:
    resp = await relay.client.post(
        "/sessions", json={"id": "example", "origin": upstreams.main + "/"}
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["id"] == "example"
    assert data["origin"] == upstreams.main
    assert data["status"] == "stopped"
    assert data["running"] is False
    assert data["authenticated"] is False
    assert data["persistent"] is True
    assert data["health_check"]["url"] == "/"

    resp = await relay.client.get("/sessions/example")
    assert resp.status_code == 200
    assert resp.json()["id"] == "example"

    resp = await relay.client.get("/sessions")
    assert [s["id"] for s in resp.json()] == ["example"]


async def test_duplicate_session(relay: Relay, upstreams: Upstreams) -> None:
    body = {"id": "dup", "origin": upstreams.main}
    assert (await relay.client.post("/sessions", json=body)).status_code == 201
    resp = await relay.client.post("/sessions", json=body)
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "SESSION_EXISTS"


async def test_invalid_session_definitions(relay: Relay, upstreams: Upstreams) -> None:
    for body in (
        {"id": "Bad ID", "origin": upstreams.main},
        {"id": "../etc", "origin": upstreams.main},
        {"id": "ok", "origin": upstreams.main + "/path"},
        {"id": "ok", "origin": "ftp://example.com"},
        {"id": "ok", "origin": upstreams.main, "start_path": "relative"},
        {"id": "ok", "origin": upstreams.main, "unknown": True},
    ):
        resp = await relay.client.post("/sessions", json=body)
        assert resp.status_code == 422, body
        assert resp.json()["error"]["code"] == "INVALID_REQUEST"


async def test_unknown_session(relay: Relay) -> None:
    for method, path in (
        ("GET", "/sessions/nope"),
        ("POST", "/sessions/nope/start"),
        ("POST", "/sessions/nope/check"),
        ("DELETE", "/sessions/nope"),
        ("POST", "/sessions/nope/requests"),
    ):
        resp = await relay.client.request(method, path, json={"url": "/"})
        assert resp.status_code == 404, path
        assert resp.json()["error"]["code"] == "SESSION_NOT_FOUND"


async def test_validation_errors_do_not_echo_input(relay: Relay, upstreams: Upstreams) -> None:
    await relay.client.post("/sessions", json={"id": "s", "origin": upstreams.main})
    resp = await relay.client.post(
        "/sessions/s/requests", json={"url": "/", "method": "GET", "body": "secret-token"}
    )
    assert resp.status_code == 422
    assert "secret-token" not in resp.text
