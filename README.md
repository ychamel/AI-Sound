# AI-sound (Tide)

A local, agent-driven game audio studio. Agents compose music, build sound families, score a scene, audition A/B, check and export a portable event bank through one set of typed operations, exposed as a CLI and an MCP stdio server. The first target game is **The Tide Gate**, a Godot 4 coastal causeway that plays the exported bank with no Python, model or agent running.

## Quick start

Python 3.12+ with NumPy, SciPy and jsonschema (see `pyproject.toml`); Godot 4.7.1 for the game.

```sh
uv venv .venv && uv pip install --python .venv/bin/python -e ".[test]"
.venv/bin/python -m tide health                                             # CPU path, worker and GPU state
.venv/bin/python -m tide validate --project examples/tide_gate
.venv/bin/python -m tide build --project examples/tide_gate --out build/gate_chime --target cue:gate_chime   # single cue
.venv/bin/python -m tide build --project examples/tide_gate --out build/footstep   --target event:footstep    # sound family
.venv/bin/python -m tide build --project examples/tide_gate --out build/replay     --target scene:replay      # full scene
.venv/bin/python -m tide audition --bank build/replay/bank/bank.json --out build                             # A/B page
.venv/bin/python -m tide export --bank build/replay/bank/bank.json --out build --use game
.venv/bin/python -m tide export --bank build/replay/bank/bank.json --out build --use pack
.venv/bin/python -m tide mcp                                                # same operations over MCP stdio
```

Walkthrough from brief to bank: [docs/release.md](docs/release.md). Play the game: [docs/godot.md](docs/godot.md).

In another MetaHarness game project, install the
[Tide CPU tool](.mh/tools/tide/SKILL.md) and use
[Tide generate](.mh/tools/tide-generate/SKILL.md) for local CUDA batches.

## Map

| Topic | Doc |
| --- | --- |
| Authoring files, build, cache, pins | [docs/authoring.md](docs/authoring.md) |
| Music, scores, clock, transitions | [docs/music.md](docs/music.md) |
| Source store, search, GPU worker, models | [docs/sources.md](docs/sources.md), [docs/models.md](docs/models.md) |
| CLI and MCP operations | [docs/operations.md](docs/operations.md) |
| Audition page and diagnostics | [docs/review.md](docs/review.md) |
| Godot runtime and game | [docs/godot.md](docs/godot.md) |
| Rights, exports, evidence, deliverables | [docs/release.md](docs/release.md), [docs/report.md](docs/report.md) |
| Agent skills | `skills/` |

## Status

The test report and per-criterion evidence are in [docs/report.md](docs/report.md); curated playable renders, exports and diagnostics are in `deliverables/`. Real GPU generation is OPEN until the host NVML/driver mismatch is fixed (a restart); see docs/sources.md. Engine timing was measured on Godot's Dummy audio driver, and no human listening review has been recorded.
