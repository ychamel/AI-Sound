---
name: tide-review
description: Audition aligned Tide Gate variants and record timestamped listening notes.
---

# Tide review

Run `audition` on a built bank, then serve the returned review path. Add
`--other` to pair compatible reviews; confirm sample rate, frame count and
layer keys match. Use A/B to compare, seek to the same frame, loop a passage,
and mute or solo a focused layer. See [review controls, reports and thresholds](../../docs/review.md).

Press Space to play/pause, A or B to switch, Left/Right to seek 100 ms (Shift
for one second), L to loop, M/S to mute/solo the focused layer, and N to add a
note at the playhead. Use the waveform or slider to seek precisely.

Write timestamped listening notes with the profile and optional layer. Keep
listener observations distinct from measured defects. A model critique must be
labelled as critique and identify its author; it is not a measurement. Read
`check/report.json` for numeric issues and `diagnostics.json` for waveform,
spectrogram and stereo phase evidence.

For `scene:replay`, check 48 kHz and 960,000 frames. Confirm the pulse starts
at frame 360,000 and releases at 720,000. B’s −5 dB ramp reaches its low point
1,680 frames after the chime at frame 480,000, holds until 500,640, and returns
by 534,720. Measure the `score` and `pulse` layers; never infer a 5 dB change
from the full mix. Steps, gate and ambience stay identical between A and B.

If `check` returns `CHECK_FAILED`, open the report path in `error.path` and fix
the measured issue. Keep engine evidence marked `OPEN` when it was not supplied.
