# BrowserRelay

**Human authentication. Automated requests. Persistent sessions.**

BrowserRelay is a self-hosted service that lets applications make HTTP requests through browser sessions a human has logged into. A person completes the interactive part (a login, multi-factor authentication, a Cloudflare check) once, in a real Chromium they reach through noVNC. BrowserRelay keeps that browser running with a persistent profile and runs applications' requests in it with `fetch()`, so the browser's cookies and other state apply. Applications only see a REST API.

It is not a CAPTCHA solver, a scraper or a general HTTP proxy: challenges are completed by a human, requests only go to origins configured for the session, and the browser's normal security rules (same-origin policy, CORS) apply.

> **Status:** early development (v0.1.0). The API may still change.

Built with Python, FastAPI, Playwright and Chromium, SQLite, TigerVNC (`Xvnc`) and noVNC, and runs under systemd.

## How it works

Each **session** is one website origin with its own persistent Chromium profile, and one of these states:

| State | Meaning |
|---|---|
| `stopped` | No browser running |
| `starting` | Browser being launched |
| `auth_required` | A human has to log in or complete a check; requests are refused |
| `ready` | The health check succeeded; requests are executed |
| `degraded` | Browser running, but the health check fails for another reason |
| `error` | The browser failed or closed unexpectedly; retried by the background health check |

The **health check** is a request made in the session's browser to decide whether it is authenticated. It should target something that only succeeds when logged in (for example an account API); a public page such as `/` returns 200 either way. A status in `expect_status` makes the session `ready`, one in `auth_required_status` (or the session page being redirected to another origin) makes it `auth_required`, and anything else `degraded`. Health checks run when a session starts, on `/check`, and in the background every `sessions.health_check_interval` seconds.

A typical workflow (`$B` is the API base URL, e.g. `http://127.0.0.1:8080/api/v1`, and `$KEY` the API key):

```bash
# 1. Register the site once
curl -X POST $B/sessions -H "Authorization: Bearer $KEY" -H 'Content-Type: application/json' -d '{
  "id": "example",
  "origin": "https://example.com",
  "health_check": {"url": "/api/me", "expect_status": [200], "auth_required_status": [401, 403]}
}'

# 2. Start the browser and open the site for a human, who then logs in through noVNC
curl -X POST $B/sessions/example/authenticate -H "Authorization: Bearer $KEY"

# 3. Confirm: the session becomes "ready" once the health check succeeds
curl -X POST $B/sessions/example/check -H "Authorization: Bearer $KEY"

# 4. Applications execute requests through the session
curl -X POST $B/sessions/example/requests -H "Authorization: Bearer $KEY" -H 'Content-Type: application/json' -d '{
  "method": "POST",
  "url": "/api/search",
  "json": {"query": "example"}
}'
```

When the login expires, a health check moves the session to `auth_required` and requests fail with `AUTH_REQUIRED` until steps 2–3 are repeated. Restarting BrowserRelay does not require logging in again: running sessions are restored with their profiles.

`start` launches the session's browser (if it is not running) and runs the health check. `authenticate` does the same and additionally opens `origin + start_path` in a foreground tab on the remote desktop for a human; it does not wait for the login, so follow it with `/check`. Use `start` when no human is needed (after `/stop`, to recover from `error`, or when the stored login is still valid).

## API

Base path `/api/v1`. Interactive documentation is served at `/docs`.

| Method | Endpoint | Description |
|---|---|---|
| GET | `/` and `/api/v1` | Index: where the API, docs and health check are |
| GET | `/health` | Service health |
| GET | `/version` | Application version |
| POST | `/sessions` | Create a session |
| GET | `/sessions` | List sessions |
| GET | `/sessions/{id}` | Session details and state |
| POST | `/sessions/{id}/start` | Start the browser and run the health check |
| POST | `/sessions/{id}/authenticate` | Start, and open the site for a human |
| POST | `/sessions/{id}/check` | Run the health check |
| POST | `/sessions/{id}/stop` | Stop the browser, keep the session |
| DELETE | `/sessions/{id}` | Delete the session and its browser profile (its logins); `?keep_profile=true` keeps the profile |
| POST | `/sessions/{id}/requests` | Execute an HTTP request |

Authentication is `Authorization: Bearer <API key>`. The index, `/version`, `/docs`, `/openapi.json` and `/health` (unless `security.public_health = false`) are public and reveal no sessions; everything else requires the key.

### Creating a session

