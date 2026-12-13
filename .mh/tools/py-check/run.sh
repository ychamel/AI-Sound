#!/usr/bin/env bash
# Lint, format-check, type-check, byte-compile and test Python files (ruff, mypy, compileall,
# pytest), resolving imports against an existing venv (default: the shared sources-venv)
# without modifying it. Caches, temp files and .pyc files go under $MH_TOOL_DATA/py-check.
set -euo pipefail

USAGE="usage: run.sh <lint|format|types|compile|test|all|version> [--venv PATH] [--src DIR]... [--fix] [FILE_OR_DIR...] [-- EXTRA_TOOL_ARGS...]"

TOOL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
: "${MH_TOOL_DATA:?MH_TOOL_DATA must be set}"
DATA_DIR="$MH_TOOL_DATA/py-check"
UV="${UV:-$(command -v uv || echo /home/ychamel/.local/bin/uv)}"
export TMPDIR="$DATA_DIR/tmp" UV_CACHE_DIR="$MH_TOOL_DATA/uv" RUFF_CACHE_DIR="$DATA_DIR/cache/ruff"
# Keeps __pycache__ out of the checked source tree for every Python process started here.
export PYTHONPYCACHEPREFIX="$DATA_DIR/cache/pycache"

# Installs or refreshes the checker venv and the stubs folder when tools.txt/stubs.txt change.
ensure_installed() {
  local stamp="$DATA_DIR/installed.sha" want
  want="$(cat "$TOOL_DIR/tools.txt" "$TOOL_DIR/stubs.txt" | sha256sum | cut -c1-16)"
  [[ -x "$DATA_DIR/venv/bin/mypy" && "$(cat "$stamp" 2>/dev/null)" == "$want" ]] && return
  echo "py-check: installing ruff/mypy and stubs into $DATA_DIR" >&2
  rm -rf "$DATA_DIR/venv" "$DATA_DIR/stubs"
  "$UV" venv -q --python python3 "$DATA_DIR/venv"
  "$UV" pip install -q --python "$DATA_DIR/venv/bin/python" -r "$TOOL_DIR/tools.txt"
  "$UV" pip install -q --target "$DATA_DIR/stubs" --no-deps -r "$TOOL_DIR/stubs.txt"
  echo "$want" > "$stamp"
}

command="${1:-}"; shift || true
target_venv="${PY_CHECK_VENV:-$MH_TOOL_DATA/sources-venv}"
fix=0; paths=(); extra=(); src_roots=()
while (($#)); do
  case "$1" in
    --venv) target_venv="$2"; shift 2 ;;
    --src) src_roots+=("$(realpath "$2")"); shift 2 ;;
    --fix) fix=1; shift ;;
    --) shift; extra=("$@"); break ;;
    -h|--help) echo "$USAGE"; exit 0 ;;
    *) paths+=("$1"); shift ;;
  esac
done
case "$command" in lint|format|types|compile|test|all|version) ;; *) echo "$USAGE" >&2; exit 2 ;; esac
target_python="$target_venv/bin/python"
[[ -x "$target_python" ]] || { echo "py-check: no python at $target_python (use --venv)" >&2; exit 2; }
if [[ "$command" != version && ${#paths[@]} -eq 0 ]]; then echo "$USAGE" >&2; exit 2; fi

mkdir -p "$TMPDIR"
ensure_installed
BIN="$DATA_DIR/venv/bin"
# Per (working dir, target venv) key so concurrent projects don't share mypy/pytest state.
RUN_KEY="$(printf '%s|%s' "$PWD" "$target_venv" | sha256sum | cut -c1-12)"
SRC_PATH="$(IFS=:; echo "${src_roots[*]}")"

run_lint() {
  if ((fix)); then "$BIN/ruff" check --fix "${extra[@]}" "${paths[@]}"
  else "$BIN/ruff" check "${extra[@]}" "${paths[@]}"; fi
}
run_format() {
  if ((fix)); then "$BIN/ruff" format "${extra[@]}" "${paths[@]}"
  else "$BIN/ruff" format --check --diff "${extra[@]}" "${paths[@]}"; fi
}
run_types() {
  # Stubs ride on the target interpreter's sys.path (so mypy treats them as installed packages);
  # --src roots are first-party code, so they go on MYPYPATH and are checked like the given files.
  PYTHONPATH="$DATA_DIR/stubs" MYPYPATH="$SRC_PATH" "$BIN/mypy" --python-executable "$target_python" \
    --cache-dir "$DATA_DIR/cache/mypy/$RUN_KEY" "${extra[@]}" "${paths[@]}"
}
run_compile() {
  # Byte-compiles with the target interpreter: catches syntax errors for that Python version.
  "$target_python" -m compileall -q -f "${paths[@]}" \
    && echo "compiled ${#paths[@]} path(s) with $("$target_python" --version)"
}
run_test() {
  # The target venv's pytest, with its temp dirs and cache kept out of the source tree.
  PYTHONPATH="$SRC_PATH" "$target_python" -m pytest -p no:cacheprovider \
    --basetemp "$DATA_DIR/tmp/pytest-$RUN_KEY" "${extra[@]}" "${paths[@]}"
}

case "$command" in
  version)
    "$BIN/ruff" --version
    "$BIN/mypy" --version
    echo "target: $("$target_python" --version) at $target_venv"
    ;;
  lint) run_lint ;;
  format) run_format ;;
  types) run_types ;;
  compile) run_compile ;;
  test) run_test ;;
  all)
    # Runs every static check even after a failure, then reports which ones failed.
    status=0; summary=()
    for check in compile lint format types; do
      echo "== $check" >&2
      if "run_$check"; then summary+=("$check ok"); else summary+=("$check FAIL"); status=1; fi
    done
    echo "py-check: $(IFS=,; echo "${summary[*]}" | sed "s/,/, /g")"
    exit "$status"
    ;;
esac
