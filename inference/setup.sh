#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
export TIDE_INFERENCE_HOME="${TIDE_INFERENCE_HOME:-${XDG_DATA_HOME:-$HOME/.local/share}/tide/inference}"
export UV_CACHE_DIR="$TIDE_INFERENCE_HOME/uv" HF_HOME="$TIDE_INFERENCE_HOME/hf"
export UV_PYTHON_INSTALL_DIR="$TIDE_INFERENCE_HOME/python" TMPDIR="$TIDE_INFERENCE_HOME/tmp"
export XDG_CACHE_HOME="$TIDE_INFERENCE_HOME/cache"
echo "Installing several GB of inference dependencies (without weights) in $TIDE_INFERENCE_HOME" >&2
mkdir -p "$TMPDIR"
UV_PROJECT_ENVIRONMENT="$TIDE_INFERENCE_HOME/venv" uv sync --project inference --frozen
