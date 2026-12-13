---
name: tide-generate
description: Generate a batch of Tide takes with one local CUDA worker.
needs: [gpu]
made_by: packager
why: Share one model load across several takes in a consumer's audio project.
---

# Tide generate

## Install in a game project

Install the CPU package using [tide](../tide/SKILL.md), then copy this folder.

```bash
cp -R /path/to/AI-sound/.mh/tools/tide-generate .mh/tools/
```

Use a prepared Python 3.12 inference environment with the model already
installed. The tool reads `TIDE_INFERENCE_HOME`, defaulting to
`$MH_TOOL_DATA/tide-inference`. Point it at an existing inference environment
if yours is elsewhere. For environment setup, see `docs/sources.md` in the
AI-sound checkout. The worker loads weights offline.

The tool starts `inference/serve.sh` and loads Tide's worker-side code from
the checkout recorded at CPU installation. Pass `--checkout /path/to/AI-sound`
if you installed a wheel or moved the checkout. Use a CPU package and worker
checkout from the same Tide version.

## Generate three footstep takes

From the Godot project root, save `footsteps.json` with these takes.
Use an existing Tide project directory for `--project`, such as `audio`.

```json
[
  {
    "kind": "ingredient",
    "prompt": "A boot heel on dry stone, a short grit scrape, close microphone",
    "seed": 4101,
    "duration_s": 1,
    "tags": ["footstep"],
    "settings": { "steps": 8 }
  },
  {
    "kind": "ingredient",
    "prompt": "A boot heel on dry stone, a short grit scrape, close microphone",
    "seed": 4102,
    "duration_s": 1,
    "tags": ["footstep"],
    "settings": { "steps": 8 }
  },
  {
    "kind": "ingredient",
    "prompt": "A boot heel on dry stone, a short grit scrape, close microphone",
    "seed": 4103,
    "duration_s": 1,
    "tags": ["footstep"],
    "settings": { "steps": 8 }
  }
]
```

When `tide-generate` appears in your MetaHarness tool list, call `gpu_run`
with `tool` set to `tide-generate` and `args` set to
`["--project", "audio", "--batch", "footsteps.json"]`. If the copied tool is
outside that list, use `gpu_run` in command form from the game project root.
Set the GPU run timeout to cover model startup and all takes.

```bash
.mh/tools/tide-generate/run.sh --project audio --batch footsteps.json
```

Use `--precision fp32` on GTX 16xx-class cards. On a GTX 1660 Ti, matched
warm Euler cases benchmarked about four times faster in fp32. The CUDA worker
defaults to fp16, and `--precision fp16` selects it explicitly.

The default model is `stable-audio-3-small-sfx-base`. Use `--model` to choose
another installed model that supports your `kind`. Each object uses Tide's
`generate` input fields and can include `conditioning_id`, `tags`, and
`settings`. The tool supplies `project` to every take. Use `--startup-timeout`
and `--take-timeout` for time limits in seconds, with defaults of 300 and 600.

Pass `--attestation FILE` only when you have an owner's attestation to use.
Tide records provenance for each source. Without an attestation, generated
game and pack rights stay `unknown`. Use each successful take's `source_id`
in the cue layer and follow [Tide's build and export example](../tide/SKILL.md).

## Results and exit codes

The tool runs one model load, then submits and polls the takes in order. The
worker exits when the batch ends. Logs go to stderr and one JSON report goes
to stdout. `load_s` is the worker's model load time. Successful `takes` entries
give `source_id`, `native_path`, `record`, `inference_s`, `elapsed_s`, `warm`,
and `peak_vram_mb` when the worker can measure it. Take failures retain their
Tide error details. A timeout or lost worker ends the batch and the report
keeps the results collected so far.

- `0` when all takes succeed.
- `1` for a take failure, timeout, or worker failure.
- `2` for invalid arguments, batch input, or missing setup.
- `130` or `143` if the tool receives SIGINT or SIGTERM.

Native WAVs and sidecars go to `<project>/sources/`. Disposable previews
go to `<project>/.tide/previews/`. Each Linux run uses a private socket under
`$MH_TOOL_DATA/tide-generate/` and removes it on exit. The inference environment
and model caches stay under `TIDE_INFERENCE_HOME`.
