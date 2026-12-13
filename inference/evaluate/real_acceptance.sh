#!/usr/bin/env bash
# Run from any directory after inference/setup.sh and explicit weight fetch.
# TIDE_REAL_GPU=1 inference/evaluate/real_acceptance.sh [--model ID ...]
# --allow-cpu explicitly opts into CPU observations only. No weights are fetched.
set -euo pipefail
cd "$(dirname "$0")/../.."
export TIDE_INFERENCE_HOME="${TIDE_INFERENCE_HOME:-${XDG_DATA_HOME:-$HOME/.local/share}/tide/inference}"
export HF_HOME="$TIDE_INFERENCE_HOME/hf" UV_CACHE_DIR="$TIDE_INFERENCE_HOME/uv"
export XDG_CACHE_HOME="$TIDE_INFERENCE_HOME/cache" TMPDIR="$TIDE_INFERENCE_HOME/tmp"
export HF_HUB_OFFLINE=1 PYTHONPATH="$PWD:$PWD/inference"
exec "$TIDE_INFERENCE_HOME/venv/bin/python" -m tide_inference.evaluate_real "$@"
