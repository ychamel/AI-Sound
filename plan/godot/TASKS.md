# Godot tasks (G · GOD-)

Tiers: **S** = tiered-worker-v2, **M** = tiered-mid-worker-v2. Every worker gets `briefs/COMMON.md` + its brief. Each task has an exclusive file scope. "Pre" = lead-written stub + failing acceptance check committed before dispatch (wave 0).

| Task | Scope (exclusive) | Tier | Deps | Done when |
| --- | --- | --- | --- | --- |
| G1 fixture | `tests/godot/fixture/` | S | – | generator builds fixture bank + trace, self-test passes |
| G2 bank | `godot/audio/tide_bank.gd`, `godot/checks/check_bank.gd`(pre) | S | G1 | check_bank passes incl. 5 failure cases |
| G3 selection | `godot/audio/tide_selection.gd`, `checks/check_selection.gd`(pre) | S | G1 | parity with fixture trace plays |
| G4 voices | `godot/audio/tide_voices.gd`, `checks/check_voices.gd`(pre) | S | – | budget/steal vectors pass |
| G5 schedule | `godot/audio/tide_music_schedule.gd`, `checks/check_music_schedule.gd`(pre) | M | G1 | parity with fixture trace decisions + vectors |
| G6 math | `godot/audio/tide_spatial.gd`, `tide_duck.gd`, `checks/check_math.gd` | S | – | duck envelope = trace.v1 numbers (−5 dB @1680, hold to 20640, 0 @54720) |
| G7 bindings | `godot/audio/tide_clock.gd`, `tide_mix.gd`, `tide_observer.gd`, `checks/check_bindings.gd` | M | G2,G6 | buses match manifest; clock monotone, pause freezes; observer json valid |
| G8 events | `godot/audio/tide_event_player.gd`, `checks/check_events.gd` | M | G2,G3,G4,G6,G7 | one-shot/bed/sustain/stop/steal with real Dummy playback, zero orphans |
| G9 music | `godot/audio/tide_music_player.gd`, `checks/check_music.gd` | M | G2,G5,G7 | levels/sections/crossfade/stinger/pause observed in engine, drift logged |
| G10 engine | `godot/audio/tide_engine.gd`, `checks/check_engine_smoke.gd` | M | G7–G9 | API of ARCHITECTURE.md; smoke plays replay actions |
| G11 world | `godot/game/world/`, `godot/game/tide_gate_world.tscn` | S | – | causeway/gate/enclosure/sea/sky scene renders (xvfb), no audio |
| G12 gameplay | `godot/game/*.gd`, `godot/game/tide_gate.tscn`, `godot/project.godot` main scene | M | G10,G11 | playable: walk, surfaces, UI, gate unlock, cross, gulls, zones, HUD; `--autowalk` completes |
| G13 stress | `godot/driver/`, `tests/godot/run.sh`, `tests/godot/check_engine.py` | M | G10 | cases below emit engine.json, asserter green |
| G14 captures+docs | `godot/driver/capture.gd`, `docs/godot.md` | S | G12,G13 | 4+ PNGs, docs with commands/limits |

Waves: **0** lead stubs+checks → **A** G1,G4,G6,G11 (then G2,G3,G5 when G1 lands) → **B** G7,G8,G9 → **C** G10 → **D** G12,G13 → **E** G14, swap fixture for real bank, final run.

Stress cases (G13): `sched_quantize`, `sched_supersede_retreat`, `sched_late_request`, `sched_section_wrap`, `sel_parity_replay`, `voices_polyphony_steal`, `voices_global_overflow`, `scene_replay_live` (20 s real-time vs offline decisions), `rapid_unlock_spam`, `rapid_surface_toggle`, `quick_retreat`, `pause_resume`, `zone_reversal`, `sustain_interrupt`, `moving_emitter`, `seek_skip_restore`.
Gate rules: asserter checks no orphan loops, voices ≤ cap, no avoidable immediate repeats, `measured` transitions sampled from the engine clock (equality allowed), engine label Dummy, summary fields per ARC-009. `godot/driver/capture.gd` is G14 only.
