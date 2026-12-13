#!/usr/bin/env bash
set -euo pipefail
export TIDE_INFERENCE_HOME="${TIDE_INFERENCE_HOME:-${XDG_DATA_HOME:-$HOME/.local/share}/tide/inference}"
python="$TIDE_INFERENCE_HOME/venv/bin/python"
if [[ ! -x "$python" ]]; then
    echo "Missing $python. Run inference/setup.sh first." >&2
    exit 1
fi
export HF_HOME="$TIDE_INFERENCE_HOME/hf" HF_HUB_OFFLINE=1
export XDG_CACHE_HOME="$TIDE_INFERENCE_HOME/cache" TMPDIR="$TIDE_INFERENCE_HOME/tmp"
# Single-threaded compilation also works without writable shared-memory semaphores.
export TORCHINDUCTOR_COMPILE_THREADS="${TORCHINDUCTOR_COMPILE_THREADS:-1}"
export TORCHINDUCTOR_CACHE_DIR="$TIDE_INFERENCE_HOME/inductor" TRITON_CACHE_DIR="$TIDE_INFERENCE_HOME/triton"
cd "$(dirname "$0")"
export PYTHONPATH="$PWD/..${PYTHONPATH:+:$PYTHONPATH}"
exec "$python" -m tide_inference.serve "$@"
