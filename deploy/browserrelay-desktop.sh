#!/usr/bin/env bash
# Virtual display + VNC + noVNC for human authentication.
#
# Chromium is launched by browserrelay.service on $DISPLAY; this script only
# provides visual access to that display. VNC listens on localhost only and is
# password protected; noVNC (websockify) listens on $NOVNC_LISTEN, which should
# be a private address such as the Tailscale interface.
set -euo pipefail

DISPLAY_NUM="${DISPLAY_NUM:-:99}"
SCREEN="${SCREEN:-1600x1000x24}"
VNC_PORT="${VNC_PORT:-5900}"
NOVNC_LISTEN="${NOVNC_LISTEN:-127.0.0.1:6080}"
NOVNC_WEB="${NOVNC_WEB:-/usr/share/novnc}"
VNC_PASSWD_FILE="${VNC_PASSWD_FILE:-/etc/browserrelay/vnc.passwd}"

if [[ ! -r "$VNC_PASSWD_FILE" ]]; then
    echo "missing VNC password file $VNC_PASSWD_FILE (create with: x11vnc -storepasswd)" >&2
    exit 1
fi

pids=()
cleanup() { kill "${pids[@]}" 2>/dev/null || true; wait || true; }
trap cleanup EXIT INT TERM

Xvfb "$DISPLAY_NUM" -screen 0 "$SCREEN" -nolisten tcp &
pids+=($!)
for _ in $(seq 50); do
    [[ -e "/tmp/.X11-unix/X${DISPLAY_NUM#:}" ]] && break
    sleep 0.1
done

x11vnc -display "$DISPLAY_NUM" -rfbport "$VNC_PORT" -localhost -forever -shared \
    -rfbauth "$VNC_PASSWD_FILE" -quiet &
pids+=($!)

websockify --web "$NOVNC_WEB" "$NOVNC_LISTEN" "127.0.0.1:$VNC_PORT" &
pids+=($!)

# Exit (and let systemd restart everything) as soon as any component dies.
wait -n
