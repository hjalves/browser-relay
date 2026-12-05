import asyncio

from browser_relay.config import Config

from .conftest import Relay, Upstreams, human_visit, run_relay


async def _create(relay: Relay, upstreams: Upstreams, **extra: object) -> None:
    body = {"id": "site", "origin": upstreams.main, **extra}
    resp = await relay.client.post("/sessions", json=body)
    assert resp.status_code == 201, resp.text


PROTECTED = {"health_check": {"url": "/protected"}}


async def test_authentication_flow(relay: Relay, upstreams: Upstreams) -> None:
    await _create(relay, upstreams, **PROTECTED)

    resp = await relay.client.post("/sessions/site/start")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "auth_required"
    assert data["running"] is True
    assert data["last_error"] == "health check returned HTTP 403"

    resp = await relay.client.post("/sessions/site/requests", json={"url": "/protected"})
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "AUTH_REQUIRED"

    resp = await relay.client.post("/sessions/site/authenticate")
    assert resp.status_code == 200
    await human_visit(relay, "site", upstreams.main + "/login")

    resp = await relay.client.post("/sessions/site/check")
    data = resp.json()
    assert data["status"] == "ready"
    assert data["authenticated"] is True
    assert data["last_authenticated_at"] is not None
    assert data["last_error"] is None

    resp = await relay.client.post("/sessions/site/requests", json={"url": "/protected"})
    assert resp.status_code == 200
    assert resp.json()["status"] == 200
    assert resp.json()["body"] == '{"ok": true}'


async def test_session_expiry(relay: Relay, upstreams: Upstreams) -> None:
    await _create(relay, upstreams, **PROTECTED)
    await relay.client.post("/sessions/site/start")
    await human_visit(relay, "site", upstreams.main + "/login")
    assert (await relay.client.post("/sessions/site/check")).json()["status"] == "ready"

    await human_visit(relay, "site", upstreams.main + "/logout")
    # An upstream 403 on an ordinary request does not change the session state...
    resp = await relay.client.post("/sessions/site/requests", json={"url": "/protected"})
    assert resp.json()["status"] == 403
    assert (await relay.client.get("/sessions/site")).json()["status"] == "ready"
    # ...but a failing health check does.
    assert (await relay.client.post("/sessions/site/check")).json()["status"] == "auth_required"


async def test_default_health_check(relay: Relay, upstreams: Upstreams) -> None:
    await _create(relay, upstreams)
    resp = await relay.client.post("/sessions/site/start")
    assert resp.json()["status"] == "ready"


async def test_degraded(relay: Relay, upstreams: Upstreams) -> None:
    await _create(relay, upstreams, health_check={"url": "/status/500"})
    data = (await relay.client.post("/sessions/site/start")).json()
    assert data["status"] == "degraded"
    resp = await relay.client.post("/sessions/site/requests", json={"url": "/echo"})
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "SESSION_NOT_READY"


async def test_persistence_across_restarts(config: Config, upstreams: Upstreams) -> None:
    async with run_relay(config) as relay:
        await _create(relay, upstreams, **PROTECTED)
        await relay.client.post("/sessions/site/start")
        await human_visit(relay, "site", upstreams.main + "/login")
        assert (await relay.client.post("/sessions/site/check")).json()["status"] == "ready"

    # The session is restored and still authenticated after a restart.
    async with run_relay(config) as relay:
        data = (await relay.client.get("/sessions/site")).json()
        assert data["status"] == "ready"
        assert data["running"] is True
        resp = await relay.client.post("/sessions/site/requests", json={"url": "/protected"})
        assert resp.json()["status"] == 200


async def test_stopped_sessions_are_not_restored(config: Config, upstreams: Upstreams) -> None:
    async with run_relay(config) as relay:
        await _create(relay, upstreams)
        await relay.client.post("/sessions/site/start")
        await relay.client.post("/sessions/site/stop")

    async with run_relay(config) as relay:
        data = (await relay.client.get("/sessions/site")).json()
        assert data["status"] == "stopped"
        assert data["running"] is False


async def test_stop_and_delete(relay: Relay, upstreams: Upstreams, config: Config) -> None:
    await _create(relay, upstreams)
    await relay.client.post("/sessions/site/start")
    profile = config.browser.profile_dir / "site"
    assert profile.is_dir()

    data = (await relay.client.post("/sessions/site/stop")).json()
    assert data["status"] == "stopped"
    assert data["running"] is False

    resp = await relay.client.post("/sessions/site/requests", json={"url": "/echo"})
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "SESSION_NOT_READY"

    resp = await relay.client.post("/sessions/site/check")
    assert resp.json()["error"]["code"] == "SESSION_NOT_READY"

    # Deleting removes the session and, by default, its browser profile (= its logins)
    assert (await relay.client.delete("/sessions/site")).status_code == 204
    assert (await relay.client.get("/sessions/site")).status_code == 404
    assert not profile.exists()


async def test_keep_and_reuse_profile(relay: Relay, upstreams: Upstreams, config: Config) -> None:
    await _create(relay, upstreams, **PROTECTED)
    await relay.client.post("/sessions/site/start")
    await human_visit(relay, "site", upstreams.main + "/login")
    assert (await relay.client.post("/sessions/site/check")).json()["status"] == "ready"

    resp = await relay.client.delete("/sessions/site", params={"keep_profile": "true"})
    assert resp.status_code == 204
    assert (config.browser.profile_dir / "site").is_dir()

    # A new session with the same id does not silently inherit the old logins...
    resp = await relay.client.post(
        "/sessions", json={"id": "site", "origin": upstreams.main, **PROTECTED}
    )
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "PROFILE_EXISTS"
    assert (await relay.client.get("/sessions/site")).status_code == 404

    # ...unless asked to
    await _create(relay, upstreams, reuse_profile=True, **PROTECTED)
    assert (await relay.client.post("/sessions/site/start")).json()["status"] == "ready"


