# Authoring and building (Core)

Edit text documents, validate, build a bank, listen, pin what you like. Everything below runs on CPU with no GPU,
worker or game open. Operation names/flags are in `docs/operations.md`; this page covers the documents and Core behavior.

## Project layout

```text
palette.json   mix.json   scores/<id>.json   cues/<id>.json   events/<id>.json   scenes/<id>.json
sources/<sha256>.wav + .json     native masters (immutable)
.tide/cache/                      disposable render cache (safe to delete)
.tide/pins/<name>/                approved snapshots (never in the cache)
```

IDs equal file names. The schema is `tide/schemas/authoring.v1.schema.json`; every error carries
`<file>#<json pointer>`, the problem and a hint.

## From brief to bank

1. `validate` (whole project, or `--target cue:gate_chime`). A targeted build loads only the documents it needs, so
   an unrelated broken file does not block a cue build.
2. Edit the palette (mood, instruments, motifs, materials, spaces, references, things to avoid), then the cue layers
   (`osc`, `noise`, `source`), events (takes, parameters, voice limits), `mix.json` and a scene.
3. `build --target cue:gate_chime | event:footstep | score:causeway | scene:replay`. Output: `out/bank/bank.json`,
   `audio/<sha256>.wav` (48 kHz stereo PCM16), `traces/<scene>.json`, and `out/build.json` with cache hits/misses,
   dependency keys, affected events and pin references.
4. `audition` (Core `compare`): `out/review/{A.wav,B.wav,layers/…,review.json,comparison.json}` for the listening page.
5. `revision pin|diff|keep|restore` to approve, compare and selectively keep or discard changes.

## What is cached, and why a duck edit rebuilds nothing

Keys are per dependency (COR-006): a cue key hashes the cue document, the renderer revision and the records of the
native sources it reads; a stem key hashes only that stem's inputs, section bounds, loop flags and seed; the trace key
hashes the scene, selected events, cue asset ids, compiled score and only the mix's `max_voices` and bus
priority/parent. Ducks, bus gains and profiles are applied by the mixer from the saved trace, so a music-duck edit
produces zero cue/stem renders, an identical trace hash and identical asset hashes. `build.json.cache` reports counts.
Deleting `.tide/cache/` changes no bytes.

## Sound model

* Cue render is deterministic: noise seeds derive from `cue.seed|cue_id|layer|index` (COR-003); adding a layer or a cue
  does not change another's samples. Source layers crop native frames first, then pitch and resample once.
* Event selection is the stable-hash rule of `trace.v1`; wildlife added to a scene never advances the footstep
  sequence because every (event, emitter) has its own counter.
* Spatial law (COR-007): unity within `reference_m`, then `reference/min(d, max_m)`; pan = dx/d, constant power.
* Ducks (COR-008): dB-linear attack, hold, release on the target bus subtree; overlapping ducks use the deepest.
* Profiles: A has no duck, B ducks. Both are rendered from one saved trace with identical dry layers.

## Rights

An input-free synthesized cue or stem is an evidenced original (COR-002): Contribution kind `synthesis`, holder
"Tide Gate project authors", license "Original work, no third-party audio input", evidence citing the document hash and
this section; game and pack `allow`. Anything that reads a native source inherits the per-use minimum of its inputs'
rights; Core grants nothing new. The release package decides exports.

## Revisions

`pin` snapshots documents, rendered cue/stem bytes and the resolved trace by category: `source`, `composition`,
`performance`, `mix`; items are `<category>:<id>`. `diff` lists added/changed/removed/pinned ids and affected events.
`keep` writes a new `<name>-2` revision of the chosen current edits and leaves the prior pin byte-identical. `restore`
puts back only the named snapshot entries and refuses (`PIN_CONFLICT`, with a remedy) when a performance would be
restored over a changed composition that is not restored too. A mix edit can always be made while composition,
performance and sources stay pinned. `build --pin <name>` rebuilds from the pinned inputs; unknown or conflicting pins
fail loudly.

## Example sound design notes

### Design judgments

Try `moment_glass` and `moment_bronze` from the same playhead. At one second the
bolt clears. Glass pairs 784 and 789 Hz for a five-beat-per-second shimmer.
Its inharmonic upper modes die away first. I chose glass for the crossing to
leave space below for the pulse. Bronze moves the beating pair to 294 and
297 Hz and softens the clapper. Choose it when the weight of the gate matters
more than the instant it opens.

On granite a low heel thump drives a brief spray of grit. A second scrape
marks the roll onto the toe. Wet timber damps the spray and flexes lower.
A delayed falling creak suggests a fastener shifting as the board bends.
The surf spreads across the parapet in overlapping swells. Inside the gate
the wind narrows to two resonances at 73 and 151 Hz.

These are design intentions. Listening in the scored scene remains open.

### Measurements

Core `render_cue` at 48 kHz, before routing, with no native sources.
Peak and RMS use both channels over the whole cue. Centroid weights the
frequency bins by the channel mean of absolute NumPy real FFT magnitudes,
without a window. Onset is the first zero-based frame where either channel
exceeds 0.01 in absolute amplitude.

| Cue | Peak | RMS | Centroid (Hz) | Onset (frames) |
| --- | ---: | ---: | ---: | ---: |
| arrival_hit | 0.3542 | 0.0519 | 1203 | 197 |
| coast_bed | 0.2440 | 0.0480 | 3068 | 257 |
| footstep_stone_a | 0.3290 | 0.0537 | 4133 | 2 |
| footstep_stone_b | 0.3970 | 0.0462 | 3614 | 3 |
| footstep_stone_c | 0.4874 | 0.0516 | 4647 | 3 |
| footstep_wood_a | 0.3290 | 0.0508 | 1008 | 14 |
| footstep_wood_b | 0.3254 | 0.0488 | 910 | 24 |
| footstep_wood_c | 0.3079 | 0.0482 | 1123 | 15 |
| gate_chime | 0.5304 | 0.0584 | 2552 | 6 |
| gate_chime_bronze | 0.4828 | 0.0593 | 822 | 3 |
| gate_motion_loop | 0.2186 | 0.0743 | 1419 | 107 |
| gate_motion_release | 0.3035 | 0.0489 | 1557 | 4 |
| gate_motion_start | 0.3455 | 0.0495 | 3652 | 5 |
| gull_a | 0.2367 | 0.0827 | 2305 | 118 |
| gull_b | 0.2398 | 0.0833 | 2122 | 134 |
| inside_bed | 0.2057 | 0.0577 | 1136 | 292 |
| ui_accept | 0.2185 | 0.0493 | 1019 | 5 |
| ui_denied | 0.2362 | 0.0404 | 1285 | 10 |

After PCM16 encoding and decoding, the larger channel seam step relative to
its median absolute step was 0.029 for coast, 1.867 inside and 0.059 for the
winch. Profile A with decoded assets and music omitted peaked at 0.3472 in
replay (33 steps) and 0.4442 in stress (14 dropped retries).

### Headroom (measured on the integrated example)

`scene:replay` with the real `causeway` score: full dry mix peak A -8.83 dBFS, B -9.11 dBFS (no overload samples);
RMS A -32.08 dBFS, B -32.17 dBFS (plain RMS over 20 s, not a loudness standard). Crest stem is inaudible through the
replay and is reported as a silent layer. Listening judgments of the scored scene remain open.
