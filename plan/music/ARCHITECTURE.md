# Music architecture

```text
score.json (text) ──validate.py──► errors with score:<id>#pointer
      │ compile.py ─► bank Music doc (frames, beats, bars, sections, transitions, stems routing)
      │ notes.py ◄─ clock.py (tick→frame, grids), harmony.py (degree→MIDI)
      └ render.py ─► stems (frames×2, aligned, pre-gain)  ◄─ instruments.py (patches, native-first sampler)
                                                          ◄─ read_source(source_id) from Core/Store
schedule.py ─► MusicTransport (transport.py) ─► Decision rows (trace)
playback.py: decisions + stems ─► per-stem layers on the scene timeline (level gate, crossfades)
bake.py: reproducible 96 kHz native sources + rights sidecars for examples/tide_gate/sources
```

* One clock: every frame number comes from `clock.tick_to_frame` (compile) or from the transport's own frame counter (scheduling). No other module converts ticks.
* Pure functions on plain JSON documents and NumPy buffers; no I/O except `bake.py` (writes files) and the caller-supplied `read_source`.
* Boundary of ownership: Core mixes (static gain, buses, duck, stingers), Godot mirrors `transport.py` rules, Sources verifies sidecars.

## Brief index
`briefs/T1-clock.md` · `T2-instruments.md` · `T3-transport.md` · `T4-validate-compile.md` · `T5-render.md` · `T6-example.md` · `T7-docs.md` (see `TASKS.md` for scope, tests and dependencies; `spec/` holds the quoted rule sections; `build_briefs.sh` regenerates the briefs).
