#!/usr/bin/env bash
# Assemble each self-contained task brief: header + the spec sections it quotes.
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p briefs
build() {  # name, spec sections (space separated), header file
  local name=$1 sections=$2
  { cat "headers/$name.md"; for s in $sections; do echo; cat "spec/$s.md"; done; } > "briefs/$name.md"
}
build T1-clock "common clock"
build T2-instruments "common instruments"
build T3-transport "common transport playback"
build T4-validate-compile "common validate"
build T5-render "common render"
build T6-example "common example"
build T7-docs "common"
