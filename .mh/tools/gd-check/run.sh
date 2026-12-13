#!/usr/bin/env bash
# Format-check and lint GDScript files with gdtoolkit (gdformat/gdlint). Check-only unless --fix.
set -euo pipefail

USAGE="usage: run.sh <format|lint|all|version> [--fix] FILE_OR_DIR... [-- EXTRA_TOOL_ARGS...]"

TOOL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
: "${MH_TOOL_DATA:?MH_TOOL_DATA must be set}"
DATA_DIR="$MH_TOOL_DATA/gd-check"
UV="${UV:-$(command -v uv || echo /home/ychamel/.local/bin/uv)}"
export TMPDIR="$DATA_DIR/tmp" UV_CACHE_DIR="$MH_TOOL_DATA/uv"

# Installs or refreshes the gdtoolkit venv when tools.txt changes.
ensure_installed() {
  local stamp="$DATA_DIR/installed.sha" want
  want="$(sha256sum < "$TOOL_DIR/tools.txt" | cut -c1-16)"
  [[ -x "$DATA_DIR/venv/bin/gdlint" && "$(cat "$stamp" 2>/dev/null)" == "$want" ]] && return
  echo "gd-check: installing gdtoolkit into $DATA_DIR" >&2
  rm -rf "$DATA_DIR/venv"
  "$UV" venv -q --python python3 "$DATA_DIR/venv"
  "$UV" pip install -q --python "$DATA_DIR/venv/bin/python" -r "$TOOL_DIR/tools.txt"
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
case "$command" in format|lint|all|version) ;; *) echo "$USAGE" >&2; exit 2 ;; esac
if [[ "$command" != version && ${#paths[@]} -eq 0 ]]; then echo "$USAGE" >&2; exit 2; fi

mkdir -p "$TMPDIR"
ensure_installed
BIN="$DATA_DIR/venv/bin"

run_format() {
  if ((fix)); then "$BIN/gdformat" "${extra[@]}" "${paths[@]}"
  else "$BIN/gdformat" --check --diff "${extra[@]}" "${paths[@]}"; fi
}
run_lint() {
  "$BIN/gdlint" "${extra[@]}" "${paths[@]}"
}

case "$command" in
  version)
    "$BIN/gdformat" --version
    "$BIN/gdlint" --version
    ;;
  format) run_format ;;
  lint) run_lint ;;
  all)
    # Runs both checks even after a failure, then reports which ones failed.
    status=0; summary=()
    for check in format lint; do
      echo "== $check" >&2
      if "run_$check"; then summary+=("$check ok"); else summary+=("$check FAIL"); status=1; fi
    done
    echo "gd-check: $(IFS=,; echo "${summary[*]}" | sed 's/,/, /g')"
    exit "$status"
    ;;
esac
