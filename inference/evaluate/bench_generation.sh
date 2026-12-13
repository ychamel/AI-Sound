#!/usr/bin/env bash
# Run generation inside gpu_run and CLAP scoring in a plain shell.
set -euo pipefail
cd "$(dirname "$0")/../.."
export TIDE_INFERENCE_HOME="${TIDE_INFERENCE_HOME:-${MH_TOOL_DATA:?Set MH_TOOL_DATA or TIDE_INFERENCE_HOME}/tide-inference}"
export HF_HOME="$TIDE_INFERENCE_HOME/hf" HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
export XDG_CACHE_HOME="$TIDE_INFERENCE_HOME/cache" TMPDIR="$TIDE_INFERENCE_HOME/tmp"
export TORCHINDUCTOR_COMPILE_THREADS="${TORCHINDUCTOR_COMPILE_THREADS:-1}"
export TORCHINDUCTOR_CACHE_DIR="$TIDE_INFERENCE_HOME/inductor" TRITON_CACHE_DIR="$TIDE_INFERENCE_HOME/triton"
export PYTHONPATH="$PWD:$PWD/inference"
exec "$TIDE_INFERENCE_HOME/venv/bin/python" -m evaluate.bench_generation "$@"
