# Godot workstream architecture (G · GOD-)

Owned paths: `godot/`, `tests/godot/`, `docs/godot.md`, `plan/godot/`. Contracts: shared `design/interfaces/{bank,trace,authoring}.v1.md` (read the sections each brief quotes).

## Layers

```
godot/audio/   reusable runtime, class_name Tide*, zero game knowledge, no cue names/hashes/timing constants
  pure logic (RefCounted, frames in/out, no Node, no AudioServer) ── unit-checkable headless, parity-checked vs trace
    TideBank          load/validate bank.json, decode WAV, cue streams (loop on per-cue duplicate)
    TideSelection     stable take selection + cooldown (trace.v1 "Stable selection")
    TideVoices        per-event/global budget, steal/reject decisions, take advance only on accept
    TideMusicSchedule quantize, pending level/section, supersede/cancel, loop wrap, pause, seek
    TideSpatial       metres → gain_db + pan (reference/max from mix.spatial)
    TideDuck          duck envelope math (attack/hold/release frames → dB) for one trigger
  engine bindings (Node/AudioServer)
    TideClock         transport frame from a silent looping transport stream (AudioServer time), pause
    TideMix           AudioServer buses from manifest, duck application from profile A/B
    TideEventPlayer   one_shot / bed / sustain voices, pooled AudioStreamPlayer, stolen/leak accounting
    TideMusicPlayer   AudioStreamSynchronized stems on decks, crossfade, stinger, drift sampling
    TideObserver      engine.json writer (trace.v1 "Engine observations")
    TideEngine        Node facade composing all; the only API the game uses
godot/game/    The Tide Gate scene + gameplay (surface→footstep(surface=…) etc. live here)
godot/driver/  headless stress driver (cases → engine.json), autopilot, capture
godot/checks/  headless check scripts (-s) for pure logic, exit code 0/1
tests/godot/   fixture bank generator (stdlib Python), run.sh, engine.json asserter
```

## TideEngine API (frozen for game + driver)

```gdscript
class_name TideEngine extends Node
signal level_applied(level:int, frame:int)  signal section_applied(section:String, frame:int)
signal voice_event(info:Dictionary)         # played|dropped|stolen|ended
func open(bank_path:String, profile:="B", observer:TideObserver=null) -> Error   # error text in last_error
func start() -> void                         # starts transport (+ music if bank has music)
func play(event_id:String, emitter:String, params:Dictionary={}, position:=Vector3.ZERO, layer:="") -> Dictionary  # Play row (trace.v1)
func update(event_id:String, emitter:String, params:Dictionary) -> void
func stop(event_id:String, emitter:String) -> void
func move_emitter(emitter:String, position:Vector3) -> void
func set_listener(position:Vector3, yaw:float) -> void
func request_level(level:int) -> Dictionary  # Decision row
func request_section(section:String) -> Dictionary
func set_paused(p:bool) -> void
func frame() -> int                          # transport frame (sampled engine time)
func stats() -> Dictionary                   # active voices, stems, cap, drops, steals
func seek(frame:int) -> void                 # deterministic music/pending-state rebuild at transport frame
func begin_sequence() -> void                # snapshot level/section/ducks/beds
func skip_sequence() -> void                 # cancel pending scripted work + sustains, restore snapshot
func close() -> void
```
Emitter positions are metres, Y up; frames are int (cast after JSON parse).

## Decisions (GOD-)
See DECISIONS-GOD.md. Key ones: GOD-001 pure-logic/binding split; GOD-002 transport = silent looping stream; GOD-003 spatial = per-voice gain+pan computed by TideSpatial (no engine attenuation); GOD-004 checks live in `godot/checks`, runner/asserters in `tests/godot`; GOD-005 captures via Xvfb software GL, engine timing via Dummy driver and labelled so.
