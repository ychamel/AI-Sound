# NOTES (G · lead-godot)

State: APPROVED (with ARC-007/009 corrections applied). Wave 0 stubs+failing checks committed. Dispatching wave A.
Findings: Godot 4.7.1 headless Dummy audio driver advances playback in real time (spike); must set `audio/driver/mix_rate=48000`. `-s` scripts outside the project cannot see `class_name` → checks live in `godot/checks`. Playback needs the node in-tree (use call_deferred). SceneTree `_process` must return bool. No DISPLAY; xvfb-run and Xvfb exist (captures via software GL).
Next: on APPROVED → wave 0 (stubs + failing checks for G2–G5, G6 check by worker), then dispatch wave A.
Dispatch log: (none)
Dispatch log: wave A spawned g1-fixture, g4-voices, g6-math, g11-world (base ffc5daa). Next: when g1 lands → g2-bank, g3-selection, g5-schedule (M). Then wave B (G7,G8,G9).
g4 merged (fd51ad2, 18/18). XDG note added.
Merged: g4 voices, g5 schedule+stem gains, g6 math, g11 world (renders OK: build/godot/world/*.png), g1 fixture. Next: g2-bank, g3-selection (then wave B).
Merged g2 bank, g3 selection, g7 bindings; all 7 checks green. Spawning G8 events, G9 music. TODO G10: transport silent stream is 1 s loop (wraps tracked per process) → make 60 s.
