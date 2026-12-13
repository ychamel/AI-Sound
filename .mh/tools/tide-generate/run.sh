#!/usr/bin/env bash
# Run the GPU batch with the consumer's installed Tide CPU package.
set -euo pipefail

tool_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [[ "${1:-}" == --help || "${1:-}" == -h ]]; then
  exec python3 -I "$tool_dir/batch.py" --help
fi
if [[ -z "${MH_TOOL_DATA:-}" ]]; then
  echo 'tide-generate: set MH_TOOL_DATA to the project tool-data directory.' >&2
  exit 2
fi
current="$MH_TOOL_DATA/tide/current"
if [[ ! -x "$current/venv/bin/python" ]]; then
  echo 'tide-generate: install Tide with .mh/tools/tide/run.sh first.' >&2
  exit 2
fi
install_dir="$(realpath -e -- "$current")"
exec "$install_dir/venv/bin/python" -I "$tool_dir/batch.py" "$@"
