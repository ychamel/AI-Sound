# Tide operations

Install the CPU package from the project root with `python -m pip install -e .`.
Run `python -m tide --help` to list operations. Paths are resolved from the
caller’s current directory; successful results return absolute artifact paths.
Every operation prints one compact JSON envelope to stdout:

```text
{"version":1,"ok":true,"op":"build","result":{...}}
{"version":1,"ok":false,"op":"build","error":{"code":"...","path":"...","message":"...","hint":"..."}}
```

Use `error.code`, `error.path` and `error.hint` to find and fix a failure; the
hint is optional. Operation errors exit 1. Unknown operations and process
startup errors exit 2. Success exits 0. An argparse usage error also exits 2.

## CLI input rules

The registry is the source of truth for CLI and MCP inputs. Flags use kebab
case for underscores, such as `--duration-s` and `--conditioning-id`. Supply
arrays by repeating a flag or passing one JSON array, for example
`--events footstep --events gate_unlock` or `--events '["footstep","gate_unlock"]'`.
Supply object fields such as `--metadata` and `--settings` as JSON. Use
`--json '<object>'` to provide the complete argument object; do not combine it
with operation flags. Unknown keys are rejected.

## Operation catalog

All inputs are strings unless the type is shown. Required inputs are listed
first; `?` means optional. Results below are the keys callers should rely on;
artifact contents live in the returned files.

| Operation | Inputs | Success result | Typical errors |
| --- | --- | --- | --- |
| `health` | none | `cpu_ok`, Python/NumPy/SciPy versions, `godot`, `worker` | `INVALID_INPUT` for supplied keys; unavailable worker is reported in the result, not as an operation failure |
| `validate` | `project`, `target?` | `valid`, `documents` | `INVALID_INPUT`, `MISSING_SOURCE`, `INVALID_DOCUMENT`, `BAD_REFERENCE`, `BAD_ROUTE`, `BAD_LOOP` |
| `inspect` | `project`, `events?` (string array) | `project_id`, present/missing event IDs, mappings, buses, summary | `INVALID_INPUT`, `MISSING_SOURCE`, `INVALID_DOCUMENT` |
| `ingest` | `project`, `path`, `metadata` (object) | `source_id`, `record` path | `INVALID_INPUT`, `MISSING_SOURCE`, `IO_ERROR` |
| `search` | `project`, `query?`, `tags?` (string array), `limit?` (integer, default 10) | `count`, `matches` with source IDs, tags, duration, pitch, permissions and record paths | `INVALID_INPUT`, `IO_ERROR` |
| `generate` | `project`, `kind` (`ingredient`, `texture`, `music`), `prompt`, `seed` (integer), `duration_s` (>0), `tags?`, `conditioning_id?`, `settings?` | Worker Job, including its `job_id`, state and progress | `INVALID_INPUT`, `WORKER_UNAVAILABLE`, `MODEL_UNAVAILABLE`, `RIGHTS_BLOCKED` |
| `job` | `job_id`, `action` (`status` or `cancel`) | Worker Job state and progress | `INVALID_INPUT`, `WORKER_UNAVAILABLE`, `JOB_NOT_FOUND` |
| `build` | `project`, `out`, `target` (`cue:<id>`, `event:<id>`, `score:<id>` or `scene:<id>`), `pin?` | `target`, `bank`, `build`, optional `trace`, cache hit/miss counts and `affected_events` | `INVALID_INPUT`, `INVALID_DOCUMENT`, `MISSING_SOURCE`, `BAD_REFERENCE`, `BAD_ROUTE`, `BAD_LOOP`, `PIN_CONFLICT` |
| `revision` | `project`, `out`, `name`, `action` (`pin`, `diff`, `keep`, `restore`), `items?` (string array; required and non-empty for `keep`/`restore`) | `name`, `manifest`, `changes`, `affected_events` | `INVALID_INPUT`, `INVALID_DOCUMENT`, `MISSING_SOURCE`, `PIN_CONFLICT`, `IO_ERROR` |
| `audition` | `bank`, `out`, `trace?` | `review`, `metrics`, `diagnostics`, `notes`, `serve_command` paths/command | `INVALID_INPUT`, `INVALID_DOCUMENT`, `MISSING_SOURCE`, `IO_ERROR` |
| `check` | `bank`, `out`, `review?`, `engine?`, `use?` (`game` or `pack`) | `passed`, `report`, `diagnostics`, `issues`; `release` when `use` is supplied (**OPEN** with `use` until R is integrated) | `INVALID_INPUT`, `INVALID_DOCUMENT`, `MISSING_SOURCE`, `CHECK_FAILED` |
| `export` | `bank`, `out`, `use` (`game` or `pack`) | exported `bank`, `report`, included/excluded counts and `affected_events` | `INVALID_INPUT`, `INVALID_DOCUMENT`, `MISSING_SOURCE`, `RIGHTS_BLOCKED`, `IO_ERROR`; backend integration is **OPEN** |

