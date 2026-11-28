#!/bin/bash
# Runs Xvnc (display :99), noVNC/websockify (:6080) and BrowserRelay (:8080), and exits when
# any of them does. On SIGTERM, BrowserRelay is stopped first so that it closes its browsers
# cleanly (their sessions are restored on the next start), then the display.
set -euo pipefail

export DISPLAY=:99
VNC_DIR=/tmp/vnc
mkdir -p "$VNC_DIR" && chmod 700 "$VNC_DIR"

if [[ -n "${VNC_PASSWORD:-}" ]]; then
    printf '%s\n' "$VNC_PASSWORD" | tigervncpasswd -f > "$VNC_DIR/passwd"
    chmod 600 "$VNC_DIR/passwd"
    vnc_security=(-SecurityTypes VncAuth -PasswordFile "$VNC_DIR/passwd")
else
    echo "warning: VNC_PASSWORD is not set; noVNC on :6080 needs no password" >&2
    vnc_security=(-SecurityTypes None)
fi
unset VNC_PASSWORD

Xvnc :99 -geometry 1600x1000 -depth 24 -nolisten tcp -rfbport 5900 -localhost \
    "${vnc_security[@]}" -AlwaysShared -DisconnectClients=0 &
xvnc=$!
for _ in $(seq 100); do
    [[ -S /tmp/.X11-unix/X99 ]] && break
    sleep 0.1
done

websockify --web /opt/novnc 0.0.0.0:6080 127.0.0.1:5900 &
novnc=$!

browser-relay --config "$BROWSER_RELAY_CONFIG" &
relay=$!

stop() {
    trap - TERM INT
    kill -TERM "$relay" 2>/dev/null && wait "$relay" 2>/dev/null || true
    kill -TERM "$novnc" "$xvnc" 2>/dev/null || true
    wait 2>/dev/null || true
}
trap 'stop; exit 0' TERM INT

# Exit as soon as any process ends (the container's restart policy brings everything back).
set +e
wait -n "$xvnc" "$novnc" "$relay"
status=$?
echo "a process exited (status $status); stopping" >&2
stop
exit "$status"
