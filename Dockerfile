# syntax=docker/dockerfile:1
#
# BrowserRelay with its login desktop in one image:
#   API    :8080   (BrowserRelay, Playwright's Chromium headed on display :99)
#   noVNC  :6080   (websockify -> Xvnc on localhost:5900)
# State (browser profiles = logins, SQLite database) lives in the /data volume.

FROM python:3.14-slim-trixie

ARG PLAYWRIGHT_VERSION=1.65.2
ARG NOVNC_VERSION=1.6.0
ARG WEBSOCKIFY_VERSION=0.13.0

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PLAYWRIGHT_BROWSERS_PATH=/opt/ms-playwright \
    BROWSER_RELAY_CONFIG=/etc/browser-relay/config.toml \
    PATH=/opt/browser-relay/.venv/bin:$PATH

# Display, init, fonts, and libatomic1 for Playwright's bundled Node.js
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
        tigervnc-standalone-server tigervnc-tools tini libatomic1 fonts-liberation fonts-dejavu-core \
 && rm -rf /var/lib/apt/lists/*

# Playwright's Chromium and its system libraries (before the source, so code changes keep this layer)
RUN python -m venv /opt/browser-relay/.venv \
 && pip install "playwright==${PLAYWRIGHT_VERSION}" "websockify==${WEBSOCKIFY_VERSION}" \
 && playwright install --with-deps --no-shell chromium \
 && rm -rf /var/lib/apt/lists/*

# noVNC (static files)
RUN python - <<PY
import io, tarfile, urllib.request
url = "https://github.com/novnc/noVNC/archive/refs/tags/v${NOVNC_VERSION}.tar.gz"
data = urllib.request.urlopen(url, timeout=120).read()
with tarfile.open(fileobj=io.BytesIO(data)) as tar:
    members = []
    for m in tar.getmembers():
        parts = m.name.split("/", 1)
        if len(parts) == 2 and parts[1] and not parts[1].startswith(("tests/", "docs/", "snap/", "utils/")):
            m.name = parts[1]
            members.append(m)
    tar.extractall("/opt/novnc", members=members, filter="data")
PY
RUN ln -s vnc.html /opt/novnc/index.html

# BrowserRelay
WORKDIR /opt/browser-relay
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install . && pip check

COPY docker/config.toml /etc/browser-relay/config.toml
COPY docker/entrypoint.sh /usr/local/bin/browser-relay-entrypoint

# /tmp/.X11-unix must exist (Xvnc runs unprivileged and cannot create it)
RUN useradd --uid 1000 --user-group --home-dir /data --no-create-home relay \
 && install -d -o relay -g relay -m 0700 /data \
 && install -d -m 1777 /tmp/.X11-unix
USER relay
VOLUME /data
EXPOSE 8080 6080

HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/api/v1/health', timeout=4)"

ENTRYPOINT ["/usr/bin/tini", "--", "/usr/local/bin/browser-relay-entrypoint"]
