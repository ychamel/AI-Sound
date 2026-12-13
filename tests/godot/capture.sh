#!/usr/bin/env bash
# Render one autowalk and publish only artifacts from that run.
set -euo pipefail
cd "$(dirname "$0")/../.."

bank=${1:-build/exports/game/bank.json}
if [[ ! -f "$bank" ]]; then
    echo "Missing bank: $bank. Pass the exported bank.json path as the first argument." >&2
    exit 1
fi
bank=$(realpath "$bank")
godot=${GODOT:-godot}
export XDG_CACHE_HOME="$PWD/build/xdg/c" XDG_CONFIG_HOME="$PWD/build/xdg/f"
export XDG_DATA_HOME="$PWD/build/xdg/d" XDG_STATE_HOME="$PWD/build/xdg/s"
output="$PWD/build/godot/captures"
mkdir -p "$output"
run=$(mktemp -d "$output/run.XXXXXXXX")
trap 'rm -rf "$run"' EXIT
export TMPDIR="$run"

"$godot" --headless --path godot --import
LIBGL_ALWAYS_SOFTWARE=1 xvfb-run -a -s "-screen 0 1280x720x24" \
    "$godot" --path godot --rendering-method gl_compatibility --rendering-driver opengl3 \
    --audio-driver Dummy --resolution 1280x720 res://game/tide_gate.tscn -- \
    --bank "$bank" --autowalk --capture-dir "$run" --engine-log "$run/engine.json"

files=(shore.png approach.png unlock.png inside.png engine.json)
for file in "${files[@]}"; do
    if [[ ! -s "$run/$file" ]]; then
        echo "Missing capture $file. Check the autowalk milestones and display logs." >&2
        exit 1
    fi
done
mv "${files[@]/#/$run/}" "$output/"
echo "Saved walk captures and engine log in $output"
