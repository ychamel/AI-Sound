---
name: tide-studio
description: Author, build, audition, revise, check, and export Tide Gate game audio.
---

# Tide studio

Turn the gameplay brief into a small, reviewable set of authored documents.
Inspect required game IDs first or choose one standalone target. Run `health`,
then follow this order: palette, documents, validate, build, audition, revise,
check, export. Use `examples.md` for checked-in cue, event, scene, A/B, and
music-duck calls.

## Keep ownership clear

| Work | Owner |
| --- | --- |
| Score, motifs, harmony, instruments and stems | M |
| Cues, events, buses, mix, scenes, validation and build | C |
| Godot playback and engine evidence | G |
| Native sources, search, generation and rights records | S |

Use the `sfx-specialist` for sound direction, source/take design, and focused
listening inspection. Keep game behavior and visual composition with G; keep
sound-design decisions with C and M so code and content edits can proceed
independently.

## Operation calls

CLI flags are generated from each operation schema. MCP `tools/call` uses the
same operation name and the JSON object shown below as `arguments`.

| Operation | CLI form | MCP `arguments` |
| --- | --- | --- |
| `health` | `python -m tide health` | `{}` |
| `validate` | `python -m tide validate --project <project> [--target <kind:id>]` | `{"project":"examples/tide_gate","target":"scene:replay"}` |
| `inspect` | `python -m tide inspect --project <project> [--events <json-array>]` | `{"project":"examples/tide_gate","events":["footstep","gate_unlock"]}` |
| `ingest` | `python -m tide ingest --project <project> --path <wav> --metadata <json-object>` | `{"project":"examples/tide_gate","path":"incoming/take.wav","metadata":{"tags":["gate"],"pitch_hz":880,"provenance":{"kind":"recording","origin":"studio take","input_hashes":[],"settings":{},"tools":{"recorder":"1"},"rights":{"holder":"Studio","license":"Original","evidence":["creator statement"],"game":"allow","pack":"unknown","attribution":"Studio"}},"parents":[]}}` |
| `search` | `python -m tide search --project <project> [--query <text>] [--tags <json-array>] [--limit <n>]` | `{"project":"examples/tide_gate","query":"gate","tags":["chime"],"limit":10}` |
| `generate` | `python -m tide generate --project <project> --kind <kind> --prompt <text> --seed <n> --duration-s <seconds>` | `{"project":"examples/tide_gate","kind":"ingredient","prompt":"bright glass strike","seed":4101,"duration_s":1.5}` |
| `job` | `python -m tide job --job-id <id> --action <action>` | `{"job_id":"returned-job-id","action":"status"}` |
| `build` | `python -m tide build --project <project> --out <dir> --target <kind:id> [--pin <manifest>]` | `{"project":"examples/tide_gate","out":"out/replay","target":"scene:replay"}` |
| `revision` | `python -m tide revision --project <project> --out <dir> --name <name> --action <action> [--items <selector>]` | `{"project":"examples/tide_gate","out":"out/replay","name":"approved","action":"restore","items":["mix:music"]}` |
| `audition` | `python -m tide audition --bank <bank.json> --out <dir> [--trace <trace.json>]` | `{"bank":"out/replay/bank/bank.json","out":"out/replay"}` |
| `check` | `python -m tide check --bank <bank.json> --out <dir> [--review <review.json>] [--engine <engine.json>] [--use <use>]` | `{"bank":"out/replay/bank/bank.json","out":"out/replay","use":"game"}` |
| `export` | `python -m tide export --bank <bank.json> --out <dir> --use <use>` (**OPEN**: release backend not merged) | `{"bank":"out/replay/bank/bank.json","out":"out/replay","use":"game"}` |

## Work offline and read failures

Treat an unavailable worker as a normal health state. `generate` and `job`
return `WORKER_UNAVAILABLE` when the local worker is stopped; they never switch
to another model or invent a successful result. Keep CPU authoring, build and
review usable without inference. Release is also worker-independent, but its
backend is **OPEN** until `tide.release` is integrated.

The `tide.release` backend is not merged in this worktree. Treat export as
**OPEN** until the release library is integrated and its rights checks run.

On failure, read the envelope’s `error.code`, `error.path`, `error.message`, and
optional `error.hint`. Fix the cited document or input, then rerun the narrow
operation. For `CHECK_FAILED`, open the report at `error.path`. Keep listener
judgments separate from measured issues and verify rights independently for
`game` and `pack` exports.
