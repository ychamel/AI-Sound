# NOTES (G · lead-godot)

State: PLAN written; awaiting APPROVED. Merged COR skeleton 2c88107.
Findings: Godot 4.7.1 headless Dummy audio driver advances playback in real time (spike); must set `audio/driver/mix_rate=48000`. `-s` scripts outside the project cannot see `class_name` → checks live in `godot/checks`. Playback needs the node in-tree (use call_deferred). SceneTree `_process` must return bool. No DISPLAY; xvfb-run and Xvfb exist (captures via software GL).
Next: on APPROVED → wave 0 (stubs + failing checks for G2–G5, G6 check by worker), then dispatch wave A.
Dispatch log: (none)
