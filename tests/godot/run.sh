#!/usr/bin/env bash
# Run from any directory. Override BANK and OUT for exported game evidence.
set -euo pipefail
cd "$(dirname "$0")/../.."
export XDG_CACHE_HOME="$PWD/build/xdg/c" XDG_CONFIG_HOME="$PWD/build/xdg/f"
export XDG_DATA_HOME="$PWD/build/xdg/d" XDG_STATE_HOME="$PWD/build/xdg/s"
godot=${GODOT:-/home/ychamel/.local/share/godot-versions/godot-4.7.1}
bank=${BANK:-build/godot_fixture/bank/bank.json}
out=${OUT:-build/godot_stress}
mkdir -p "$out"
trap 'printf "Wall time %ds\n" "$SECONDS"' EXIT

run_check() {
    local name=$1
    shift
    local log="$out/$name.log"
    if ! "$@" >"$log" 2>&1 || grep -Eq '^(SCRIPT ERROR|ERROR):' "$log"; then
        printf '%-30s failed\n' "$name"
        tail -40 "$log"
        exit 1
    fi
    printf '%-30s verified\n' "$name"
}

python3 tests/godot/fixture/make_bank.py --out build/godot_fixture
run_check import "$godot" --headless --path godot --import
run_check compile "$godot" --headless --path godot --check-only -s res://driver/stress_driver.gd
python3 -m unittest discover -s tests/godot -p test_check_engine.py
for script in godot/checks/check_*.gd; do
    run_check "$(basename "$script" .gd)" timeout 45 "$godot" --headless --path godot \
        -s "res://${script#godot/}"
done
run_check stress timeout 150 "$godot" --headless --audio-driver Dummy --path godot \
    -s res://driver/stress_driver.gd -- --bank "$bank" --out "$out" --case all
python3 tests/godot/check_engine.py "$out/engine.json" --bank "$bank"
