# Stable Audio GPU generation benchmark

## Recommended settings on 6 GiB

These are metric-based starting points from the 42 WAVs generated on a GTX 1660 Ti. Nobody has
listened to the takes. Times and audio metrics refer to the local SFX base checkpoint.

| Use                | Starting point                                                                                                                                    | Evidence                                                                                                                                                                                                                                               |
| ------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Dry SFX            | **fp32, Euler, 25 steps, CFG 7, 2 s, detailed prompt.**                                                                                           | The warm take took 3.19 s. The two seeds had 2–3 full-scale samples and CLAP cosine 0.316–0.346. The fp16 CFG 10 alternative hit zero full-scale samples on both seeds and took 13.73 s per warm take.                                                 |
| Sustained textures | **fp32, Euler, 25 steps, CFG 7, 10 s, detailed prompt.**                                                                                          | Both seeds took 4.31–4.32 s, hit zero full-scale samples and spent 5.0–6.6% of frames below the silence threshold. In fp16, the detailed prompt scored higher than the short prompt against the common reference and reduced the silent fraction.      |
| Music              | For a prototype, **fp16, Euler, 25 steps, CFG 7, 10 s, short piano prompt** via the benchmark. Music in Tide requires a music-capable checkpoint. | The two short-prompt takes hit zero full-scale samples and scored 0.327 and 0.420 against the detailed reference. Detailed prompts hit full scale in both tested precisions. This comparison measures the SFX checkpoint's response to a music prompt. |

Select fp32 for a resident Tide worker with `inference/serve.sh --model stable-audio-3-small-sfx-base --precision fp32`.
CUDA defaults to fp16. The matched warm Euler takes ran **4.3–4.6× faster in fp32** on this GPU, and the
largest measured fp32 reservation was **2,954 MiB of 6,144 MiB**.

### What to avoid

- **RK4 on the pinned Stable Audio path.** The fp32 25-step control took 0.08 s and emitted **zero
  sampler callbacks**. The sampler iterates a one-dimensional schedule while this checkpoint
  supplies a batched schedule. The output WAV and its cosine (−0.030) are recorded as
  `incomplete_sampling`. The earlier fp16 RK4 run took 0.30 s and scored −0.052. Callback counts
  were added after that run.
- **Pingpong and the short wood-hit prompt when sample headroom matters.** With fp16 at matched
  settings, pingpong hit full scale 599–2,690 times per take. The short prompt hit full scale
  945–1,469 times versus 2–4 for the detailed prompt with Euler.
- **50 steps as the starting point for these prompts.** The warm wall times roughly doubled
  from 25 steps. Mean reference cosine in the paired fp16 tests moved by −0.006 for the dry hit,
  −0.015 for surf and −0.003 for the detailed piano prompt.

## Measured performance

Both modes used the same CUDA backend and one model load per batch. Each cell with a range
spans the two seeds (47 and 83). Ranges in the warm columns exclude the first take after load.

| Euler setting         | fp16 cold | fp32 cold | fp16 warm |   fp32 warm | fp16 max allocated / reserved | fp32 max allocated / reserved |
| --------------------- | --------: | --------: | --------: | ----------: | ----------------------------: | ----------------------------: |
| Dry, 2 s, 25 steps    |   14.38 s |    3.95 s |   13.66 s |      3.19 s |             1,698 / 2,618 MiB |             2,836 / 2,880 MiB |
| Dry, 2 s, 50 steps    |         — |         — |   27.17 s |      6.30 s |             1,698 / 2,618 MiB |             2,835 / 2,880 MiB |
| Surf, 10 s, 25 steps  |         — |         — |   19.99 s | 4.31–4.32 s |             1,724 / 2,622 MiB |             2,881 / 2,954 MiB |
| Piano, 10 s, 25 steps |         — |         — |   19.99 s |      4.32 s |             1,724 / 2,622 MiB |             2,882 / 2,954 MiB |
| Whole matrix peak     |         — |         — |         — |           — |         **1,724 / 2,622 MiB** |         **2,882 / 2,954 MiB** |

Load took **12.07 s in fp16** and **11.46 s in fp32**. The GPU tool took 624 s for the 33-take fp16
matrix and 51 s for the nine-take fp32 matrix. The tested clips contained no nonfinite samples or
fully silent takes.

## Selected clips and take measurements

All four review samples were warm and use Euler at 25 steps. Their underlying store records carry
unknown rights for game and pack. CLAP reports the cosine against the reference prompt for each
family so that the short and detailed variants have a common target.

