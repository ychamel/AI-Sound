# The Tide Gate in Godot

Walk from the shore through a tidal gate. Listen for the change from stone to wet wood,
the music building near the gate and the chime as the gate opens. The HUD shows the
applied intensity, surface, gate state, active voices and transport frame.

## Play

Run these commands from the repository root with Godot 4.7.1 on your path. Keep
the exported game bank together with its audio and trace files. The game reads
the export directly and needs no Python runtime.

```sh
export XDG_CACHE_HOME="$PWD/build/xdg/c" XDG_CONFIG_HOME="$PWD/build/xdg/f"
export XDG_DATA_HOME="$PWD/build/xdg/d" XDG_STATE_HOME="$PWD/build/xdg/s"
godot --headless --path godot --import
bank="$PWD/build/exports/game/bank.json"
```

If the game export is unavailable, use this small test bank for the commands below.
Its sounds are fixtures for checking behavior.

```sh
python3 tests/godot/fixture/make_bank.py --out build/godot_fixture
bank="$PWD/build/godot_fixture/bank/bank.json"
```

Launch in a desktop session with audio enabled.

```sh
godot --path godot res://game/tide_gate.tscn -- --bank "$bank" --profile B
```

Game options follow the standalone `--`. The default mix profile is B. Use
`--profile A` to compare mixes. Without `--bank`, the game first looks for
`bank/bank.json` beside the executable, then `build/exports/game/bank.json`
in the repository. If loading fails, check the reported path and restore the
complete export.

| Control | Action |
| --- | --- |
| WASD or arrows, mouse | Move and look around |
| Shift while moving | Walk at half speed |
| Hold F within reach | Raise the gate. Release early to interrupt it and try again |
| Space while lifting | Skip the opening sequence and unlock the gate |
| 1, 2, 3 | Request intensity 0, 1 or 2 at the next eligible music boundary |
| G | Call the nearest gull |
| Esc | Pause or resume |
| Q while paused | Quit and finish writing the log if enabled |

## Replay and capture

Autowalk uses the same movement, gate and audio code as manual play. It approaches,
backs away, returns, interrupts the first lift, then opens the gate and crosses.
Run it without a window or audible output to collect a live engine log.

```sh
godot --headless --path godot --audio-driver Dummy res://game/tide_gate.tscn -- \
    --bank "$bank" --autowalk --engine-log build/godot/engine.json
```

For screenshots on Linux, install Xvfb, xauth and a software OpenGL driver.
The script imports the project and runs a 1280×720 window under Xvfb with Dummy audio.

```sh
tests/godot/capture.sh "$bank"
```

Look in `build/godot/captures/` for the same run's `engine.json` and four HUD views.

| File | Moment |
| --- | --- |
| `shore.png` | First view from the shore |
| `approach.png` | Intensity 1 requested. The HUD may still show 0 until the request applies |
| `unlock.png` | Gate raised and unlock chime triggered |
| `inside.png` | Player inside and the score has switched to `beyond` |

With `--headless`, adding `--capture-dir` only logs milestones. PNG capture needs
a rendered viewport.

## Run the checks

```sh
GODOT=godot tests/godot/run.sh
```

The runner builds a fixture with Python 3, imports the project, runs the individual
checks and exercises all stress cases. It validates `build/godot_stress/engine.json`
and keeps per-check logs alongside it. To stress the exported game bank, set
`BANK="$bank"` and `OUT=build/godot_game_stress` on the same command line.

For a quick check after import, run the math assertions or isolate the live
pause and resume case. Keep single-case logs separate from the full run.

```sh
godot --headless --path godot -s res://checks/check_math.gd
godot --headless --audio-driver Dummy --path godot -s res://driver/stress_driver.gd -- \
    --bank "$bank" --out build/godot_pause --case pause_resume
```

## Use TideEngine from another scene

Add a `TideEngine` node to the scene tree before opening the bank. Check the
returned error before starting playback. Keep the node in the tree through
shutdown so the mixer can retire playback references for up to two mix intervals.

```gdscript
var engine := TideEngine.new()

func _ready() -> void:
    add_child(engine)
    var path := TideEngine.bank_path_from_args(OS.get_cmdline_user_args())
    if engine.open(path, "B") != OK:
        push_error(engine.last_error)
        get_tree().quit(1)
        return
    engine.start()
    engine.play("coast", "zone")

func finish() -> void:
    await engine.close()
    get_tree().quit()
```

| API | Use |
| --- | --- |
| `open(path, profile, observer)`, `start()` | Load the bank and start transport and default music. Optionally pass a `TideObserver.new({})` and call its `write(path)` after shutdown |
| `play(event_id, emitter, params, position, layer)` | Start a voice and inspect the returned play row for status, take and drop reason. Only the first two arguments are required |
| `update(event_id, emitter, params)`, `stop(event_id, emitter)` | Change a sounding event or trigger its release using the same emitter ID |
| `set_listener(position, yaw)`, `move_emitter(emitter, position)` | Update spatial audio in metres, Y up, yaw in radians with zero facing −Z |
| `request_level(level)`, `request_section(section)` | Request a quantized change. Listen for `level_applied` and `section_applied` to update the HUD when it takes effect |
| `frame()`, `stats()`, `voice_event` | Read transport time, inspect voice and music state, or subscribe to voice changes |
| `seek(frame)` | Move transport and rebuild music state from request history |
| `begin_sequence()`, `skip_sequence()` | Snapshot beds, ducking and music, then cancel scripted work and restore the snapshot on skip |
| `set_paused(true)`, `set_paused(false)` | Freeze or resume transport, music and gameplay voices |

UI voices can play through pause. Cooldowns use the frozen transport clock, so
waiting in the pause menu cannot clear a UI event's cooldown.

## Read the timing evidence

The log identifies the Godot version, audio driver and bank SHA-256. At 48 kHz,
`TideClock` tracks a silent looping WAV, counts wraps and adds the time since the
last audio mix. The game samples this clock on process updates. Dummy audio uses
a 4096-frame mix buffer here (about 85.3 ms). Check `clock.audio_buffer_frames`
for the interval reported on your run.

For a measured transition, `due_frame` is the scheduled boundary and
`observed_frame` is sampled when the engine applies it. The signed
`error_frames = observed_frame - due_frame` can be zero. The observer counts a
miss when the absolute error exceeds `clock.tolerance_frames`, the sum of one
audio buffer and `clock.process_interval_frames`. The game uses the longest
observed process interval, so a slow render can widen the tolerance. The stress
driver uses the median live interval and reports the maximum separately in
`clock.max_process_interval_frames`. Compare both intervals alongside the miss count.

The summary reports absolute timing errors, peak voices, drops and steals.
Rows marked `vector: true` test scheduler decisions and are excluded from those
metrics. Drift rows compare the observed score position with the predicted
position, accounting for loops. Dummy runs measure engine scheduling only.
They cannot establish physical output latency or how the mix sounds.

## File map

| Path | Responsibility |
| --- | --- |
| `godot/project.godot` | Main scene and 48 kHz audio configuration |
| `godot/game/` | Scene lifecycle, player movement, autowalk, gulls, world and HUD |
| `godot/audio/` | Bank loading, selection, voices, music scheduling, mixer, clock, observer and engine facade |
| `godot/driver/` | Viewport captures and stress driver |
| `godot/checks/` | Individual GDScript checks |
| `tests/godot/` | Fixture generator, vectors, runners and engine log validation |
