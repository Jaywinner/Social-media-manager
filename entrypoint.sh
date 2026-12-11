#!/usr/bin/env bash
set -euo pipefail

export DISPLAY="${DISPLAY:-:99}"

# Virtual display + VNC so the human can log in to real accounts in the browser.
Xvfb "$DISPLAY" -screen 0 1440x900x24 -nolisten tcp &
sleep 1
x11vnc -display "$DISPLAY" -rfbport 5900 -nopw -forever -shared -bg -quiet || true
websockify 6080 127.0.0.1:5900 >/tmp/websockify.log 2>&1 &

exec python -m freelancer dashboard --host 0.0.0.0 --port "${PORT:-8000}"
