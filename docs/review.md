# Review and listening

Build a review with `audition`, then serve the returned `review` file. Serve one
review with:

```bash
python -m tide serve --review out/replay/review/review.json
```

To compare two directions or revisions, give the second review with
`--other`. The primary side uses profile A when present; the paired side uses
profile B when present. Without those profiles, each side uses its first
profile. Paired reviews must have the same sample rate, frame count and layer
keys.

The server accepts only loopback hosts (`127.0.0.1` or `::1`). Its default port
is `0` (choose an available port); the first stdout line is JSON with `url`,
`review`, and `other`. Use Ctrl+C to stop it.

## Page controls

- Press Play/Pause or Space. Click the A or B button to switch variants.
- Drag the waveform or move the frame slider to seek. Left/Right seeks 100 ms;
  hold Shift to seek one second.
- Set loop start/end at the playhead with In/Out, or use the marker-row In/Out
  buttons. L toggles looping. The loop uses the half-open frame range
  `[start,end)`.
- Focus a layer row, then use M to mute or S to solo it. The layer buttons are
  also available directly; the mix is used when no layer is isolated.
- Press N or Add marker to write a note at the current frame. Note rows can be
  jumped to, edited in place, selected together, reclassified, assigned a
  layer, or deleted.
- On a new review revision the page polls every two seconds and on tab focus.
  It reloads changed audio while retaining the playhead, variant, mute/solo
  choices and loop when the new frame range permits them.

The page aligns sources on one Web Audio clock. A/B, mute and solo are gain
changes; seeking restarts every source at the same frame. The page needs a
browser with Web Audio and an initial user gesture to resume its AudioContext.

## Listening notes and measurements

The persisted `notes.json` file sits beside `review.json`:

```json
{"version":1,"notes":[{"id":"<stable-id>","frame":48000,"profile":"A","layer":"gate","text":"The strike masks the release.","author":"listener","kind":"listener","audio_sha256":"<64-hex-digest>"}]}
```

`frame` is an integer frame at the review sample rate. `profile` is A or B;
`layer` is optional and names a layer. The server assigns a missing ID and audio
hash, validates note bounds and writes updates atomically with a revision check.
The `/api/notes` response adds a `revision` for concurrent edits. Listener
notes describe perception. A `critique` note must identify a non-listener
author; critique is optional, labelled as model critique, and is never counted
as a measured defect.

`audition` returns the path to `diagnostics.json`. It is written at
`<review-dir>/diagnostics/diagnostics.json`; its PNGs are served as
`/files/a/diagnostics/<name>`. The version 1 JSON has this shape:

```json
{
  "version": 1,
  "review": "../review.json",
  "target": "scene:replay",
  "entries": {
    "A.mix": {
      "file": "A.wav",
      "sha256": "<64-hex-digest>",
      "frames": 960000,
      "sample_rate": 48000,
      "waveform": {"columns": [[-0.2, 0.3]], "image": "A_mix_waveform.png"},
      "spectrogram": {
        "n_fft": 2048, "hop": 1024, "window": "hann", "freq_bins": 256,
        "db_range": [-100, 0], "centroid_hz": 950, "dominant_hz": 440,
        "rolloff_95_hz": 7200, "image": "A_mix_spectrogram.png"
      },
      "phase": {
        "window_frames": 4800, "correlation": [0.94], "mid_side_db": -9.2,
        "balance_db": 0.1, "image": "A_mix_phase.png"
      },
      "units": {
        "waveform": "full_scale_amplitude_fraction", "spectrogram": "dBFS",
        "frequency": "Hz", "correlation": "dimensionless",
        "mid_side": "dB", "balance": "dB"
      }
    }
  },
  "summary": {"file_count": 1, "profile_count": 2}
}
```

The real file has one entry per profile mix and layer, with waveform extrema,
spectrogram summary, phase correlation and PNG references. `check/report.json`
is the measured report; the page’s Measured section shows comparison metrics.
Neither file turns a listening opinion into a defect.

## Check limits and failure examples

Measurements use decoded PCM16 data. RMS is labelled RMS and measured over
merged 400 ms passages whose RMS exceeds −60 dBFS. Integrated loudness is
labelled ITU-R BS.1770-4 LUFS; it uses K-weighting, 400 ms blocks, 75% overlap,
a −70 LUFS absolute gate and a −10 LU relative gate. True peak is not claimed.

| Check | Limit | Example that fails |
| --- | --- | --- |
| Sample peak | Warn above −1.0 dBFS; fail at or above −0.1 dBFS | A decoded peak of −0.05 dBFS fails; −0.5 dBFS warns. |
| Clipping | Fail on two or more consecutive full-scale PCM16 samples in one channel | `[32767, 32767]` in adjacent frames. |
| DC offset (OPS-018) | At or below `0.002` FS is clear; above `0.002` through `0.02` FS emits `DC_OFFSET_WARNING`; above `0.02` FS fails as `DC_OFFSET` | `0.01` FS warns; `0.025` FS fails. |
| Loop seam | Seam step must be at most 6× the 99th-percentile absolute sample delta within ±2048 frames | A click with seam step 7× the local percentile fails. |
| Layer sum | Decoded mix may differ from the clipped layer sum by at most 3 LSB | A 10-LSB maximum difference fails. |
| Expected onset | First crossing must be within ±48 frames (1 ms at 48 kHz) | An onset 49 frames from its expected frame fails. |
| File alignment | PCM16 stereo at 48 kHz and the declared frame count | A layer with one extra frame or 44.1 kHz fails. |

Each report issue carries a file, frame range, value, threshold, unit and
message. Headroom warnings are separated from failures. Engine evidence can
remain `OPEN` in the report; it is not proof that an engine check passed.

## Fixed replay proof

For `scene:replay`, check the saved review and decoded audio against these
fields:

- 48,000 Hz, 960,000 frames, and a gate-unlock marker at frame 480,000.
- The pulse enters at 360,000 and releases at 720,000.
- Check the decoded pulse after the mixer's static gains are applied, alongside
  its saved trace timing; a low first sample is not evidence that the pulse is
  missing.
- B applies the 5 dB duck to the `score` and `pulse` music layers only. Starting
  at frame 480,000, the dB-linear ramp reaches −5 dB after 1,680 frames, holds
  through frame 500,640, and returns to 0 dB by frame 534,720.
- Decoded PCM must differ inside `[480000,534720)` and match outside it.
  `steps`, `gate`, and `ambience` stay identical between A and B.

The checker recomputes the envelope from the fixed proof parameters and
cross-checks comparison metadata. Do not infer a 5 dB dip from the full mix;
the chime can mask or change the full-mix level. Report wet tails separately.

## Troubleshooting

- If the page reports that it cannot load a review route, confirm the review
  JSON and referenced WAVs exist and use relative paths inside the review.
- If pairing fails, use reviews with matching sample rates, frame counts, and
  layer keys. Pairing rejects mismatches before serving.
- If `AudioContext` is suspended, click Play or the page once to resume it.
- If notes conflict, reload the current notes and retry; the server uses an
  optimistic revision check and returns the current rows on conflict.
