# Contract excerpt every R brief relies on (verbatim quotes; sources: shared/design/interfaces/{rights,bank,python}.v1.md)

## Release decision (rights.v1.md)
"For each intended use independently require explicit `allow`, nonempty holder, license and evidence for every asset contribution and all transitive native inputs. Explicit deny, missing or unknown rights, missing evidence, unverified model terms or unresolved lineage exclude the dependent material. Never infer pack rights from game permission. Reject dangling source parents or cycles with paths. An original work can grant both permissions, subject to its actual inputs. Distinguish model access, weight license and output redistribution."

"Project an allowed bank anew for each use. Drop whole cues, events with any missing take or start/release cue, scores with any missing stem or stinger and scenes with any unavailable trace reference. Preserve unrelated roots. If a live-only dependency of the game is removed, identify the incomplete scene in the report and fail a complete-game verification. Remove dangling duck rules, orphan assets, unavailable traces and unused source records. Never ship a cached previous export's excluded files. Keep a review bank intact. Verify the actual exported files, content hashes, sample/loop bounds, all references, lineage and the exact allowed audio file set after decoding."

"R writes `rights.json` beside bank.json containing `{version:1,use,bank_sha256,included:[asset_id],excluded:[{asset_id,reason,source_ids,event_ids,score_ids,scene_ids}],affected_events:[id],attributions:[string]}`. A rejected asset must be reported even when no bank survives." (R adds, additively: `source_bank_sha256`, `incomplete_scenes` — REL-002.)

Records: `Rights {holder, license, evidence:[string], game|pack: "allow"|"deny"|"unknown", attribution}`; `Contribution {kind: synthesis|score|recording|model, origin, input_hashes:[hash], settings, tools, rights, prompt?, seed?, model?, revision?}`; `SourceRecord {version, source_id, sample_rate, channels, frames, duration_s, tags, pitch_hz, provenance: Contribution, parents:[source_id]}`. "A model contribution requires the exact prompt, seed, input hashes including conditioning, concrete model revision, inference and processing settings and tool versions."

## Bank (bank.v1.md)
`Bank {version:1, project_id, target, use: review|game|pack, sample_rate:48000, channels:2, codec:"pcm_s16le", assets:{hash:Asset}, sources:{source_id:SourceRecord}, cues:{id:Cue}, events:{id:authored Event}, scores:{id:Music}, mix:authored Mix, scenes:{id:{id,frames,seed,listener,emitters,music?,markers,trace:relpath,trace_sha256}}}`
`Asset {path:"audio/<hash>.wav", sha256, frames, sample_rate, channels, codec, source_ids:[hash], lineage:[Contribution]}`; `Cue {id, asset_id, loop?:[start,end], intent}`; `Music {..., stems:{stem_id:{asset_id,bus,gain_db,min_level}}, transitions:[{from,to,quantize,fade_frames,stinger_event_id?}]}`.
Events: `takes[].cue_id`, optional `start_cue_id`, `release_cue_id`, `bus`. Mix: `buses`, `profiles:{A:[duck],B:[duck]}`, duck `{trigger: <event id>, bus, depth_db, attack_frames, hold_frames, release_frames}`. Layout: `bank.json`, `audio/<asset_id>.wav`, `traces/<scene_id>.json`. Loops: `0 <= start < end <= frames`. WAV: 48 kHz stereo PCM16, file SHA includes header. Trace (trace.v1.md): `{version, scene_id, sample_rate, frames, seed, listener, emitters, music?, actions:[...], decisions:[{kind,...,stinger_event_id?}], plays:[{frame,event_id,emitter,layer,params,status,take_id?,cue_id?,asset_id?...}], markers, expected}`; actions with `op: play|stop|update` carry `event_id`.

## Public seam (python.v1.md)
```python
# tide.release  (R)
export_bank(bank: Path, out: Path, use: str) -> Doc   # use game|pack; writes out/exports/<use>/; returns {bank,report,included,excluded,affected_events}
verify_export(bank: Path, use: str) -> Doc            # returns {valid:true,assets:<count>,use}
```
"If all assets fail write the report then raise `RIGHTS_BLOCKED`. Do not import T or C orchestration." Library depends on `tide.common` only: `TideError(code,path,message,hint)`, `read_wav(path)->(rate, float32 frames x ch)`, `write_wav`, `sha256_file`, `digest`, `canonical_json`, constants.
Error codes used: INVALID_INPUT, INVALID_DOCUMENT, BAD_REFERENCE, RIGHTS_BLOCKED, CHECK_FAILED, IO_ERROR, UNSUPPORTED_VERSION. Errors carry file + JSON pointer path, observed failure, practical hint.

## Conventions (CONVENTIONS.md)
Typed public functions, small modules named for responsibility, file docstring stating purpose, no import-time side effects, no wildcard imports, no duplicated constants (use tide.common.constants). Tests use isolated tmp dirs, never edit canonical examples, never weaken a test to pass. Run narrow checks first; long suites via `flock -w 1800 "$MH_PROJECT_LOCK" <cmd>`. No restarts, drivers, publishing.