async def test_recreate_after_delete_needs_authentication(
    relay: Relay, upstreams: Upstreams
) -> None:
    await _create(relay, upstreams, **PROTECTED)
    await relay.client.post("/sessions/site/start")
    await human_visit(relay, "site", upstreams.main + "/login")
    assert (await relay.client.post("/sessions/site/check")).json()["status"] == "ready"

    assert (await relay.client.delete("/sessions/site")).status_code == 204
    await _create(relay, upstreams, **PROTECTED)
    assert (await relay.client.post("/sessions/site/start")).json()["status"] == "auth_required"


async def test_purge_profile_parameter_is_rejected(relay: Relay, upstreams: Upstreams) -> None:
    await _create(relay, upstreams)
    for value in ("true", "false"):
        resp = await relay.client.delete("/sessions/site", params={"purge_profile": value})
        assert resp.status_code == 422
        assert "keep_profile" in resp.json()["error"]["message"]
    assert (await relay.client.get("/sessions/site")).status_code == 200


async def test_browser_crash_and_recovery(relay: Relay, upstreams: Upstreams) -> None:
    await _create(relay, upstreams)
    await relay.client.post("/sessions/site/start")
    browser = relay.app.state.sessions.browser("site")
    await browser.context.close()  # not via BrowserRelay: looks like a crash

    data = (await relay.client.get("/sessions/site")).json()
    assert data["status"] == "error"
    assert data["running"] is False
    assert data["last_error"] == "browser closed unexpectedly"

    data = (await relay.client.post("/sessions/site/start")).json()
    assert data["status"] == "ready"
    assert data["last_error"] is None


async def test_session_isolation(relay: Relay, upstreams: Upstreams) -> None:
    for sid in ("one", "two"):
        resp = await relay.client.post(
            "/sessions", json={"id": sid, "origin": upstreams.main, **PROTECTED}
        )
        assert resp.status_code == 201
        await relay.client.post(f"/sessions/{sid}/start")

    await human_visit(relay, "one", upstreams.main + "/login")
    assert (await relay.client.post("/sessions/one/check")).json()["status"] == "ready"
    assert (await relay.client.post("/sessions/two/check")).json()["status"] == "auth_required"


async def test_worker_page_is_replaced(config: Config, upstreams: Upstreams) -> None:
    config.browser.worker_page_max_age = 1
    async with run_relay(config) as relay:
        await _create(relay, upstreams, **PROTECTED)
        await relay.client.post("/sessions/site/start")
        await human_visit(relay, "site", upstreams.main + "/login")
        assert (await relay.client.post("/sessions/site/check")).json()["status"] == "ready"
        browser = relay.app.state.sessions.browser("site")
        first = browser.context.pages[0]

        # A request in flight keeps the old page open until it ends...
        slow = asyncio.create_task(
            relay.client.post("/sessions/site/requests", json={"url": "/slow?ms=1500"})
        )
        await asyncio.sleep(1.1)
        resp = await relay.client.post("/sessions/site/requests", json={"url": "/protected"})
        # ...the new page keeps the login...
        assert resp.json()["status"] == 200
        assert not first.is_closed()
        assert len(browser.context.pages) == 2

        assert (await slow).json()["body"] == "slow"
        # ...and the old page is closed once its last request is done.
        assert first.is_closed()
        assert len(browser.context.pages) == 1

        # An unused expired page is closed when it is replaced.
        second = browser.context.pages[0]
        await asyncio.sleep(1.1)
        resp = await relay.client.post("/sessions/site/requests", json={"url": "/protected"})
        assert resp.json()["status"] == 200
        assert second.is_closed()
        assert len(browser.context.pages) == 1


async def test_other_pages_close_when_ready(relay: Relay, upstreams: Upstreams) -> None:
    await _create(relay, upstreams, **PROTECTED)
    await relay.client.post("/sessions/site/authenticate")
    browser = relay.app.state.sessions.browser("site")
    human_page = await browser.context.new_page()  # a tab the human opened
    await human_page.goto(upstreams.main + "/login")
    assert len(browser.context.pages) == 3  # with the worker and authentication pages

    assert (await relay.client.post("/sessions/site/check")).json()["status"] == "ready"
    assert human_page.is_closed()
    assert len(browser.context.pages) == 1
    resp = await relay.client.post("/sessions/site/requests", json={"url": "/protected"})
    assert resp.json()["status"] == 200


async def test_pages_kept_when_disabled(config: Config, upstreams: Upstreams) -> None:
    config.browser.close_pages_when_ready = False
    async with run_relay(config) as relay:
        await _create(relay, upstreams, **PROTECTED)
        await relay.client.post("/sessions/site/authenticate")
        browser = relay.app.state.sessions.browser("site")
        await human_visit(relay, "site", upstreams.main + "/login")
        assert (await relay.client.post("/sessions/site/check")).json()["status"] == "ready"
        assert len(browser.context.pages) == 2  # the worker and authentication pages
