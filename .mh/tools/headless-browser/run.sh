#!/usr/bin/env bash
# Runs a JS test script inside a page in headless Chromium and prints one JSON result line.
# Downloads a pinned chrome-headless-shell into $MH_TOOL_DATA/headless-browser/ on first use.
set -euo pipefail

CHROME_VERSION="${HEADLESS_BROWSER_CHROME_VERSION:-159.0.8154.59}"
TOOL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DATA_DIR="${MH_TOOL_DATA:?MH_TOOL_DATA must be set}/headless-browser"
CHROME_DIR="$DATA_DIR/chrome-$CHROME_VERSION"
NODE="${NODE:-$(command -v node || echo /home/ychamel/.local/lib/node-v24.19.0-linux-x64/bin/node)}"

if [[ ! -x "$CHROME_DIR/chrome-headless-shell" ]]; then
  echo "headless-browser: fetching chrome-headless-shell $CHROME_VERSION into $CHROME_DIR" >&2
  mkdir -p "$DATA_DIR"
  staging="$(mktemp -d "$DATA_DIR/dl.XXXXXX")"
  curl -sSfLo "$staging/shell.zip" \
    "https://storage.googleapis.com/chrome-for-testing-public/$CHROME_VERSION/linux64/chrome-headless-shell-linux64.zip"
  unzip -q "$staging/shell.zip" -d "$staging"
  mv "$staging/chrome-headless-shell-linux64" "$CHROME_DIR"
  rm -rf "$staging"
fi

exec "$NODE" "$TOOL_DIR/driver.mjs" --chrome "$CHROME_DIR/chrome-headless-shell" --data-dir "$DATA_DIR" "$@"
