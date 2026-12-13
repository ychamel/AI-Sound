# Tide studio example calls

These calls use the checked-in `examples/tide_gate` fixture. Run them from the
repository root. The first deliverables are a standalone chime, the footstep
event family, and the fixed replay scene.

## Cue, event family, and scene

```bash
python -m tide health
python -m tide inspect --project examples/tide_gate --events '["footstep","gate_unlock"]'
python -m tide validate --project examples/tide_gate --target cue:gate_chime
python -m tide build --project examples/tide_gate --out out/gate_chime --target cue:gate_chime
python -m tide audition --bank out/gate_chime/bank/bank.json --out out/gate_chime
python -m tide validate --project examples/tide_gate --target event:footstep
python -m tide build --project examples/tide_gate --out out/footstep --target event:footstep
python -m tide audition --bank out/footstep/bank/bank.json --out out/footstep
python -m tide validate --project examples/tide_gate --target scene:replay
python -m tide build --project examples/tide_gate --out out/replay --target scene:replay
python -m tide audition --bank out/replay/bank/bank.json --out out/replay
python -m tide check --bank out/replay/bank/bank.json --out out/replay
```

The event target is `event:footstep`; the event document supplies the surface
family and its stone/wet-wood takes. A successful build returns its `bank`,
`build`, cache counts and affected events. Audition returns review, metrics,
diagnostics, notes, and a serve command. Check the measured report before
export; review and export permissions are separate.

**OPEN — release backend not merged:** run this only after `tide.release` is
integrated and `check` returns `passed: true`.

```bash
python -m tide export --bank out/replay/bank/bank.json --out out/replay --use game
```

For direct CLI/MCP parity, `--json` supplies the complete schema-shaped object:

```bash
python -m tide build --json '{"project":"examples/tide_gate","out":"out/replay","target":"scene:replay"}'
```

## Two sound directions

The fixture includes matched four-second `scene:moment_glass` and
`scene:moment_bronze` targets. They trigger the same gate moment with different
authored event/cue choices. Build and audition both, then pair their reviews.
The review server selects profile A from the first review and profile B from
the second when both profiles exist.

```bash
python -m tide validate --project examples/tide_gate --target scene:moment_glass
python -m tide build --project examples/tide_gate --out out/moment_glass --target scene:moment_glass
python -m tide audition --bank out/moment_glass/bank/bank.json --out out/moment_glass
python -m tide validate --project examples/tide_gate --target scene:moment_bronze
python -m tide build --project examples/tide_gate --out out/moment_bronze --target scene:moment_bronze
python -m tide audition --bank out/moment_bronze/bank/bank.json --out out/moment_bronze
python -m tide serve --review out/moment_glass/review/review.json --other out/moment_bronze/review/review.json
```

For a new prompt-led source instead, ask `sfx-specialist` to help design two
distinct directions, then submit separately with different seeds. Generation
requires the local inference worker; with it stopped, expect
`WORKER_UNAVAILABLE`, not a fallback. Poll or cancel a returned job using its
`job_id`.

```bash
python -m tide generate --project examples/tide_gate --kind ingredient --prompt "clear upper glass gate chime with a short decay" --seed 4101 --duration-s 1.5 --tags '["gate_chime","glass"]'
python -m tide generate --project examples/tide_gate --kind ingredient --prompt "low bronze gate chime with a warm, restrained tail" --seed 4102 --duration-s 1.5 --tags '["gate_chime","bronze"]'
python -m tide job --job-id returned-job-id --action status
```

The real worker/model run is **OPEN** while `health` reports the worker
unavailable. Keep generated source provenance and game/pack rights explicit.

## Pin and change only the music duck

Copy `examples/tide_gate` to a writable project such as `work/tide_gate` before
editing. Pin an approved replay, change only the B-profile music duck in
`mix.json`, then diff and rebuild. Inspect `build.json`: cue/stem misses should
remain zero and the resolved trace should be reused. This fixture's replay
proof is fixed at −5 dB; a deliberate depth change to −4.5 dB should be caught
by `check` as `CHECK_FAILED` (`envelope_score`). Restore that selector before
shipping the fixed replay. Keep only a mix change that passes its checks.

```bash
python -m tide build --project work/tide_gate --out out/replay --target scene:replay
python -m tide revision --project work/tide_gate --out out/replay --name replay-approved --action pin
# Change only profiles.B[0].depth_db in work/tide_gate/mix.json to -4.5.
python -m tide revision --project work/tide_gate --out out/replay --name replay-approved --action diff
python -m tide build --project work/tide_gate --out out/replay-duck --target scene:replay
python -m tide audition --bank out/replay-duck/bank/bank.json --out out/replay-duck
python -m tide check --bank out/replay-duck/bank/bank.json --out out/replay-duck
python -m tide revision --project work/tide_gate --out out/replay-duck --name replay-approved --action restore --items mix:music
python -m tide build --project work/tide_gate --out out/replay-restored --target scene:replay
python -m tide audition --bank out/replay-restored/bank/bank.json --out out/replay-restored
python -m tide check --bank out/replay-restored/bank/bank.json --out out/replay-restored
```

For a mix-only candidate that passes its checks and is approved, choose keep
instead of restore. Do not run both actions for the same candidate:

```bash
python -m tide revision --project work/tide_gate --out out/replay-duck --name replay-approved --action keep --items mix:music
```

The fixed proof expects B’s duck on `score` and `pulse` only. See
[`docs/review.md`](../../docs/review.md) for the exact frames and thresholds.
