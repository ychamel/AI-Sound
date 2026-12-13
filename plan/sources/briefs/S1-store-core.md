# S1: store core

Read: `briefs/COMMON.md`, `design/WORKER-RULES.md`, then the stubs in `tide/store/` (`layout.py, native_wav.py, record.py, ingest.py, read.py, lineage.py`, `__init__.py`) and `tests/sources/test_store_acceptance.py`, `conftest.py`, `wavs.py`.

## Do
Replace `NotImplementedError` in the six modules; keep signatures and docstrings accurate. Files exclusive to you: those six plus `tests/sources/test_store_unit.py` (your own focused tests). Do NOT touch `index.py`, `descriptors.py`, `search.py` (task S2; `__init__` imports `search`, leave it).

- `layout`: `check_source_id` accepts lowercase 64-hex only (`INVALID_INPUT`, path `source_id`). Paths as in docstrings.
- `native_wav.wav_format`: parse RIFF `fmt `/`data` yourself (also WAVE_FORMAT_EXTENSIBLE) returning rate, channels, bit_depth, format and frames; `write_native` writes 24-bit PCM, little endian, round half to even, input in [-1,1] else `INVALID_INPUT`; also reject NaN/inf and bad shapes.
- `record.validate_metadata`: normalise and strictly validate `{tags, pitch_hz, provenance, parents}` per COMMON (tags are unique sorted lowercase-trimmed strings; `pitch_hz` positive finite or null; parents lowercase hashes; provenance kind in the four kinds, rights enums, `allow` needs nonempty holder, license and evidence; `model` kind requires prompt, seed (int), model, revision (non-empty string)). Errors carry JSON pointers like `metadata/provenance/rights/evidence`. `build_record` builds the version 1 record (include `bit_depth`). `validate_record` checks version (`UNSUPPORTED_VERSION` naming supported 1), required fields, id pattern. `rights_conflict` compares game, pack, holder, license.
- `ingest`: validate metadata, read facts, hash with `sha256_file`, resolve every parent (`MISSING_SOURCE`), copy bytes unchanged to `sources/<id>.wav` via temp file and atomic rename (never an in-place overwrite), write the sidecar LAST (canonical, sorted keys, UTF-8, trailing newline). Duplicate bytes: if a sidecar exists return it unchanged unless `rights_conflict` (then `INVALID_INPUT`, path `…/provenance/rights/<field>`); if only the wav exists (interrupted run) write the sidecar. `ingest_audio` writes the native file to a temp file inside `<project>/.tide/tmp/` via `write_native`, ingests, removes the temp file. Ingesting must not create the index.
- `read.record`: check id, files exist (`MISSING_SOURCE` naming the file), sidecar id equals argument, `sha256_file(wav) == source_id` else `CHECK_FAILED`; `read_native` uses `tide.common.read_wav`. Neither creates `.tide/`.
- `lineage`: breadth-first closure over `parents` using `record`; sorted dict; cycle `INVALID_DOCUMENT`; missing ancestor `MISSING_SOURCE` with the child's sidecar path.

## Done when
`pytest tests/sources/test_store_acceptance.py -q -k "not search and not index and not similarity"` passes (search tests wait for S2) and your unit tests cover: extensible WAV header, 8-bit/32-bit int input, interrupted-ingest recovery, bad metadata pointers, idempotence. No file in `sources/` is ever modified after creation.
