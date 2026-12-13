#!/usr/bin/env bash
# Serves example/ on loopback, runs example/audio-check.js at phone size, and stops the server.
# Usage: selftest.sh [port]   -> prints the result JSON; screenshot goes to $MH_TOOL_DATA/headless-browser/selftest.png
set -euo pipefail
TOOL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PORT="${1:-8765}"
SHOT="${MH_TOOL_DATA:?MH_TOOL_DATA must be set}/headless-browser/selftest.png"
mkdir -p "$(dirname "$SHOT")"

python3 -m http.server "$PORT" --bind 127.0.0.1 --directory "$TOOL_DIR/example" >/dev/null 2>&1 &
SERVER_PID=$!
trap 'kill "$SERVER_PID" 2>/dev/null || true' EXIT
for _ in $(seq 50); do curl -sf "http://127.0.0.1:$PORT/" >/dev/null && break; sleep 0.1; done

"$TOOL_DIR/run.sh" "http://127.0.0.1:$PORT/" "$TOOL_DIR/example/audio-check.js" \
  --viewport 390x844 --screenshot "$SHOT" --timeout 30
