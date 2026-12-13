# Common context for workstream S briefs

Project: Tide, local game-audio studio. Python package `tide` (3.11+ code, host runs 3.14.4). You work in your own git worktree on a branch; commit there and message the lead the commit hash. Edit only the files your brief names. Read `plan/sources/DECISIONS.md` (SRC-) for decisions that bind you.

## Run tests
`/home/ychamel/Projects/MetaHarness-next/.dev/mh-home/tool-data/p_7vzkrw7lgpfd/sources-venv/bin/python -m pytest tests/sources/<file> -q` (numpy, scipy, pytest, jsonschema installed; no torch). Run narrow tests first. Use `--basetemp=build/pytest-sources -p no:cacheprovider` so nothing lands in `/tmp` (not allowed in this run: no `/tmp`, no `~/.local/share`). For the isolated env export `TIDE_INFERENCE_HOME=$MH_TOOL_DATA/tide-inference`. Never run heavy installs without `flock -w 1800 "$MH_PROJECT_LOCK"`. Unix sockets: `chdir` to a directory and use a short relative path (SRC-011).

## Conventions (from CONVENTIONS.md)
Public type annotations, small modules named for their responsibility, file docstring says purpose, pure logic apart from I/O, no import-time side effects, no wildcard imports, no duplicated constants (use `tide.common.SAMPLE_RATE` etc.). Errors: `tide.common.TideError(code, path, message, hint)` with a JSON pointer or input name in `path`, a useful `hint`. Logs to stderr. No dead code, no debug leftovers. Stable codes: `INVALID_INPUT, INVALID_DOCUMENT, MISSING_SOURCE, BAD_REFERENCE, UNSUPPORTED_VERSION, WORKER_UNAVAILABLE, MODEL_UNAVAILABLE, JOB_NOT_FOUND, CHECK_FAILED, IO_ERROR`.

## Frozen common API (tide.common, merged)
`TideError(code,path,message,hint="")` + `.as_dict()`, `read_wav(path)->(rate, float array (frames,channels))` (PCM 8/16/24/32 and float, any rate), `write_wav(path, audio (frames,2))` (shipping PCM16 48 kHz only), `sha256_file(path)`, `digest(obj)`, `canonical_json(obj)`, constants `SAMPLE_RATE=48000`.

## Source and rights records (rights.v1, quoted)
`<project>/sources/<source_id>.wav` is the immutable original; `<source_id>.json` the SourceRecord. Source ID = SHA-256 of the exact master bytes including header. Preserve rate, channels, bit depth and bytes. Index in `.tide/index.sqlite3` is rebuildable; sources never live in `.tide/`.
```
Rights {holder, license, evidence:[str], game:"allow"|"deny"|"unknown", pack:"allow"|"deny"|"unknown", attribution}
Contribution {kind:"synthesis"|"score"|"recording"|"model", origin, input_hashes:[hash], settings:{}, tools:{name:version},
              rights:Rights, prompt?, seed?, model?, revision?}
SourceRecord {version:1, source_id, sample_rate, channels, frames, duration_s, tags:[str], pitch_hz:number|null,
              provenance:Contribution, parents:[source_id]}      # we add bit_depth (additive)
```
Ingest metadata is `{tags, pitch_hz, provenance, parents}`. A `model` contribution requires exact prompt, seed, input hashes including conditioning, concrete model revision, settings and tool versions. Allowed rights need nonempty holder, license and evidence. Do not overwrite an existing sidecar with conflicting permissions. Parent IDs must resolve. Never export secrets or machine paths in evidence.

## Python seams (python.v1, quoted)
```python
# tide.store
ingest(project: Path, path: Path, metadata: Doc) -> Doc      # SourceRecord, immutable native bytes
record(project, source_id) -> Doc                             # verifies both files and hash
read_native(project, source_id) -> tuple[int, ndarray]        # (rate, frames x native channels float)
search(project, query="", tags=None, limit=10) -> list[Doc]
# tide.worker (lightweight client only)
probe() -> Doc          # worker.v1 health, even if unavailable
request(op, params) -> Doc   # unwraps results, raises typed errors
```
`record` and `read_native` work on checked-in sidecars with no database or worker. `probe` returns the health result even if unavailable. No model imports or implicit worker startup in `tide`.

## Worker protocol (worker.v1, quoted)
Unix socket at `$TIDE_WORKER_SOCKET` or `$XDG_RUNTIME_DIR/tide-worker.sock`, owner-only project-local fallback. One compact UTF-8 JSON line per connection in each direction, closed after reply. Never send audio over the wire.
```
request {version:1,id,op,params}   success {version:1,id,ok:true,result}   failure {version:1,id,ok:false,error:{code,path,message,hint?}}
health {} -> {available,reason,device,total_vram_mb,free_vram_mb,model,revision,warm,queue_depth}
submit {project(abs),kind:ingredient|texture|music,prompt,seed,duration_s,tags?,conditioning_id?,settings?} -> Job
status {job_id} -> Job     cancel {job_id} -> Job
Job {job_id, state:queued|running|cancelling|cancelled|succeeded|failed, progress:[0,1], stage, queue_position?,
     source_id?, record?, preview?, elapsed_s?, inference_s?, warm?, peak_vram_mb?, error?:{code,path,message,hint?}}
```
One active generation per device, queue the rest. Cancel pending immediately, running cooperatively, discard cancelled output before promotion, never report completion for cancelled work. Terminal calls idempotent while the worker runs. Successful audio is saved through the store with full provenance; inference time is distinct from queue time; cold load and warm inference distinct; no synthetic latency or VRAM values when unavailable (use null).

## Reporting
Hand off: commit hash, commands run, results, artifacts, gaps. Do not weaken the acceptance tests in `tests/sources/*_acceptance.py`; if one looks wrong, message the lead with evidence.