| Property | Description |
|---|---|
| `id` | Lowercase identifier (`[a-z0-9][a-z0-9._-]*`), also the profile directory name |
| `origin` | Session origin, e.g. `https://example.com` |
| `allowed_origins` | Other origins requests may target; such requests are cross-origin and subject to CORS |
| `start_path` | Page opened for authentication and used as the page requests run in (default `/`) |
| `health_check` | `url`, `method` (`GET`/`HEAD`), `expect_status`, `auth_required_status` (default `[401, 403]`), `timeout`. Defaults to `GET start_path` expecting 200 |
| `reuse_profile` | Take over the profile left by a session with the same id deleted with `keep_profile=true`; without it, creation fails with `PROFILE_EXISTS` |

Requests run in a page of the site, which keeps running the site's own scripts. A light `start_path` on the origin (a static page, or even a small file) uses much less memory than the site's home page, and a session's execution page is replaced every `browser.worker_page_max_age` seconds (30 minutes by default) to release what it accumulates. Once a session becomes `ready`, its other pages (the one a human logged in with, pages Chromium restored from the profile) are closed (`browser.close_pages_when_ready`).

### Executing a request

| Property | Description |
|---|---|
| `method` | `GET`, `HEAD`, `POST`, `PUT`, `PATCH` or `DELETE` (default `GET`) |
| `url` | Path relative to the session origin, or an absolute URL on a permitted origin |
| `headers` | Extra headers; browser-controlled ones (`Cookie`, `Host`, `Origin`, `Referer`, `Sec-*`, …) are rejected |
| `json` / `body` | JSON body, or a raw string body (mutually exclusive) |
| `timeout` | Milliseconds (default `browser.default_timeout`) |

The response carries the upstream result; the body is always text (parse it again if it is JSON):

```json
{
  "execution_id": "req_5f2c9a1e0b7d4c3a",
  "status": 200,
  "status_text": "OK",
  "url": "https://example.com/api/search",
  "redirected": false,
  "headers": {"content-type": "application/json"},
  "body": "{\"results\": []}",
  "duration_ms": 245
}
```

Upstream HTTP errors are returned as they are (an upstream 403 is a successful call with `"status": 403`) and do not change the session's state; only health checks do.

### Errors

Errors are returned as `{"error": {"code": "...", "message": "..."}}`:

| Code | HTTP | Meaning |
|---|---|---|
| `UNAUTHORIZED` | 401 | Missing or invalid API key |
| `INVALID_REQUEST` | 422 | Validation failed |
| `HEADER_NOT_ALLOWED` | 400 | A browser-controlled header was supplied |
| `REQUEST_TOO_LARGE` | 413 | Body exceeds `security.max_request_size` |
| `SESSION_NOT_FOUND` / `NOT_FOUND` | 404 | Unknown session / path |
| `METHOD_NOT_ALLOWED` | 405 | Wrong HTTP method for the path |
| `SESSION_EXISTS` / `PROFILE_EXISTS` | 409 | Id already used / profile left by a deleted session |
| `AUTH_REQUIRED` | 409 | The session needs a human to authenticate |
| `SESSION_NOT_READY` | 409 | The session is stopped, degraded or in error |
| `ORIGIN_NOT_ALLOWED` | 403 | Destination (or redirect target) not permitted |
| `REQUEST_TIMEOUT` | 504 | The request timed out |
| `UPSTREAM_ERROR` | 502 | Network error, or the response was blocked by CORS |
| `RESPONSE_TOO_LARGE` | 502 | Response exceeds `security.max_response_size` |
| `BROWSER_ERROR` | 500 | The browser failed |

## Configuration

A TOML file, by default `/etc/browser-relay/config.toml` (or `--config`, or `BROWSER_RELAY_CONFIG`). [`deploy/config.example.toml`](deploy/config.example.toml) documents every option. The sections are `server` (listen address), `browser` (headless, profile directory, Chromium flags and sandbox, timeouts, page recycling), `desktop` (display), `storage` (SQLite path), `security` (API key file, HTTPS requirement, private-network access, size limits, public health) and `sessions` (restore on startup, health-check interval, concurrency). The API key is read from `security.api_key_file` or `BROWSER_RELAY_API_KEY`.

## Security

BrowserRelay hands out the use of logged-in browser sessions, so:

- **Network:** keep the API, and especially noVNC (plain HTTP), on localhost or a private network such as Tailscale. VNC itself listens on localhost only. Playwright drives Chromium over a pipe, so no debugging port is opened.
- **Request restrictions:** only the session's origin and its `allowed_origins` are reachable, HTTPS is required by default, destinations resolving to loopback, private or link-local addresses are rejected (`security.allow_private_networks`), browser-controlled headers cannot be set, and request size, response size and time are limited. This keeps it from becoming an open proxy or an SSRF vector.
- **Browser isolation:** each session has its own profile. Chromium's sandbox stays on (`browser.sandbox`, default true; Playwright turns it off unless asked); on Ubuntu 23.10+ it needs the AppArmor profile in [`deploy/`](deploy/browser-relay-chromium.apparmor). The service runs as a systemd dynamic user that can write only its state directory and cannot see `/home`. Do not run it as a login user (e.g. a systemd user service): a browser escape would get that user's files, keys and possibly sudo.
- **Logs:** the request log stores method, URL without query string, status and duration; headers, bodies and cookies are never stored. Browser profiles are credentials: protect and back them up accordingly.

## Cloudflare and similar bot checks

Playwright reports `navigator.webdriver = true`, which Cloudflare Turnstile and similar checks treat as automation: clicking "Verify you are human" spins and then resets to the checkbox with a new Ray ID. Adding `--disable-blink-features=AutomationControlled` to `browser.args` (as the example configuration does) makes it report `false`; Cloudflare then usually accepts the browser, often without showing a challenge at all. Chromium shows a cosmetic "unsupported command-line flag" infobar while the flag is set.

This only removes a false automation signal. If a challenge is shown, a human still completes it through noVNC.

## Docker

GitHub Actions builds an image for `linux/amd64` and `linux/arm64` on every push to `main` (`:latest`) and version tag (`:1.2.3`, `:1.2`), and publishes it to `ghcr.io/hjalves/browser-relay`. It contains BrowserRelay, Playwright's Chromium, `Xvnc` and noVNC: the API listens on port 8080 and noVNC on 6080, and all state is in the `/data` volume.

```bash
docker run -d --name browser-relay --restart unless-stopped \
  -p 127.0.0.1:8080:8080 -p 127.0.0.1:6080:6080 \
  -e BROWSER_RELAY_API_KEY="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')" \
  -e VNC_PASSWORD=change-me \
  -v browser-relay-data:/data \
  ghcr.io/hjalves/browser-relay:latest
```

Then use the API at `http://127.0.0.1:8080/api/v1` and log in to sites at `http://127.0.0.1:6080/vnc.html`.

- **API key:** `BROWSER_RELAY_API_KEY`, or a file at `/run/secrets/browser-relay-api-key` (a Docker or Compose secret).
- **`VNC_PASSWORD`:** protects the remote desktop (at most 8 characters are used). Without it noVNC needs no password and the container logs a warning.
- **Ports:** publish them on `127.0.0.1` or a private address (e.g. a Tailscale IP), never on a public interface.
- **Configuration:** [`docker/config.toml`](docker/config.toml); mount your own file over `/etc/browser-relay/config.toml` to change it, for example to allow plain-HTTP or private-network origins.
- **Stopping:** `docker stop` stops BrowserRelay first, so its sessions are restored on the next start.

In the container Chromium runs **without its own sandbox** (`browser.sandbox = false`): it needs user namespaces, which Docker's default seccomp and AppArmor profiles deny. The container is the isolation instead: it runs as an unprivileged user (uid 1000) with Docker's default capability set. If you prefer Chromium's sandbox, run with a seccomp profile that allows user namespaces and set `sandbox = true` in a mounted configuration; or use the systemd deployment below, which keeps it.

## Deployment

Written for Ubuntu Server 26.04 (x86_64), as three systemd units running as dynamic users:

- **`browser-relay.service`**: the API, sessions and Playwright's Chromium, drawing headed on display `:99`.
- **`browser-relay-xvnc.service`**: TigerVNC's `Xvnc :99`, the display and a password-protected VNC server on localhost:5900. (`Xvnc` replaces Xvfb + x11vnc: one process, and far fewer packages than Ubuntu's `x11vnc`/`novnc`/`websockify` debs, which pull in tcl/tk, nodejs and numpy.)
- **`browser-relay-novnc.service`**: websockify serving noVNC, so a human can use the display from a web browser.

```text
/opt/browser-relay/        application, its Python (.python, .venv), Playwright's Chromium (ms-playwright)
                           and noVNC (novnc/); root-owned, read-only to the services
/var/lib/browser-relay/    browser profiles and the SQLite database (StateDirectory of the dynamic user)
/etc/browser-relay/        config.toml, api-key and vnc.passwd (root-only, passed with LoadCredential=)
```

Install as root from a checkout:

```bash
# System packages: the display, Chromium's libraries, basic fonts
apt-get install --no-install-recommends tigervnc-standalone-server tigervnc-tools \
    libasound2t64 libatk1.0-0t64 libatk-bridge2.0-0t64 libatspi2.0-0t64 libcairo2 libgbm1 \
    libnspr4 libnss3 libpango-1.0-0 libxcomposite1 libxdamage1 libxfixes3 libxrandr2 \
    fonts-liberation fonts-dejavu-core

# Application, Python environment and Chromium
install -d /opt/browser-relay
rsync -a --exclude .git --exclude .venv ./ /opt/browser-relay/
cd /opt/browser-relay
UV_PYTHON_INSTALL_DIR=/opt/browser-relay/.python uv sync --no-dev --python 3.14
PLAYWRIGHT_BROWSERS_PATH=/opt/browser-relay/ms-playwright .venv/bin/playwright install chromium --no-shell

# noVNC and websockify
mkdir -p novnc/web
curl -fsSL https://github.com/novnc/noVNC/archive/refs/tags/v1.6.0.tar.gz | tar -xz -C novnc/web --strip-components=1
uv venv --python .venv/bin/python novnc/.venv
uv pip install --python novnc/.venv/bin/python websockify

# Configuration and secrets
install -d /etc/browser-relay
install -m 644 deploy/config.example.toml /etc/browser-relay/config.toml   # then edit it
python3 -c 'import secrets; print(secrets.token_urlsafe(32))' | install -m 600 /dev/stdin /etc/browser-relay/api-key
echo 'PASSWORD' | tigervncpasswd -f | install -m 600 /dev/stdin /etc/browser-relay/vnc.passwd   # max. 8 characters

# AppArmor profile and units
install -m 644 deploy/browser-relay-chromium.apparmor /etc/apparmor.d/browser-relay-chromium
apparmor_parser -r /etc/apparmor.d/browser-relay-chromium
install -m 644 deploy/browser-relay*.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now browser-relay-xvnc browser-relay-novnc browser-relay
```

noVNC listens on `127.0.0.1:6080` (`http://<address>:6080/vnc.html`); change the address in `browser-relay-novnc.service` to a private one, such as the Tailscale IP, to reach it from another machine.

To upgrade, update `/opt/browser-relay` from the checkout (keeping `.venv`, `.python`, `ms-playwright` and `novnc`), rerun `uv sync` and `playwright install chromium`, then `systemctl stop browser-relay`, restart the display units if they changed, and `systemctl start browser-relay`; running sessions are restored. Restarting the display while BrowserRelay runs closes the browsers on it (the sessions go to `error` and are restarted by the next health check).

Logs go to the journal (`journalctl -u browser-relay`). When backing up `/var/lib/browser-relay`, copy the database with `sqlite3 .backup` and skip the browser caches (`.cache/`, `browser-profiles/*/Default/{Cache,Code Cache,GPUCache}`). With systemd versions that id-map dynamic users' state, the files show as owned by `nobody` outside the service.

## Development

Requires Python 3.14 and Linux.

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
playwright install chromium        # or set browser.executable_path to a system Chromium
pytest
```

The tests run real headless Chromium against local HTTP servers, never third-party sites (`BROWSER_RELAY_TEST_CHROMIUM` selects the binary; a `chromium` on `PATH` is used if present).

To run it locally, with a `dev.toml` such as:

```toml
[browser]
headless = true
profile_dir = "./data/browser-profiles"

[desktop]
enabled = false

[storage]
database = "./data/browser-relay.db"

[security]
api_key_file = "./data/api-key"
```

```bash
mkdir -p data && python -c "import secrets; print(secrets.token_urlsafe(32))" > data/api-key
browser-relay --config dev.toml                                          # or, with auto-reload:
BROWSER_RELAY_CONFIG=dev.toml uvicorn browser_relay.main:app --port 8080 --reload
```

Keep the core independent of particular websites, and never commit browser profiles, cookies or keys.

## Limitations

- Sessions last as long as the website allows; it can expire them, demand new verification or block automated use at any time.
- Requests are subject to the browser's rules: requests to `allowed_origins` other than the session origin need CORS headers from the server.
- Redirects are followed by the browser and checked afterwards: a redirect to a disallowed origin is reported as `ORIGIN_NOT_ALLOWED` and its response discarded, but the redirected request has already been sent.
- Private-network checks resolve hostnames separately from Chromium and do not protect against DNS rebinding.
- Use it only with websites and resources you are authorized to access.

License: to be determined.