`ingest.metadata` follows the source-record contract: `tags`, `pitch_hz`,
`provenance`, and `parents`. Record provenance, origin, tool/settings details,
and explicit rights for both `game` and `pack`; unknown rights remain unknown.
`revision.items` selectors include `source:gate_chime`,
`composition:causeway`, `performance:steps`, `performance:pulse`, and
`mix:music`. `keep` and `restore` always name the selected items.

For `ingest`, `path` must name an existing native audio file. Record a take
with its rights, then search by tag:

```bash
python -m tide ingest --project work/tide_gate --path incoming/gate_take.wav --metadata '{"tags":["gate_chime"],"pitch_hz":880,"provenance":{"kind":"recording","origin":"studio take","input_hashes":[],"settings":{},"tools":{"recorder":"1"},"rights":{"holder":"Studio","license":"Original","evidence":["creator statement"],"game":"allow","pack":"unknown","attribution":"Studio"}},"parents":[]}'
python -m tide search --project work/tide_gate --query gate --tags '["gate_chime"]' --limit 10
```

`generate` and `job` contact the local worker. They do not make a cloud request
or substitute fabricated audio when the worker is stopped. Check `health` for
worker status. CPU validation, project builds, review, search and release
operations are designed to run without inference. Release export is a separate
adapter path; `tide.release` is not merged in this worktree, so end-to-end
export is **OPEN**. Live model generation is
**OPEN** when the worker/model is unavailable; this machine’s current health
result reports the worker stopped and the NVIDIA driver unavailable.

`check` always writes `check/report.json`. On measured failure, it returns
`CHECK_FAILED` with that report path in `error.path` and a concise first issue
in `error.message`; open evidence is listed in the report separately. An
optional `use` also verifies the release for that use.

## MCP client

Use the same operation names, schemas and results over MCP stdio. Configure a
client with:

```json
{"command":"python","args":["-m","tide","mcp"]}
```

The server supports initialize/version negotiation, ping, `tools/list`, and
`tools/call`. A call names the operation and passes its input object as
`arguments`; operation errors keep the Tide envelope in the text content and
set `isError` in structured content. Protocol errors use JSON-RPC errors. Logs
go to stderr; the transport exits cleanly on EOF.

## Process commands

`python -m tide mcp` starts the long-lived MCP stdio transport. Start the review
page with `python -m tide serve --review <review.json> [--other <review.json>]
[--port N] [--host 127.0.0.1]`. The server binds only to `127.0.0.1` or `::1`;
port `0` selects an available port. It prints one JSON line containing the URL
and review paths, then serves until interrupted. See [Review](review.md) for
pairing and page controls.

## Troubleshooting

- `UNKNOWN_OPERATION`: use `python -m tide --help` and choose a catalog name.
- `INVALID_INPUT`: check the reported JSON pointer, kebab-case flag, value
  type, and schema. For list flags, repeat the flag or pass a JSON array.
- `MISSING_SOURCE` or `INVALID_DOCUMENT`: check the path relative to the
  current directory and validate the authored versioned JSON documents.
- `WORKER_UNAVAILABLE`: `health` reports why. Start the configured local
  worker explicitly; do not expect `generate` to fall back to a model download
  or another service.
- `RIGHTS_BLOCKED`: inspect the rights report and resolve each contribution's
  holder, license, evidence, and permission for the requested use. `game`
  permission does not imply `pack` permission.
- `CHECK_FAILED`: open the report named by `error.path`, then inspect its issue
  file/range/value/threshold fields and the returned diagnostics path.
- `serve` rejects a non-loopback host. For paired reviews, align sample rate,
  frame count, and layer keys before using `--other`.

For runnable fixture calls and revision walkthroughs, see
[`skills/tide-studio/examples.md`](../skills/tide-studio/examples.md).