| WAV                                                                   | Case and seed     | Precision | Duration / CFG | Wall / RTF     | Allocated / reserved |
| --------------------------------------------------------------------- | ----------------- | --------- | -------------- | -------------- | -------------------- |
| [Dry wood hit](../deliverables/benchmark/dry-fp32.wav)                | `dry-base-83`     | fp32      | 2 s / 7        | 3.19 s / 1.59  | 2,836 / 2,880 MiB    |
| [Dry wood hit, CFG 10](../deliverables/benchmark/dry-cfg10-fp16.wav)  | `dry-cfg10-47`    | fp16      | 2 s / 10       | 13.73 s / 6.87 | 1,698 / 2,618 MiB    |
| [Surf](../deliverables/benchmark/surf-fp32.wav)                       | `texture-base-83` | fp32      | 10 s / 7       | 4.32 s / 0.43  | 2,881 / 2,954 MiB    |
| [Short piano prompt](../deliverables/benchmark/piano-prompt-fp16.wav) | `music-short-83`  | fp16      | 10 s / 7       | 19.99 s / 2.00 | 1,724 / 2,622 MiB    |

| Take              |  Peak | RMS dBFS | Crest dB | DC L/R                | Full-scale samples | Centroid Hz | Leading/trailing silence s | Stereo r | CLAP exact/reference |
| ----------------- | ----: | -------: | -------: | --------------------- | -----------------: | ----------: | -------------------------- | -------: | -------------------- |
| `dry-base-83`     | 1.000 |   −29.34 |    29.34 | −0.000015 / −0.000015 |                  2 |       1,212 | 0.000 / 1.827              |    1.000 | 0.346 / 0.346        |
| `dry-cfg10-47`    | 0.899 |   −29.36 |    28.44 | −0.000050 / −0.000050 |                  0 |       1,250 | 0.000 / 1.814              |    1.000 | 0.329 / 0.329        |
| `texture-base-83` | 0.532 |   −29.81 |    24.32 | 0.000159 / 0.000160   |                  0 |       1,862 | 0.000 / 0.048              |    1.000 | 0.309 / 0.309        |
| `music-short-83`  | 0.994 |   −15.18 |    15.13 | 0.000422 / 0.000418   |                  0 |         699 | 0.000 / 0.394              |    1.000 | 0.227 / 0.420        |

## Other comparisons

| Change in fp16                       | Measured result                                                                                                                                                                                  |
| ------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Dry hit at 8 steps                   | 4.59–4.60 s versus 13.66 s warm at 25. Mean reference cosine was 0.337 versus 0.330, but the two 8-step scores spread from 0.271 to 0.404.                                                       |
| Dry hit at CFG 3 or 10               | Mean reference cosine was 0.369 at 3, 0.330 at 7 and 0.308 at 10. CFG 10 eliminated full-scale hits in the measured pair.                                                                        |
| DPM++ at the dry defaults            | 13.76–13.78 s and mean reference cosine 0.335, compared with Euler's 13.66 s warm and 0.330.                                                                                                     |
| 10 s dry hit, seed 47                | Compared with 2 s, wall time went from 14.38 s cold to 19.99 s warm, full-scale samples rose from 4 to 349, and reference cosine rose from 0.321 to 0.394.                                       |
| Audio-to-audio, init noise level 0.5 | Both warm dry takes completed in about 14.00 s. They used the same-seed ingested takes as parents and had zero full-scale samples. Mean reference cosine was 0.300 versus 0.330 for the parents. |

The full take tables include native source paths. Original PCM24 WAVs and provenance records
are under `$MH_TOOL_DATA/tide-bench/2026-12-13-gtx1660ti/{fp16,fp32}/sources/`. The checked-in
review folder is 4.37 MB including its reports. [fp16 JSON](../deliverables/benchmark/fp16.json) ·
[fp16 CSV](../deliverables/benchmark/fp16.csv) · [fp32 JSON](../deliverables/benchmark/fp32.json) ·
[fp32 CSV](../deliverables/benchmark/fp32.csv) · [Review source IDs](../deliverables/benchmark/samples.json)

## AC3 acceptance

The real worker run reported **MEASURED** for `stable-audio-3-small-sfx-base`. Four native stereo
takes were ingested and reopened after worker shutdown. A running 60 s texture job cancelled
without promoting a source. The initial invocation required a music-capable model even when the
model argument selected only SFX. The acceptance runner now measures the selected worker kinds
and records missing kinds. [AC3 record](../deliverables/benchmark/real_generation.json)

| Worker case    | Duration |    Load | Cold inference | Warm inference | Peak allocated |
| -------------- | -------: | ------: | -------------: | -------------: | -------------: |
| Dry ingredient |    1.5 s | 14.92 s |        30.63 s |        29.22 s |    1,694.3 MiB |
| Surf texture   |     20 s | 11.00 s |        56.28 s |        55.74 s |    1,726.5 MiB |

Each AC3 pair used Euler, 50 steps and CFG 7 with seeds 1 and 2. Measured evidence covers ingredient
and texture only. AC3 remains open pending a music-capable worker run, independent listening notes
and owner rights attestation. Gated post-trained model access remains unverified.

