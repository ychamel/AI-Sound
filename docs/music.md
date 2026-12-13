# Authoring and rendering music

`examples/tide_gate/scores/causeway.json` is a complete version 1 score. It is 12
bars long in 4/4 at 96 BPM, with two looping sections: `shore` and `beyond`.

## Score anatomy

The score's top-level fields describe its clock (`ppq`, `meter`, `tempo`, and
`length_ticks`), a `harmony` timeline, named `instruments` and `motifs`, and the
`stems` that place them. `sections` divide the score into contiguous regions;
`transitions` describe movement between those regions.

In `causeway`, each harmony entry gives a `tick`, a MIDI `root_midi`, and chord
`intervals` in semitones. Each entry stays active until the next one. A motif
has a length in `ticks` and notes with an onset `tick`, `duration_ticks`, chord
`degree`, `velocity`, and `articulation`. A stem part places a motif and
instrument at an absolute tick, with optional semitone transposition and gain.
Each stem also names a bus and a `min_level`. A stem may include native audio
`performances` as well as notes.

## Editing the score

To change a phrase, edit entries in `motifs.theme.notes`. A note's `degree`
selects an interval in the harmony active at its onset; higher degrees continue
through chord tones in octaves. Change `tick` or `duration_ticks` for its
placement or length, `velocity` for its strength, and `articulation` for its
shape.

To change the harmony, add or edit a `harmony` entry. `root_midi` is a MIDI note
number and each integer in `intervals` is a semitone offset from that root. To
change a timbre, edit an instrument referenced by a stem part. The example uses
`pluck`, `bronze`, `pad`, `sub`, and `sampler` patches; settings belong to the
chosen patch. A sampler also names a `source_id` and `root_midi`.

The `score`, `pulse`, and `crest` stems have `min_level` values 0, 1, and 2.
Level 0 plays the score stem; level 1 adds pulse; level 2 adds crest. Set
`level_quantize` to `bar`, `beat`, or `now` to choose when a requested level
change takes effect. A section transition has its own `quantize` and
`fade_frames`; these control the transition boundary and its fade. The score's
`fade_frames` is the default fade for level changes.

## Clock and quantization at 96 BPM

The score uses 960 ticks per quarter-note beat. At 48 kHz, one beat is 30,000
frames (0.625 seconds), and a 4/4 bar is 3,840 ticks or 120,000 frames (2.5
seconds). The 12-bar score is 46,080 ticks, 1,440,000 frames, or 30 seconds.
`shore` is 8 bars (960,000 frames); `beyond` is 4 bars (480,000 frames).

`bar` and `beat` quantization apply a request at the next eligible boundary in
the active section. `now` applies it at the request frame. For example, a level
1 request at frame 330,240 is 90,240 frames after the bar at 240,000; its next
bar is frame 360,000, so it remains pending for 29,760 frames. In `causeway`, a
section transition fades for 24,000 frames (0.5 seconds), while the default
level-change fade is 2,400 frames (0.05 seconds).

## Validate, compile, and render

`validate_score` checks the score against the available source records, buses,
and event IDs. `compile_score` builds frame-based timing and transport data.
`render_stem` renders one named stem as aligned stereo float32 audio. This
example loads the score's two referenced source records and renders `crest`:

```python
import json
from pathlib import Path

from tide.common import read_wav
from tide.music import compile_score, render_stem, validate_score

score_path = Path("examples/tide_gate/scores/causeway.json")
score = json.loads(score_path.read_text(encoding="utf-8"))
source_dir = score_path.parent.parent / "sources"
source_ids = {
    score["instruments"]["bell"]["source_id"],
    *(take["source_id"] for take in score["stems"]["crest"]["performances"]),
}
records = {
    source_id: json.loads(
        (source_dir / f"{source_id}.json").read_text(encoding="utf-8")
    )
    for source_id in source_ids
}
validate_score(score, records=records, buses=["music"], events=["arrival"])
music = compile_score(score)

def read_source(source_id):
    return read_wav(source_dir / f"{source_id}.wav")

crest = render_stem(score, "crest", read_source)
```

Use `MusicTransport` to request quantized level or section changes and inspect
its state and decisions. `schedule` computes decisions for a list of offline
actions; `state_at` reads the transport state at a frame; `music_layers` combines
rendered stems according to the initial state and those decisions.

## Native sources and bake

Native source IDs refer to content-addressed pairs in the project's `sources/`
directory: `<source_id>.json` is the source record and `<source_id>.wav` is the
audio. `read_wav` returns the source sample rate and a float32 frames-by-channels
array. A sampler instrument refers to a source ID; a stem performance selects
a range of native frames and places it at a score tick.

The committed example uses a sampled bell and a native performance. To bake the
project's original source masters and their records into another project, run
from the repository root:

```sh
PYTHONPATH=. python -m tide.music.bake <project-dir>
```

The command writes its WAV and JSON pairs under `<project-dir>/sources/` and
prints the generated source IDs. The current bake set contains `tide_bell` and
`shore_answer`; both are mono at 96 kHz.

## Tests

Run the music suite from the repository root with the shared test environment:

```sh
PYTHONPATH=tests/music:. "$MH_TOOL_DATA/tide-venv-root/venv/bin/python" \
  -m pytest tests/music -q
```
