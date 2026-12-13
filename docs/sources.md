# Sources and local inference

Workstream S owns three things: the immutable **source store**, **search** over it, and the optional
**local inference worker** that generates sources. Decisions are `SRC-001..` in `plan/sources/DECISIONS.md`;
model facts and licences are in `docs/models.md`.

## Source store (`tide.store`, no model imports)

```
<project>/sources/<sha256>.wav    # exact bytes of an import, or PCM24 44.1 kHz stereo for a generated take
<project>/sources/<sha256>.json   # SourceRecord sidecar (provenance, rights, tags, native format, parents)
<project>/.tide/index.sqlite3     # search index, rebuildable
<project>/.tide/previews/         # disposable
<project>/.tide/pins/             # never touched by S
```

The id is the SHA-256 of the WAV bytes. A sidecar without `bit_depth` is valid. Ingesting the same bytes
again is a no-op unless the new permissions conflict, which raises `INVALID_INPUT` (path `…/rights/<field>`)
and leaves the sidecar unchanged (SRC-009).

| Call | Purpose |
| --- | --- |
| `ingest(project, path, metadata)` | import a WAV verbatim |
| `ingest_audio(project, rate, audio, metadata)` | store generated audio at its native rate as PCM24 (SRC-003) |
| `record`, `read_native` | sidecar and native samples; consumers resample |
| `lineage(project, ids)` | ancestors through `parents`; C uses it for `bank.sources` |
| `search(project, query, tags, limit, like=)` | see below |

### Search

Plain SQLite tables, ranking in Python, no FTS5 dependency (SRC-007). The index syncs on demand, keyed by
sidecar size, mtime and SHA, so deleting `.tide/index.sqlite3` only costs a rebuild.

- Text: token score over tags, description and kind; all requested `tags` must match.
- `like=<source_id>`: nearest by a 12-number spectral descriptor vector (RMS, crest, centroid, rolloff,
  flatness, zero crossings, six octave bands), the reference excluded.
- Ties break by source id, so results are deterministic.

Quality is measured on a fixed synthetic corpus (`tests/sources/fixtures/`), not against thresholds set after
a first run. Results are P@3 / MRR over the listed queries:

| Ranker | Full metadata | Sparse metadata (tags and descriptions removed) |
| --- | --- | --- |
| text | 0.917 / 0.917 | 0.750 / 0.917 |
| tag filter | 1.000 / 1.000 | 0.333 / 1.000 |
| descriptors (`like=`) | 0.944 / 0.958 | 0.944 / 0.958 |

Fixed cases pass in both: "bright metal chime" ranks bell1 in the top 3; tag filters `rumble` and `footstep`
return sea1 and step1; bell1 ranks ahead of sea1 for `like=bell0`. Descriptor similarity is the only ranker
that does not degrade when metadata is sparse, which is why it is kept alongside text.

CLAP (`inference/evaluate/clap_eval.py`, CPU) scored 0.833 / 0.856 in both settings: better than sparse text on P@3, worse on MRR and worse than full text. It is **not adopted** (SRC-012); details in `docs/models.md`.

## Inference worker

The worker runs in a **separate Python 3.12 environment** under `$TIDE_INFERENCE_HOME` (SRC-001), never in the
project's environment. `tide.worker` is the stdlib client and wire protocol (`worker.v1`, newline-delimited
JSON over a Unix socket; socket paths must be at most 100 bytes, SRC-011). The server is `inference/tide_inference`.

```
inference/setup.sh                                                    # env, several GB, no weights
$TIDE_INFERENCE_HOME/venv/bin/python -m tide_inference.fetch --model <id> [--dry-run]   # explicit weight download (SRC-013)
inference/serve.sh --model <id> [--device cuda|cpu] [--socket PATH] [--attestation FILE]
python -m tide.worker probe                                           # one JSON line, see below
```

Run `setup.sh` from the final checkout: it installs `tide` into the worker environment as an editable path, which breaks if that checkout is removed.

`TIDE_INFERENCE_HOME` defaults to `${XDG_DATA_HOME:-~/.local/share}/tide/inference`. The server never
downloads (SRC-013) and loads only a pinned, size-verified snapshot offline.

One worker holds one model warm (SRC-005); the catalog (`inference/tide_inference/catalog.py`) maps kinds to
models and pins revisions. Jobs: submit, status, cancel, shutdown. Cancel is honoured until the commit point,
the instant before promotion into the store; after it the job ends `succeeded` (SRC-014). A take generated
from `conditioning_id` records `parents=[conditioning_id]`.

### Probe

`python -m tide.worker probe` prints one JSON line with `service` (`running` or not), `gpu` (available,
driver, VRAM, kernel module, reason, next action) and `next_action`. It works with no worker running and no
GPU, and it never raises. Reason text depends on what the process can see: from a normal shell a
driver/library mismatch reads "NVML 595.112 vs kernel module 595.99.02", while inside a sandbox `nvidia-smi`
may only report "exit status 9, couldn't communicate with the NVIDIA driver". Both mean the GPU is unusable.

### Rights policy (SRC-004)

Generated takes carry `rights.game` and `rights.pack` = `unknown` unless the worker was launched with
`--attestation <json>` supplied by the owner. Attribution always includes "Powered by Stability AI". Stability's
community licence has a revenue limit and the T5Gemma encoder carries the Gemma terms, so a person decides
release rights. See `docs/models.md` for the licence details.

## Real acceptance (AC3) and evidence levels

`TIDE_REAL_GPU=1 inference/evaluate/real_acceptance.sh --model <id>` generates real takes, ingests them, and
writes `build/sources/real_generation.json` with queue, load and generation timing. Without `TIDE_REAL_GPU`
(or with an unhealthy device probe) the test skips, does no network access, and writes the same file with
`status: OPEN`, the blocker and the rerun command (SRC-010). Statuses (SRC-015):

- `VERIFIED`: GPU run with non-empty listening notes and a rights attestation. Only this closes AC3.
- `MEASURED`: GPU run without listening notes or attestation.
- `OBSERVATION`: CPU run (`--allow-cpu`). Never AC3 evidence (SRC-006).

## Tests

```
python -m pytest tests/sources -q
```

Unit and acceptance tests use a fake backend over the real socket protocol and need no GPU, network or model.
Exactly one test skips by default: the real generation test.

## Open items

- **AC3 is OPEN**: the NVIDIA driver and library versions mismatch and only the owner can reload the module.
  Rerun the command above once `python -m tide.worker probe` reports `gpu.available: true`.
- Gated post-trained Stable Audio 3 repositories answered 401 anonymously; whether the owner's account has
  access is unknown. The ungated `*-base` models are the catalog fallback.
- Listening notes and a rights attestation are required from a person before any evidence is `VERIFIED`.
- `store.lineage` and `search(like=)` are additive API (SRC-008); T may expose `like` and the probe extras.
