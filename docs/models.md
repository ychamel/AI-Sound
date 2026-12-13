# Model evaluation: Stable Audio 3.0 and CLAP

Status as of 2026-12-13. **Real generation on the GPU is OPEN** (see [Device state](#device-state)).
Everything below is labelled **verified** (observed by us on this date from the cited source or on this machine),
**claimed** (vendor statement, not reproduced by us) or **unknown**. Nothing here is an audio-quality finding:
no model has been run on this machine yet. Recheck commands are listed so the table can be refreshed.

## Device state

Observed on 2026-12-13, commands run unprivileged and read-only (no driver, module or service was touched):

| Check | Result |
| --- | --- |
| `nvidia-smi` | `Failed to initialize NVML: Driver/library version mismatch`, `NVML library version: 595.112` (verified) |
| `/proc/driver/nvidia/version` | kernel module `NVIDIA UNIX Open Kernel Module 595.99.02` (verified) |
| `/dev/nvidia0`, `nvidiactl`, `nvidia-uvm` | present (verified) |
| VRAM total/free, GPU model | **unknown**, NVML cannot initialize |

Exact blocker: the loaded kernel module is 595.99.02 while the user-space NVML library is 595.112. NVML refuses
to initialize until the module is reloaded or the host restarted so both match. That is an owner action;
this project never restarts the host or touches drivers. `tide.worker.probe()` repeats this check on every call
and returns the reason, so the state is rechecked each time instead of cached.

Rerun after the owner restarts: `python -m tide.worker probe` (or `tide.worker.probe()`), then
`inference/evaluate/real_acceptance.sh` (see [sources.md](sources.md)).

## Access and licensing (verified from vendor pages, 2026-12-13)

Sources: [Stability announcement](https://stability.ai/news-updates/meet-stable-audio-3-the-model-family-built-for-artistic-experimentation-with-open-weight-models),
[code repository](https://github.com/Stability-AI/stable-audio-3) (MIT), Hugging Face model cards and API
(`https://huggingface.co/api/models/stabilityai/<repo>`), [Community License](https://stability.ai/community-license-agreement).

| Repo (`stabilityai/…`) | Pinned revision (HF `sha`) | Access | Params | Intended use |
| --- | --- | --- | --- | --- |
| `stable-audio-3-small-sfx` | `05ca3857881c94a2b84026b1111c537d78f5f9f0` | **gated=auto**: HF login, accepted terms (incl. Gemma Terms) | 0.6B card / 433M README (discrepancy, unresolved) | post-trained, 8 steps, sound effects |
| `stable-audio-3-small-music` | `8bdfb53c6b0fbc62113cd571fd37373efe15fa14` | gated=auto | same | post-trained, 8 steps, music |
| `stable-audio-3-medium` | `d4d3579395a8ac0df4ab13b5b1d7138ce7290f81` | gated=auto | ~2B card / 1.4B README | post-trained, music and SFX, needs CUDA + FlashAttention 2 per README |
| `stable-audio-3-small-sfx-base` | `b332479a012f83c24c4381f331ce594284ec8a81` | **public, not gated** (HTTP 200 on `model.safetensors`, 2,270,384,940 bytes) | small | pre-trained base “for fine-tuning”, 50 steps, CFG 7 |
| `stable-audio-3-small-music-base` | `4249e9179cd64a03fc016919c88d0e6f2c5617f3` | public | small | base |
| `stable-audio-3-medium-base` | `c397d9a6912dc8b1f71a80e7b9673f4d307e7f8c` | public | medium | base |
| Large (2.7B) | n/a | **API only**, not open weights | 2.7B | out of scope (cloud fallback is prohibited) |

* An anonymous request to a gated post-trained file returned HTTP 401 (verified). We did not look for or use any
  Hugging Face credentials, so whether the owner's account has accepted the terms is **unknown**. The gated repos need
  an authenticated account that accepted the terms; the public `*-base` repos are accessible anonymously now. They are described as base models intended for
  fine-tuning, so audio quality and speed (50 steps, CFG) differ from the post-trained models and must be judged by listening.
* Code: MIT. Weights: **Stability AI Community License** plus **Gemma Terms of Use** for the bundled T5Gemma text encoder
  (`t5gemma-b-b-ul2`, use restrictions in Gemma Terms §3.2). Each repo ships `LICENSE.md`, `LICENSE_GEMMA.md`, `NOTICE`.
* Community License terms that matter for a shipped game (verified from the license page):
  free commercial use only below US$1,000,000 annual revenue, otherwise an enterprise licence is needed;
  “You own any outputs”; outputs must not be used to create or improve a foundational generative AI model;
  distributing the materials needs the licence text, a Notice file and “Powered by Stability AI” display.
  Output redistribution terms are not separately specified on the page. Whether a particular project qualifies and complies is
  the owner’s attestation, not ours.
* Training data (claimed): licensed/CC data (small-sfx card: 806,284 AudioSparx + 472,618 Freesound CC-0/CC-BY/CC-Sampling+).
  Attribution duty for CC-BY training data is not described. Treat as an uncertainty.

**Rights consequence (decision SRC-004).** A generated take is recorded with `rights.game` and `rights.pack` = `unknown`
unless the worker was launched with an owner attestation file. Unknown rights exclude the take from both exports. This is the
“unverified model terms” case in rights.v1 contract.

## Capabilities (claimed unless noted)

| Property | Value | Status |
| --- | --- | --- |
| Output | stereo, **44,100 Hz** (`sample_rate` 44100, `audio_channels` 2 in `model_config.json`) | verified from config of small-sfx-base |
| Latent | 256-dim SAME autoencoder, downsampling 4096, `sample_size` 5,324,800 samples (~120.7 s) | verified config |
| Max length | small 120 s, medium 380 s | claimed (README) |
| Steps | post-trained 8 (`pingpong`, CFG 1.0); base 50 (`euler`, CFG 7) | claimed (cards) |
| Text conditioning | T5Gemma prompt, max 256 tokens; `seconds_total` timing | verified in config |
| Audio conditioning | `init_audio` + `init_noise_level` (audio-to-audio), `inpaint_audio` + mask seconds (inpaint/continuation), LoRA | claimed (README) |
| Peak VRAM (H200, unchunked) | small 1.69 GB (5 s) to 2.40 GB (120 s); medium 5.07 GB (5 s) to 6.52 GB (380 s) | claimed, **not our hardware** |
| Speed | under 2 s on H200, few seconds on M4 | claimed |
| CPU | README lists small models as CPU-capable | claimed |
| Python / torch | `stable-audio-3` is **not on PyPI**; install from GitHub (`main` was `4007b6f2987bcb760626c2b4ae3e3541753984e9`, 2026-11-25). `torch==2.7.1`, `torchaudio==2.7.1` (cu126 index), `transformers>=5.8.0`; Python ≥3.10. torch 2.7.1 has no Python 3.14 wheels | verified from `pyproject.toml` |

Consequences for the design: the model environment is a separate Python 3.12 environment (host is 3.14.4);
native model output is 44.1 kHz, so it is stored as a 44.1 kHz native master and resampled only by the consumer
(native-first rule); `stable-audio-3` carries its own inference API, so the backend adapter is thin; 8 GB-class VRAM is
the planning figure for the small models, ≥8 GB for medium, to be replaced by measurement.

## Variant selection (decision SRC-005)

| Kind | Preferred | Fallback while ungated access is missing |
| --- | --- | --- |
| `ingredient` (short dry SFX) | `small-sfx` | `small-sfx-base` |
| `texture` (sustained) | `small-sfx` (long duration) or `medium` | `small-sfx-base` |
| `music` | `small-music` | `small-music-base` |

One worker holds one model warm. Start one worker per model when several kinds are needed on a large GPU.

## CLAP evaluation (not adopted)

Candidates `laion/clap-htsat-unfused` and `laion/larger_clap_general`: both Apache-2.0 and not gated (verified via HF API; revisions
`8fa0f1c6d0433df6e97c127f64b2a1d6c0dcda8a`, `ada0c23a36c4e8582805bb38fec3905903f18b41`). They need torch and transformers, so they could only run
in the isolated environment. Baseline search is text and tags plus cheap spectral descriptors on CPU.

Result (S6, CPU, `laion/clap-htsat-unfused` at the pinned revision, weights SHA-256
`1cd3c601bc4afe0fa87be3de4c13dd2cfadd249fac1e29acf74a9b296c3219bb`; 12 queries, 3 relevant of 47 candidates each, the query example excluded).
This is a measurement on a synthetic corpus, not a listening result.

| Ranker | Full P@3 / MRR | Sparse P@3 / MRR |
| --- | --- | --- |
| text | 0.917 / 0.917 | 0.750 / 0.917 |
| tag filter | 1.000 / 1.000 | 0.333 / 1.000 |
| descriptors (`like=`) | 0.944 / 0.958 | 0.944 / 0.958 |
| CLAP | 0.833 / 0.856 | 0.833 / 0.856 |

CLAP beats sparse text by 0.083 P@3 but loses 0.061 MRR and trails full text on both, so it is **not adopted** (SRC-012). It would need torch and
transformers in the isolated environment. A larger set of unlabelled recordings with human relevance judgements is the evidence that would
change this. Rerun: `python inference/evaluate/clap_eval.py --fetch` (prints sizes, then downloads) and without `--fetch` offline.

## CPU smoke test (OBSERVATION, not AC3 evidence)

Run by S5 on 2026-12-13 with `--device cpu` while the GPU was down (SRC-006). `stable-audio-3-small-sfx-base`, pinned revision
`b332479a012f83c24c4381f331ce594284ec8a81`, seed 47, Euler 50 steps, CFG 7, prompt "A single clear struck brass bell, dry studio sound effect", 2 s.

- Download: 18 files, 4,763,959,691 bytes, 21 min 34 s on a retry after a stalled transfer (completed files are reused, partial files restart).
- Load 13.19 s; first inference 50.0 s on CPU (cold). Peak VRAM not applicable.
- Output ingested through `store.ingest_audio` as 44.1 kHz stereo PCM24, 88,200 frames, peak 0.764, RMS 0.097; the store reopened it after the worker shut down.
- Nobody listened to it. This shows the real API, load path and store integration work; it says nothing about GPU speed, VRAM or musical quality.

API facts that differ from the vendor README (stable-audio-3 pinned at `4007b6f2987bcb760626c2b4ae3e3541753984e9`):

- `torchaudio.load` returns `(tensor, rate)` but the model's conditioning input unpacks `(rate, audio)`; the adapter passes the rate, then frames x channels float32 NumPy.
- `from_pretrained` accepts registered model names only and resolves over the Hub. For offline use the worker calls `load_diffusion_cond` with a local T5Gemma `model_path`,
  because the base config names the gated post-trained repository.
- `generate` takes `seed` (via `torch.manual_seed`), `sampler_type`, and a per-step `callback(info['i'])` through `**sampler_kwargs`; it returns `[batch, channels, frames]`, clamped float32.
- On this host flash attention is unavailable, and inductor compilation needs `TORCHINDUCTOR_COMPILE_THREADS=1` because shared-memory semaphores are read-only (set in `inference/serve.sh`).

## Open items

1. GPU unavailable (CPU observation above does not close these): cold/warm latency, peak VRAM, the audible quality of dry, sustained and musical takes are all **OPEN**.
2. Post-trained model access needs an account that accepted the terms and a token; its state is unknown to us.
3. Whether the owner qualifies under the Community License and accepts Gemma terms is an owner attestation.
4. The small-model parameter count differs between the card (0.6B) and README (433M).
