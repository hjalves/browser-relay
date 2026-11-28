# BrowserRelay

**A human-assisted authenticated browser session service for automated HTTP requests.**

BrowserRelay provides a bridge between human-authenticated browser sessions and automated applications. It allows users to complete authentication challenges manually in a real browser, maintain persistent browser sessions, and execute HTTP requests through those authenticated sessions using a generic REST API.

The goal is to make authenticated browser access reusable, manageable and independent of individual applications or websites.

> **Project status:** Early development (v0.1.0). Browser management, session management and the generic HTTP API are implemented; the API may still change. Deployment files are provided but have not yet been exercised on a production host.

---

## Table of Contents

- [Overview](#overview)
- [Motivation](#motivation)
- [Key Features](#key-features)
- [Design Principles](#design-principles)
- [Architecture](#architecture)
- [Technology Stack](#technology-stack)
- [How It Works](#how-it-works)
- [Session Management](#session-management)
- [HTTP Request Execution](#http-request-execution)
- [REST API](#rest-api)
- [Configuration](#configuration)
- [Data Storage](#data-storage)
- [Security](#security)
- [Deployment](#deployment)
- [Project Structure](#project-structure)
- [Development](#development)
- [Roadmap](#roadmap)
- [Limitations](#limitations)
- [Contributing](#contributing)
- [License](#license)

---

## Overview

BrowserRelay is a self-hosted service that manages persistent browser sessions and makes them available to external applications through an HTTP API.

Some websites require users to complete additional verification before granting access to their resources. These mechanisms can include:

- CAPTCHA challenges.
- Cloudflare browser verification.
- Multi-factor authentication.
- Interactive login workflows.
- Other human-assisted authentication procedures.

Automating these interactions is often unreliable or undesirable.

BrowserRelay takes a different approach: authentication remains a human responsibility, while subsequent HTTP requests can be automated using the authenticated browser session.

The service runs a persistent Chromium instance controlled through Playwright. Users can access the browser remotely, complete authentication manually and allow external applications to use the established session.

BrowserRelay is not a CAPTCHA solver, scraper or traditional HTTP proxy. It is an authenticated browser session service.

## Motivation

Consider an application that needs to retrieve information from a website whose API is protected by Cloudflare.

A direct HTTP request might fail because the application does not have the necessary browser session or authentication state.

A typical workaround involves manually extracting cookies and copying them into an HTTP client. This approach has several disadvantages:

- Session credentials must be handled manually.
- Cookies may expire or become invalid.
- CSRF tokens may need to be refreshed.
- Browser-specific security checks may prevent requests.
- Authentication state becomes difficult to manage across applications.

BrowserRelay centralizes these responsibilities.

Instead of every application implementing its own authentication workflow, applications communicate with BrowserRelay and request that it execute HTTP requests using an existing authenticated browser session.

## Key Features

### Human-assisted authentication

- Real Chromium browser controlled through Playwright.
- Remote browser access through noVNC.
- Manual completion of CAPTCHA and other verification challenges.
- Support for interactive login and authentication workflows.

### Persistent browser sessions

- Persistent Chromium browser contexts.
- Independent browser profiles for different websites.
- Retention of cookies and browser-managed storage.
- Session lifecycle management.
- Recovery after service restarts.

### Generic HTTP request execution

- Support for common HTTP methods.
- GET, POST, PUT, PATCH and DELETE.
- JSON request bodies.
- Raw request bodies.
- Custom HTTP headers, subject to security restrictions.
- Configurable request timeouts.
- Structured HTTP responses.

### REST API

- Create and manage sessions.
- Inspect session status.
- Trigger authentication workflows.
- Execute HTTP requests.
- Monitor service health.

### Self-hosted

- Designed for Linux servers.
- Single-instance deployment.
- systemd integration.
- SQLite metadata storage.
- Private network access through Tailscale or similar solutions.

---

## Design Principles

BrowserRelay follows several architectural principles.

### 1. Human authentication, automated execution

Humans handle interactive authentication challenges. BrowserRelay maintains the resulting browser session and makes it available to authorized applications.

### 2. Website independence

The core service should not depend on any particular website.

BrowserRelay should not contain application-specific assumptions about Cloudflare, Rede Expressos or other services.

Website-specific authentication and request requirements should remain outside the generic request execution layer.

### 3. Persistent sessions

Browser contexts should remain alive between requests and preserve their browser-managed state.

Restarting BrowserRelay should not automatically require users to authenticate again, provided the website's session remains valid.

### 4. Generic HTTP interface

Applications should not need to understand Playwright or browser automation.

They should interact with BrowserRelay through a simple HTTP API.

### 5. Explicit security boundaries

BrowserRelay provides access to authenticated sessions, which makes it a security-sensitive service.

API access, browser access, session isolation and permitted request destinations must be controlled independently.

---

## Architecture

BrowserRelay consists of four main layers:

1. Remote authentication interface.
2. Browser management.
3. Session and request management.
4. REST API.

### High-level architecture

```text
                   Human Operator
                         |
                         |
                    Tailscale
                         |
                         v
                  +-------------+
                  |   noVNC     |
                  | Remote GUI  |
                  +-------------+
                         |
                         v
                  +-------------+
                  |   Xvnc      |
                  | Virtual     |
                  | Display+VNC |
                  +-------------+
                         |
                         v
                  +-------------+
                  |  Chromium   |
                  |             |
                  | Playwright  |
                  +-------------+
                         |
             +-----------+-----------+
             |                       |
             v                       v
      +-------------+         +-------------+
      | Browser     |         | Browser     |
      | Context A   |         | Context B   |
      +-------------+         +-------------+
             |                       |
             +-----------+-----------+
                         |
                         v
                +----------------+
                | BrowserRelay   |
                | Core           |
                +----------------+
                         |
          +--------------+--------------+
          |              |              |
          v              v              v
     +---------+    +---------+    +---------+
     | Session |    | Request |    | SQLite  |
     | Manager |    | Executor|    | Storage |
     +---------+    +---------+    +---------+
                         |
                         v
                  +-------------+
                  | FastAPI     |
                  | REST API    |
                  +-------------+
                         |
                         v
                External Applications
                /         |          \
              curl      Python     Fetchers
```

### Browser Manager

Responsible for managing the Chromium process and its browser contexts.

Responsibilities:

- Launch and initialize Chromium.
- Create persistent browser contexts.
- Manage browser pages.
- Maintain browser lifecycle.
- Detect browser crashes.
- Restore browser profiles after restarts.

### Session Manager

Responsible for managing authenticated sessions.

Responsibilities:

- Create and register sessions.
- Associate sessions with browser contexts.
- Track session states.
- Perform health checks.
- Detect authentication failures.
- Request human re-authentication when necessary.

### Request Executor

Responsible for executing HTTP requests through authenticated browser contexts.

Responsibilities:

- Validate incoming requests.
- Verify permitted request destinations.
- Execute requests using the browser environment.
- Handle request timeouts.
- Serialize responses.
- Report execution errors.

### API Server

Responsible for exposing BrowserRelay functionality to external applications.

The API should remain independent of browser implementation details.

External applications should not need direct access to Playwright or Chromium.

### Storage

SQLite stores application metadata, session configuration and request execution information.

Browser authentication state is stored separately in persistent Chromium profiles.

---

## Technology Stack

| Component | Technology | Purpose |
|---|---|---|
| Language | Python | Application implementation |
| API framework | FastAPI | REST API |
| Browser automation | Playwright | Browser management |
| Browser engine | Chromium | Authenticated browsing |
| Database | SQLite | Metadata persistence |
| Validation | Pydantic | Request and configuration validation |
| Remote display | TigerVNC (`Xvnc`) | Virtual display and VNC server in one |
| Web interface | noVNC + websockify | Browser-based remote desktop |
| Networking | Tailscale | Private access |
| Process management | systemd | Service supervision |

`Xvnc` replaces the Xvfb + x11vnc pair originally planned: it is one process instead of two, and on Ubuntu it needs far fewer packages (the `x11vnc`, `novnc` and `websockify` debs pull in tcl/tk, nodejs and numpy). noVNC is a set of static files and websockify a small Python package, both installed next to the application.

The initial implementation deliberately avoids distributed infrastructure.

Redis, message brokers and multiple browser workers are not required for the first version.

---

## How It Works

### 1. Session creation

An application creates a session through the REST API.

BrowserRelay initializes the corresponding browser profile and launches the browser context.

Example:

```json
{
  "id": "rede-expressos",
  "origin": "https://rede-expressos.pt"
}
```

### 2. Human authentication

The user accesses the remote browser interface.

The browser navigates to the configured website, where the user can:

- Complete CAPTCHA challenges.
- Log in.
- Complete multi-factor authentication.
- Accept consent dialogs.
- Perform other required interactive actions.

BrowserRelay does not attempt to solve or bypass these challenges.

### 3. Authentication verification

Once the user completes authentication, BrowserRelay checks the session.

A session is considered ready when its configured health check succeeds.

The existence of a clearance cookie alone is not sufficient to establish that authentication is valid.

### 4. Automated request execution

External applications submit HTTP requests to BrowserRelay.

The request executor uses the corresponding authenticated browser context.

Where appropriate, requests are executed through JavaScript `fetch()` inside an authenticated page.

This allows browser-managed cookies and browser networking policies to be applied.

### 5. Session expiration

If authentication expires, BrowserRelay marks the session as requiring human intervention.

Requests are rejected until the session becomes ready again.

The user can reconnect to the remote browser, complete verification and resume automated execution.

---

## Session Management

Every browser session has an independent identity and configuration.

A session represents an authenticated browser context associated with a configured website origin.

### Session states

| State | Description |
|---|---|
| `STOPPED` | No browser context is running. |
| `STARTING` | Browser context is being initialized. |
| `AUTH_REQUIRED` | Human authentication is required. |
| `READY` | Session health check succeeded. |
| `DEGRADED` | Browser is available, but the health check is failing. |
| `ERROR` | An unexpected error occurred. |

### Session lifecycle

```text
STOPPED
   |
   v
STARTING
   |
   v
AUTH_REQUIRED
   |
   v
READY
   |
   +-----------> DEGRADED
   |                 |
   |                 v
   |               READY
   |
   v
AUTH_REQUIRED
   |
   v
READY
```

Sessions can also transition to `ERROR` when browser initialization or recovery fails.

### Session isolation

Each session has its own persistent browser profile.

For example:

```text
browser-profiles/
├── rede-expressos/
├── example-service/
└── another-service/
```

This prevents authentication state from being shared accidentally between unrelated websites.

### Persistence

Persistent profiles retain browser-managed data, including:

- Cookies.
- Local storage.
- IndexedDB.
- Other supported browser storage.

Application metadata is stored in SQLite.

BrowserRelay does not guarantee that website sessions remain valid indefinitely. Expiration and re-authentication depend on the website.

---

## HTTP Request Execution

The request executor provides a generic interface for applications to execute HTTP requests through an authenticated browser context.

### Supported methods

- GET
- POST
- PUT
- PATCH
- DELETE

Additional methods may be supported later.

### Request format

```json
{
  "method": "POST",
  "url": "https://example.com/api/data",
  "headers": {
    "content-type": "application/json"
  },
  "json": {
    "example": true
  },
  "timeout": 30000
}
```

The following request properties are proposed:

| Property | Type | Description |
|---|---|---|
| `method` | string | HTTP method |
| `url` | string | Absolute or permitted relative URL |
| `headers` | object | Additional permitted headers |
| `json` | object | JSON request body |
| `body` | string | Optional raw request body |
| `timeout` | integer | Request timeout in milliseconds |

`json` and `body` are mutually exclusive.

Browser-controlled headers such as `Cookie`, `Host`, `Origin` and `Sec-Fetch-*` cannot be overridden by clients.

### Execution environment

The initial implementation uses browser-context execution.

Conceptually:

```javascript
const response = await fetch(url, {
    method: "POST",
    credentials: "include",
    headers: {
        "content-type": "application/json"
    },
    body: JSON.stringify(payload)
});

return {
    status: response.status,
    headers: Object.fromEntries(response.headers),
    body: await response.text()
};
```

Browser execution is subject to normal browser security restrictions, including same-origin policy and CORS.

BrowserRelay does not bypass those restrictions.

### Response format

Responses are returned as structured JSON:

```json
{
  "execution_id": "req_123456",
  "status": 200,
  "headers": {
    "content-type": "application/json"
  },
  "body": "{\"results\": []}",
  "duration_ms": 245
}
```

The response body is represented as text to support JSON and non-JSON upstream responses.

Large responses are subject to configured size limits.

---

## REST API

The API uses versioned endpoints.

Default base URL:

```text
http://127.0.0.1:8080/api/v1
```

### Index

| Method | Endpoint | Description |
|---|---|---|
| GET | `/` (outside the `/api/v1` prefix) | Service index |
| GET | `/api/v1` | Same index |

Both return where to find the API, its documentation and the health check:

```json
{"name": "BrowserRelay", "api": "/api/v1", "docs": "/docs", "health": "/api/v1/health"}
```

Interactive API documentation is served at `/docs`, and the OpenAPI schema at `/openapi.json`.

### Health

| Method | Endpoint | Description |
|---|---|---|
| GET | `/health` | Service health |
| GET | `/version` | Application version |

### Sessions

| Method | Endpoint | Description |
|---|---|---|
| POST | `/sessions` | Create session |
| GET | `/sessions` | List sessions |
| GET | `/sessions/{id}` | Get session details |
| POST | `/sessions/{id}/start` | Start browser |
| POST | `/sessions/{id}/authenticate` | Open authentication page |
| POST | `/sessions/{id}/check` | Check session health |
| POST | `/sessions/{id}/stop` | Stop browser, keep session registered |
| DELETE | `/sessions/{id}` | Stop and unregister the session and delete its browser profile, i.e. its logins (`?keep_profile=true` keeps the profile) |

### Requests

| Method | Endpoint | Description |
|---|---|---|
| POST | `/sessions/{id}/requests` | Execute HTTP request |

The index, `/version`, `/docs`, `/openapi.json` and (unless `security.public_health` is false) `/health` are public. They reveal no sessions or other state; the version is public because it is also part of the OpenAPI schema. All other endpoints require API authentication.

### Example: Create a session

```bash
curl -X POST \
  http://127.0.0.1:8080/api/v1/sessions \
  -H 'Authorization: Bearer YOUR_API_KEY' \
  -H 'Content-Type: application/json' \
  -d '{
    "id": "rede-expressos",
    "origin": "https://rede-expressos.pt"
  }'
```

### Example: Inspect a session

```bash
curl \
  http://127.0.0.1:8080/api/v1/sessions/rede-expressos \
  -H 'Authorization: Bearer YOUR_API_KEY'
```

Possible response (abridged):

```json
{
  "id": "rede-expressos",
  "status": "ready",
  "origin": "https://rede-expressos.pt",
  "allowed_origins": [],
  "start_path": "/",
  "health_check": {"url": "/", "method": "GET", "expect_status": [200], "auth_required_status": [401, 403], "timeout": null},
  "browser": "chromium",
  "persistent": true,
  "running": true,
  "authenticated": true,
  "last_error": null
}
```

### Session definition

`POST /sessions` accepts:

| Property | Description |
|---|---|
| `id` | Lowercase identifier (`[a-z0-9][a-z0-9._-]*`), also the profile directory name |
| `origin` | Session origin, e.g. `https://example.com` |
| `allowed_origins` | Additional origins requests may target. Requests to them are cross-origin and subject to CORS |
| `start_path` | Page opened for authentication and used as the request execution page (default `/`) |
| `reuse_profile` | Take over the browser profile (and its logins) left by a session with the same id that was deleted with `keep_profile=true`. Without it, creating the session fails with `PROFILE_EXISTS` |
| `health_check` | `url`, `method` (`GET`/`HEAD`), `expect_status`, `auth_required_status`, `timeout`. Defaults to `GET start_path` expecting 200 |

The health check should target a resource that only succeeds for an authenticated user. A result in `expect_status` makes the session `ready`; one in `auth_required_status` (or the execution page being redirected to another origin) makes it `auth_required`; anything else makes it `degraded`.

### Example: Execute a request

```bash
curl -X POST \
  http://127.0.0.1:8080/api/v1/sessions/rede-expressos/requests \
  -H 'Authorization: Bearer YOUR_API_KEY' \
  -H 'Content-Type: application/json' \
  -d @request.json
```

The response contains the upstream status, headers and response body.

### Error handling

BrowserRelay defines its own error codes:

| Error | Description |
|---|---|
| `SESSION_NOT_FOUND` | Session does not exist |
| `SESSION_NOT_READY` | Session is unavailable |
| `AUTH_REQUIRED` | Human authentication required |
| `REQUEST_TIMEOUT` | Request timed out |
| `ORIGIN_NOT_ALLOWED` | Destination not permitted |
| `BROWSER_ERROR` | Browser execution failed |
| `UPSTREAM_ERROR` | Upstream request failed (network error or blocked by CORS) |
| `SESSION_EXISTS` | A session with this id already exists |
| `PROFILE_EXISTS` | A browser profile for this id is left from a deleted session; set `reuse_profile` or use another id |
| `INVALID_REQUEST` | Request validation failed |
| `HEADER_NOT_ALLOWED` | A browser-controlled header was supplied |
| `REQUEST_TOO_LARGE` | Request body exceeds `max_request_size` |
| `RESPONSE_TOO_LARGE` | Response body exceeds `max_response_size` |
| `UNAUTHORIZED` | Missing or invalid API key |
| `NOT_FOUND` | Unknown path |
| `METHOD_NOT_ALLOWED` | Path exists, but not for this HTTP method |

Errors are returned as `{"error": {"code": "...", "message": "..."}}`.

Upstream HTTP errors should preserve their original status codes.

For example, an upstream HTTP 403 should not automatically be interpreted as an expired session.

---

## Configuration

BrowserRelay uses a TOML configuration file.

Default location:

```text
/etc/browser-relay/config.toml
```

### Example configuration

```toml
[server]
host = "127.0.0.1"
port = 8080

[browser]
engine = "chromium"
headless = false
profile_dir = "/var/lib/browser-relay/browser-profiles"
default_timeout = 30000

[desktop]
enabled = true
display = ":99"
novnc_port = 6080

[storage]
database = "/var/lib/browser-relay/browser-relay.db"

[security]
api_key_file = "/etc/browser-relay/api-key"
require_https = true
max_response_size = 10485760
```

A complete example with all options is in [`deploy/config.example.toml`](deploy/config.example.toml). The configuration file can also be selected with `--config` or `BROWSER_RELAY_CONFIG`, and the API key can be supplied with `BROWSER_RELAY_API_KEY` instead of a key file.

### Configuration sections

**Server**

Controls the API listener and port.

**Browser**

Controls Chromium and persistent profile storage.

**Desktop**

Controls the remote authentication interface.

**Storage**

Defines the SQLite database location.

**Security**

Controls API authentication, transport security, private-network restrictions and size limits.

**Sessions**

Controls restoring sessions on startup, the background health-check interval and per-session request concurrency.

The configuration may evolve as additional features are implemented.

---

## Data Storage

BrowserRelay separates application metadata from browser authentication data.

### SQLite

The database stores session metadata and request execution information.

Proposed `sessions` table:

| Field | Type |
|---|---|
| `id` | TEXT |
| `origin` | TEXT |
| `status` | TEXT |
| `profile_path` | TEXT |
| `created_at` | DATETIME |
| `updated_at` | DATETIME |
| `last_authenticated_at` | DATETIME |
| `last_health_check_at` | DATETIME |
| `last_error` | TEXT |

Proposed `request_logs` table:

| Field | Type |
|---|---|
| `id` | INTEGER |
| `session_id` | TEXT |
| `method` | TEXT |
| `url` | TEXT |
| `status_code` | INTEGER |
| `duration_ms` | INTEGER |
| `created_at` | DATETIME |

Sensitive request headers, cookies, CSRF tokens and request bodies must not be stored in ordinary execution logs.

### Filesystem

Directory layout of a deployment:

```text
/opt/browser-relay/              application (root-owned, read-only to the services)
├── .venv/                       Python environment
├── ms-playwright/               Playwright's Chromium
└── novnc/                       noVNC static files (web/) and websockify (.venv/)

/var/lib/browser-relay/          state (systemd StateDirectory, owned by the service's dynamic user)
├── browser-profiles/
│   ├── rede-expressos/
│   └── another-service/
└── browser-relay.db

/etc/browser-relay/
├── config.toml
├── api-key                      root-only, passed to the service with LoadCredential=
└── vnc.passwd                   root-only, passed to Xvnc with LoadCredential=
```

Logs go to the systemd journal (`journalctl -u browser-relay`).

Browser profiles should be treated as sensitive authentication credentials. When backing up `/var/lib/browser-relay`, the browser caches (`.cache/`, `browser-profiles/*/Default/{Cache,Code Cache,GPUCache}`) can be excluded, and the SQLite database should be copied with `sqlite3 .backup` rather than as a live file.

On systemd versions that id-map dynamic users' state directories, the files show as owned by `nobody` outside the service; this is expected.

---

## Security

BrowserRelay provides access to authenticated browser sessions and must be deployed accordingly.

### API authentication

All management and request execution endpoints require API authentication.

API credentials must be stored outside the source repository.

### Network access

The service should not be exposed directly to the public internet.

Recommended deployment:

- API accessible through localhost or a private network.
- Remote browser accessible through Tailscale.
- VNC listening on localhost only and protected by a password; noVNC (plain HTTP) listening on localhost or a private address only.
- Chromium debugging interfaces never exposed externally. Playwright controls Chromium over a pipe, so no debugging port is opened.

### Request restrictions

The request executor must enforce:

- Explicit origin allowlists.
- HTTPS-only requests by default.
- Redirect destination validation.
- Restrictions against localhost and private-network destinations.
- Request and response size limits.
- Request timeouts.
- Header validation.

These controls help prevent BrowserRelay from becoming an unrestricted proxy or an SSRF vulnerability.

### Browser isolation

Each configured session should have an independent browser profile.

Browser profiles must only be accessible to the BrowserRelay service account.

Chromium renders third-party websites, so a browser compromise must not reach the rest of the host:

- Chromium's own sandbox stays enabled (`browser.sandbox = true`, the default; Playwright disables it unless asked). On Ubuntu 23.10 and later, unprivileged user namespaces are restricted by AppArmor, so the sandbox needs the profile in [`deploy/browser-relay-chromium.apparmor`](deploy/browser-relay-chromium.apparmor).
- The service runs as a systemd dynamic user that can read the application and write only its state directory, and cannot see `/home`.
- Running it as an ordinary login user (for example as a systemd user service) is discouraged: a browser escape would get that user's files, SSH keys and possibly sudo.

### Logging

Logs should contain operational information, such as:

- Session identifier.
- Request method.
- Request destination.
- Upstream status.
- Execution duration.
- Error details.

Authentication credentials must never be logged.

---

## Deployment

BrowserRelay is designed for a single-instance Linux deployment.

It runs on Ubuntu Server 26.04 (x86_64); the units and the AppArmor profile in [`deploy/`](deploy/) are written for it.

### Process layout

The service uses three systemd units, all running as dynamic users:

**browser-relay.service** runs FastAPI, the BrowserRelay core (session manager, request executor), Playwright and Chromium. Chromium is headed and draws on display `:99`.

**browser-relay-xvnc.service** runs TigerVNC's `Xvnc :99`: the virtual display, with a VNC server on localhost:5900 protected by a password.

**browser-relay-novnc.service** runs websockify, which serves noVNC and proxies it to the VNC server, so a human can log in from a web browser.

The BrowserRelay process owns the Chromium lifecycle. The desktop units provide visual access without managing browser instances. The display's X socket is abstract, so the units can keep private `/tmp` directories and still share it. If the display restarts, the browsers on it close; BrowserRelay marks those sessions as `error` and restarts them on the next background health check.

### Installation

As root, from a checkout of this repository:

```bash
# 1. System packages: the display, Chromium's shared libraries and basic fonts
apt-get install --no-install-recommends tigervnc-standalone-server tigervnc-tools \
    libasound2t64 libatk1.0-0t64 libatk-bridge2.0-0t64 libatspi2.0-0t64 libcairo2 libgbm1 \
    libnspr4 libnss3 libpango-1.0-0 libxcomposite1 libxdamage1 libxfixes3 libxrandr2 \
    fonts-liberation fonts-dejavu-core

# 2. Application, its Python environment and Playwright's Chromium
install -d /opt/browser-relay
rsync -a --exclude .git --exclude .venv ./ /opt/browser-relay/
cd /opt/browser-relay
UV_PYTHON_INSTALL_DIR=/opt/browser-relay/.python uv sync --no-dev --python 3.14
PLAYWRIGHT_BROWSERS_PATH=/opt/browser-relay/ms-playwright .venv/bin/playwright install chromium --no-shell

# 3. noVNC and websockify
mkdir -p novnc/web
curl -fsSL https://github.com/novnc/noVNC/archive/refs/tags/v1.6.0.tar.gz | tar -xz -C novnc/web --strip-components=1
uv venv --python .venv/bin/python novnc/.venv
uv pip install --python novnc/.venv/bin/python websockify

# 4. Configuration and secrets
install -d /etc/browser-relay
install -m 644 deploy/config.example.toml /etc/browser-relay/config.toml   # then edit it
python3 -c 'import secrets; print(secrets.token_urlsafe(32))' | install -m 600 /dev/stdin /etc/browser-relay/api-key
echo 'PASSWORD' | tigervncpasswd -f | install -m 600 /dev/stdin /etc/browser-relay/vnc.passwd   # max. 8 characters

# 5. AppArmor profile (Ubuntu) and units
install -m 644 deploy/browser-relay-chromium.apparmor /etc/apparmor.d/browser-relay-chromium
apparmor_parser -r /etc/apparmor.d/browser-relay-chromium
install -m 644 deploy/browser-relay*.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now browser-relay-xvnc browser-relay-novnc browser-relay
```

The noVNC unit listens on `127.0.0.1:6080`; change the address in `browser-relay-novnc.service` to a private address (for example the Tailscale IP) to reach it from another machine, at `http://<address>:6080/vnc.html`. The API listens on `server.host`/`server.port` from the configuration.

To upgrade, update `/opt/browser-relay` from the checkout (keeping `.venv`, `.python`, `ms-playwright` and `novnc`), run `uv sync` and `playwright install chromium` again as above, and restart `browser-relay`. Sessions that were running are restored.

### Why systemd?

systemd provides:

- Automatic startup.
- Process supervision.
- Restart policies.
- Journal logging.
- Service dependencies.
- Dedicated service users (dynamic users with private state directories).
- Filesystem and process restrictions.
- Secrets handed to services without making them readable to the service account at rest (`LoadCredential=`).

Docker is not required for the initial deployment.

### Remote access

Tailscale is recommended for accessing the remote desktop and API privately.

The remote desktop should have independent authentication and must not be exposed without access controls. VNC passwords are limited to 8 characters and noVNC is served over plain HTTP, so keep it on a private network.

### Cloudflare, Turnstile and similar bot checks

Playwright reports `navigator.webdriver = true`, which Cloudflare Turnstile and similar
bot checks treat as automation. The symptom is a challenge that never passes: clicking
"Verify you are human" shows "Verifying you are human. This may take a few seconds…"
and then resets to the checkbox with a new Ray ID.

Adding `--disable-blink-features=AutomationControlled` to `browser.args` makes
`navigator.webdriver` report `false`, and Cloudflare then accepts the browser (it may
grant clearance without showing a challenge at all). The example configuration in
[`deploy/config.example.toml`](deploy/config.example.toml) includes this flag.

Chromium displays an "unsupported command-line flag" infobar while the flag is set.
It is cosmetic, can be dismissed, and reappears whenever the browser is launched.

This only removes a false automation signal. BrowserRelay does not solve challenges:
if one is shown, a human still has to complete it through the remote desktop. The
health check should target a resource that only succeeds for an authenticated user;
a public page such as `/` returns 200 whether or not the session is logged in.

---

## Project Structure

Source layout:

```text
browser-relay/
├── pyproject.toml
├── README.md
├── .gitignore
│
├── src/
│   └── browser_relay/
│       ├── __init__.py
│       ├── main.py
│       ├── config.py
│       ├── errors.py
│       │
│       ├── api/
│       │   ├── __init__.py
│       │   ├── dependencies.py
│       │   ├── schemas.py
│       │   └── routes/
│       │       ├── health.py
│       │       ├── sessions.py
│       │       └── requests.py
│       │
│       ├── browser/
│       │   ├── manager.py
│       │   ├── context.py
│       │   └── page.py
│       │
│       ├── sessions/
│       │   ├── manager.py
│       │   ├── models.py
│       │   └── states.py
│       │
│       ├── requests/
│       │   ├── executor.py
│       │   ├── validation.py
│       │   └── models.py
│       │
│       └── storage/
│           ├── database.py
│           └── repositories.py
│
├── deploy/
│   ├── browser-relay.service
│   ├── browser-relay-xvnc.service
│   ├── browser-relay-novnc.service
│   ├── browser-relay-chromium.apparmor
│   └── config.example.toml
│
└── tests/
    ├── conftest.py
    ├── test_sessions.py
    ├── test_requests.py
    ├── test_validation.py
    └── test_api.py
```

---

## Development

### Requirements

- Python 3.14 or newer.
- Linux.
- Chromium dependencies.
- Playwright.
- FastAPI.
- SQLite.
- TigerVNC (`Xvnc`) and noVNC for remote browser access (deployment only; development and tests can run headless).

### Development environment

Create a virtual environment:

```bash
python -m venv .venv
source .venv/bin/activate
```

Install the project and development dependencies:

```bash
pip install -e ".[dev]"
```

Install Chromium:

```bash
playwright install chromium
```

Alternatively, use a system Chromium by setting `browser.executable_path` (for example on platforms without Playwright browser builds).

Create a development configuration and API key, for example:

```toml
# dev.toml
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
browser-relay --config dev.toml
```

Or run the development server with auto-reload (configuration is read from `BROWSER_RELAY_CONFIG`):

```bash
BROWSER_RELAY_CONFIG=dev.toml uvicorn browser_relay.main:app \
    --host 127.0.0.1 \
    --port 8080 \
    --reload
```

API documentation should be available at:

```text
http://127.0.0.1:8080/docs
```

### Testing

```bash
pytest
```

The tests launch real headless Chromium against local HTTP servers. Set `BROWSER_RELAY_TEST_CHROMIUM` to choose the Chromium binary (a `chromium` on `PATH` is used if present, otherwise Playwright's).

The test suite should cover:

- Browser initialization.
- Persistent profile handling.
- Session creation and termination.
- Session state transitions.
- Authentication health checks.
- HTTP request execution.
- Request validation.
- Origin restrictions.
- Error handling.
- API authentication.

Tests should use controlled local test servers rather than depending on third-party websites or CAPTCHA challenges.

---

## Roadmap

### Phase 1 — Browser Engine

- [x] Initialize Python project.
- [x] Configure Playwright.
- [x] Launch persistent Chromium contexts.
- [x] Configure the virtual display (TigerVNC `Xvnc`, replacing Xvfb + x11vnc).
- [x] Configure noVNC.
- [x] Implement remote browser access.
- [x] Verify persistence across restarts.

**Milestone:** A remotely accessible persistent browser. ✓

### Phase 2 — Session Management

- [x] Implement session manager.
- [x] Define session states.
- [x] Implement SQLite storage.
- [x] Implement session creation and termination.
- [x] Implement health checks.
- [x] Implement authentication-required detection.
- [x] Implement browser recovery.

**Milestone:** Programmatically manageable authenticated sessions.

### Phase 3 — Generic HTTP API

- [x] Implement FastAPI application.
- [x] Define request and response schemas.
- [x] Implement generic HTTP execution.
- [x] Support common HTTP methods.
- [x] Support JSON and raw request bodies.
- [x] Implement response serialization.
- [x] Implement request timeouts.
- [x] Implement concurrency controls.
- [x] Implement origin restrictions.
- [x] Implement API authentication.

**Milestone:** External applications can execute permitted HTTP requests through authenticated browser sessions.

### Phase 4 — Production Deployment

- [x] Implement systemd units.
- [x] Configure service users and permissions.
- [ ] Implement structured logging.
- [x] Implement browser crash recovery.
- [ ] Configure Tailscale access.
- [x] Secure the remote desktop.
- [x] Document installation and maintenance.

**Milestone:** A self-hosted BrowserRelay deployment.

### Future Improvements

Potential features for later releases:

- Web-based administration dashboard.
- Session activity monitoring.
- WebSocket notifications.
- Request execution queues.
- Configurable health-check strategies.
- Multiple browser engines.
- Browser context pooling.
- Optional website-specific adapters.
- Multiple API credentials with different permissions.
- Request tracing and metrics.
- Automated encrypted backups of session profiles.

---

## Limitations

BrowserRelay does not guarantee that an authenticated session will remain valid indefinitely.

Websites can:

- Expire sessions.
- Rotate authentication tokens.
- Require additional verification.
- Invalidate browser sessions.
- Change their API implementations.
- Restrict automated access through their terms or technical controls.

BrowserRelay does not solve CAPTCHA challenges, bypass access controls or guarantee access to protected endpoints.

Browser-based requests are subject to browser security policies, including CORS and same-origin restrictions.

Redirects are followed by the browser and their final destination is checked against the session's permitted origins afterwards. A redirect to a disallowed origin is reported as `ORIGIN_NOT_ALLOWED` and its response is discarded, but the redirected request has already been sent by then. Private-network checks resolve hostnames independently of Chromium and do not protect against DNS rebinding.

The service should only be used with websites and resources that the operator is authorized to access.

---

## Contributing

Contributions are welcome.

Before submitting changes:

1. Keep the core implementation independent of individual websites.
2. Preserve session isolation.
3. Follow existing code conventions.
4. Add tests for new functionality.
5. Avoid introducing unnecessary infrastructure dependencies.
6. Never include browser profiles, authentication cookies, API keys or other credentials in commits.

Bug reports and feature requests should include sufficient information to reproduce the issue without exposing sensitive authentication data.

---

## License

To be determined.

---

**BrowserRelay — Human authentication. Automated requests. Persistent sessions.**
