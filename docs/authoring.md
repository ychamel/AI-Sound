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
