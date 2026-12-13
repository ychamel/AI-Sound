#!/usr/bin/env bash
# Lint and format-check Markdown files with markdownlint-cli2 and prettier. Check-only unless --fix.
set -euo pipefail

USAGE="usage: run.sh <lint|format|all|version> [--fix] FILE... [-- EXTRA_TOOL_ARGS...]"

TOOL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
: "${MH_TOOL_DATA:?MH_TOOL_DATA must be set}"
DATA_DIR="$MH_TOOL_DATA/md-check"
NODE_BIN="${NODE_BIN:-/home/ychamel/.local/lib/node-v24.19.0-linux-x64/bin}"
export PATH="$NODE_BIN:$PATH" TMPDIR="$DATA_DIR/tmp" npm_config_cache="$DATA_DIR/npm-cache"

# Installs or refreshes the pinned node packages when package.json changes.
ensure_installed() {
  local stamp="$DATA_DIR/installed.sha" want
  want="$(sha256sum < "$TOOL_DIR/package.json" | cut -c1-16)"
  [[ -x "$DATA_DIR/node_modules/.bin/prettier" && "$(cat "$stamp" 2>/dev/null)" == "$want" ]] && return
  echo "md-check: installing markdownlint-cli2 and prettier into $DATA_DIR" >&2
  cp "$TOOL_DIR/package.json" "$DATA_DIR/package.json"
  npm install --prefix "$DATA_DIR" --no-audit --no-fund --silent
  echo "$want" > "$stamp"
}

command="${1:-}"; shift || true
fix=0; paths=(); extra=()
while (($#)); do
  case "$1" in
    --fix) fix=1; shift ;;
    --) shift; extra=("$@"); break ;;
    -h|--help) echo "$USAGE"; exit 0 ;;
    *) paths+=("$1"); shift ;;
  esac
done
case "$command" in lint|format|all|version) ;; *) echo "$USAGE" >&2; exit 2 ;; esac
if [[ "$command" != version && ${#paths[@]} -eq 0 ]]; then echo "$USAGE" >&2; exit 2; fi

mkdir -p "$TMPDIR"
ensure_installed
BIN="$DATA_DIR/node_modules/.bin"

run_lint() {
  if ((fix)); then "$BIN/markdownlint-cli2" --fix "${extra[@]}" "${paths[@]}"
  else "$BIN/markdownlint-cli2" "${extra[@]}" "${paths[@]}"; fi
}
run_format() {
  if ((fix)); then "$BIN/prettier" --write "${extra[@]}" "${paths[@]}"
  else "$BIN/prettier" --check "${extra[@]}" "${paths[@]}"; fi
}

case "$command" in
  version)
    echo "markdownlint-cli2 $("$BIN/markdownlint-cli2" --help 2>&1 | head -1 | grep -oE 'v[0-9.]+' | head -1)"
    echo "prettier $("$BIN/prettier" --version)"
    ;;
  lint) run_lint ;;
  format) run_format ;;
  all)
    # Runs both checks even after a failure, then reports which ones failed.
    status=0; summary=()
    for check in lint format; do
      echo "== $check" >&2
      if "run_$check"; then summary+=("$check ok"); else summary+=("$check FAIL"); status=1; fi
    done
    echo "md-check: $(IFS=,; echo "${summary[*]}" | sed 's/,/, /g')"
    exit "$status"
    ;;
esac
