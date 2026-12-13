---
name: tide
description: Build, audition, check, and export Tide audio banks in a plain shell.
made_by: packager
why: Let other game projects author and ship Tide audio from MetaHarness.
---

# Tide

## Install in a game project

From your Godot project's root, copy the tool from an AI-sound checkout.
Set `MH_TOOL_DATA` to the project's tool-data directory in a plain shell.
Install with `uv` and Python 3.11 or newer.

```bash
mkdir -p .mh/tools
cp -R /path/to/AI-sound/.mh/tools/tide .mh/tools/
.mh/tools/tide/run.sh install /path/to/AI-sound
```

You can also pass a `tide-*.whl` file to `install`. Repeating the same install
reuses its venv. To update Tide, rerun `install` with the updated source.
CPU dependencies resolve through uv. Set `UV_OFFLINE=1` when the required
packages are in the local uv cache or available from a local wheel directory.

## Build a footstep event for Godot

Keep Tide authoring files under `audio/` in the game project. Create
`palette.json`, `mix.json`, one cue per take, and `events/footstep.json`.
Point each event take's `cue_id` at its cue. To use generated audio, run
[tide-generate](../tide-generate/SKILL.md) and set each cue's source layer
`source_id` to a returned ID. Use the source record's native frame range to
set `start_native` and `end_native`. See the AI-sound checkout's
`docs/authoring.md` for the document layout and `examples/tide_gate` for cues
and events.

```bash
tide=.mh/tools/tide/run.sh
"$tide" health
"$tide" validate --project audio
"$tide" build --project audio --target event:footstep --out build/footstep
"$tide" export --bank build/footstep/bank/bank.json --out tide-audio --use game
```

When the export succeeds, point `TideEngine.open` at the returned `bank`
under `res://tide-audio/exports/game/`. Keep the bank and its companion files
together. See the checkout's `docs/godot.md` for adding the runtime to a scene.
If a take is missing game clearance, inspect the returned rights report and
use a cleared take or obtain the owner's attestation before exporting it.

## Operations and exit codes

Run `.mh/tools/tide/run.sh --help` for the operation list after install.
The wrapper forwards arguments, working directory, and output to
`python -m tide`. Operations such as `health`, `validate`, `inspect`, `ingest`,
`search`, `build`, `revision`, `audition`, `check`, and `export` print a JSON
envelope. Use `mcp` for MCP stdio or `serve` for a local review page.
See the checkout's `docs/operations.md` for flags and envelope fields.

- `0` for success.
- `1` for a failed Tide operation. Read `error.code`, `error.path`, and `error.hint`.
- `2` for usage errors, missing installation, or CLI startup errors.
- Installer failures return the failing command's exit code and log to stderr.

The active venv is at `$MH_TOOL_DATA/tide/current/venv`. Tide records the
install source and keeps caches, temporary files, and earlier installations
under `$MH_TOOL_DATA/tide/`. Authoring files, native sources, and the Tide
project's `.tide/` cache stay with the game. Builds and exports go to the
`--out` directories.
