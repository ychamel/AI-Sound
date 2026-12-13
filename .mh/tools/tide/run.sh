#!/usr/bin/env bash
# Install the CPU package once per source version and forward Tide CLI operations.
set -euo pipefail

usage() {
  echo 'Usage: run.sh install <AI-sound checkout or Tide wheel>'
  echo '       run.sh <operation> [arguments...]'
}

if [[ "${1:-}" == install && "${2:-}" == --help && $# == 2 ]]; then
  usage
  exit 0
fi
if (($# == 0)) || [[ "$1" == install && $# != 2 ]]; then
  usage >&2
  exit 2
fi
if [[ "${1:-}" == --help || "${1:-}" == -h ]]; then
  usage
  if [[ ! -x "${MH_TOOL_DATA:-}/tide/current/venv/bin/python" ]]; then
    exit 0
  fi
fi

if [[ -z "${MH_TOOL_DATA:-}" ]]; then
  echo 'tide: set MH_TOOL_DATA to the project tool-data directory.' >&2
  exit 2
fi
data_dir="$MH_TOOL_DATA/tide"

install_tide() (
  checkout=''
  source="$(realpath -e -- "$1")" || return 2
  if [[ -f "$source/pyproject.toml" && -f "$source/tide/__main__.py" ]]; then
    checkout="$source"
  elif [[ ! -f "$source" || "${source##*/}" != tide-*.whl ]]; then
    echo 'tide: supply an AI-sound checkout or a tide-*.whl file.' >&2
    return 2
  fi
  uv="${UV:-uv}"
  if ! command -v "$uv" >/dev/null; then
    echo 'tide: install uv or set UV to its executable.' >&2
    return 2
  fi

  mkdir -p "$data_dir/installs" "$data_dir/tmp"
  data_dir="$(realpath -e -- "$data_dir")"
  export TMPDIR="$data_dir/tmp" UV_CACHE_DIR="$data_dir/uv-cache" UV_NO_PROGRESS=1
  exec 9>"$data_dir/install.lock"
  flock 9
  candidate="$(mktemp -d "$data_dir/installs/install.XXXXXXXX")"
  # Publish only a complete install. Earlier runs may still use the old venv.
  trap 'if [[ "$(readlink "$data_dir/current" || true)" != "$candidate" ]]; then rm -rf -- "$candidate"; fi' EXIT
  input="$candidate/input"
  mkdir "$input"
  if [[ -n "$checkout" ]]; then
    # Build from a snapshot so setuptools can use a read-only checkout.
    tar -C "$checkout" --exclude=__pycache__ --exclude='*.pyc' -cf - pyproject.toml tide \
      | tar -C "$input" -xf -
  else
    cp -- "$source" "$input/"
  fi
  fingerprint="$(cd "$input" && find . -type f -print0 | sort -z | xargs -0 sha256sum | sha256sum)"
  if [[ -x "$data_dir/current/venv/bin/python" && -f "$data_dir/current/fingerprint" ]] \
    && [[ "$(<"$data_dir/current/source")" == "$source" && "$(<"$data_dir/current/fingerprint")" == "$fingerprint" ]]; then
    echo "tide: already installed from $source"
    return 0
  fi
  if [[ -z "$checkout" ]]; then
    input="$input/${source##*/}"
  fi
  "$uv" venv --python '>=3.11' --no-python-downloads "$candidate/venv"
  "$uv" pip install --python "$candidate/venv/bin/python" "$input"
  "$candidate/venv/bin/python" -I -c 'import tide'
  rm -rf -- "$candidate/input"
  printf '%s\n' "$source" > "$candidate/source"
  printf '%s\n' "$checkout" > "$candidate/checkout"
  printf '%s\n' "$fingerprint" > "$candidate/fingerprint"
  ln -s "$candidate" "$candidate/current"
  mv -Tf "$candidate/current" "$data_dir/current"
  echo "tide: installed from $source"
)

if [[ "$1" == install ]]; then
  install_tide "$2"
  exit
fi

if [[ ! -x "$data_dir/current/venv/bin/python" ]]; then
  echo 'tide: run install <AI-sound checkout or Tide wheel> first.' >&2
  exit 2
fi
install_dir="$(realpath -e -- "$data_dir/current")"
exec "$install_dir/venv/bin/python" -I -m tide "$@"