## Method

- Hardware was the NVIDIA GeForce GTX 1660 Ti (6,144 MiB, driver 595.112.07), visible inside
  `gpu_run`. Benchmark generation called `StableAudio3Backend` directly in CUDA. It used the
  local `stabilityai/stable-audio-3-small-sfx-base` snapshot at
  `b332479a012f83c24c4381f331ce594284ec8a81`, Stable Audio code at
  `4007b6f2987bcb760626c2b4ae3e3541753984e9` and torch 2.7.1+cu126. Each precision ran in a fresh
  process with one resident model load. The fp16 option casts the registered diffusion model
  modules to half precision. The frozen T5Gemma encoder follows the upstream conditioner's
  own loading path in both modes. [Matrix and full prompts](../inference/evaluate/bench_generation.json)
- Cold is the first generation after load. The wall timer wraps the backend call, including
  prompt encoding, sampling, decoding, CPU transfer and CUDA synchronization. It excludes loading,
  waveform analysis, store I/O and scoring. RTF is wall seconds per actual output second. VRAM
  columns use PyTorch allocator high-water marks in MiB. Peaks include resident weights, and
  the reserved figure reflects allocator caching across takes in the same process.
- Waveform values are measured on the raw returned stereo samples before PCM24 storage.
  Full-scale hits count samples at or beyond ±1. Stable Audio clamps its decoded output before
  returning it, so the original overshoot is unavailable. RMS is whole-clip dBFS, crest is
  peak to RMS in dB, DC is the per-channel mean, and the centroid uses summed channel Welch
  power with up to 2,048 samples per Hann window. Stereo correlation is Pearson's coefficient.
  Silence means both channels are at or below −60 dBFS for a frame. Results include silent
  fraction and leading and trailing runs.
- CLAP used the cached `laion/clap-htsat-unfused` checkpoint at
  `8fa0f1c6d0433df6e97c127f64b2a1d6c0dcda8a` in a separate CPU pass. It scores mono 48 kHz playback
  from each native master, using up to the first 10 seconds and the checkpoint's `repeatpad`
  for short clips. The report uses cosine against the same detailed reference across each
  prompt family. Results also include cosine against the exact input prompt. Neither score
  evaluates timing, musical structure, or suitability for a game mix.
- Every valid take was ingested into Tide's content-addressed source store as 44.1 kHz stereo
  PCM24. Conditioning inputs and model rights, attribution and settings are in the source
  records. Review WAV copies use PCM16 at the original rate and duration. [Review files and provenance](../deliverables/benchmark/)

## Comparisons and evidence still missing

- Public small-music-base and medium-base weights were absent. The gated small-sfx, small-music
  and medium post-trained weights were also absent. This run used the single locally installed
  generator and made no downloads.
- The music prompts are a direct inference technique check on the SFX checkpoint. Tide's
  worker catalog does not accept music jobs with this checkpoint. AC3 music, cancellation
  on a music job, long-form structure, inpainting and loop seam behavior are unmeasured.
- The matrix covers a small set of prompts and seeds. Comparisons are mostly paired within one
  sound family at a time. Hardware and settings outside the measured cases may behave
  differently, and the fast settings are leads for auditioning. Nobody has listened to the
  takes. Output rights for game and pack are both `unknown`.

## Rerun

Use the existing inference environment and cached model snapshots. Run each command below
from the repository root as a `gpu_run` command. Allow up to 1,200 seconds per benchmark
batch and use a fresh output directory for each run.

```bash
inference/evaluate/bench_generation.sh generate \
  --config inference/evaluate/bench_generation.json --precision fp16 \
  --output "$MH_TOOL_DATA/tide-bench/rerun-gtx1660ti/fp16"
```

```bash
inference/evaluate/bench_generation.sh generate \
  --config inference/evaluate/bench_generation.json --precision fp32 \
  --output "$MH_TOOL_DATA/tide-bench/rerun-gtx1660ti/fp32"
```

Run scoring from a plain shell after the two generation jobs have finished. It updates both
`results.json` and `results.csv` in place while reusing the ingested WAVs.

```bash
inference/evaluate/bench_generation.sh score \
  "$MH_TOOL_DATA/tide-bench/rerun-gtx1660ti/fp16" \
  "$MH_TOOL_DATA/tide-bench/rerun-gtx1660ti/fp32"
```

Run acceptance as a separate `gpu_run` command with a 900-second timeout. The script writes
`build/sources/real_generation.json` plus the source project named inside that record.

```bash
TIDE_REAL_GPU=1 TIDE_INFERENCE_HOME="$MH_TOOL_DATA/tide-inference" \
  inference/evaluate/real_acceptance.sh --model stable-audio-3-small-sfx-base
```
