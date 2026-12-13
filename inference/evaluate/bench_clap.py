"""Offline CPU CLAP cosine scores for generated native masters."""

from importlib import import_module
from math import gcd
from pathlib import Path
from typing import Any

import numpy as np
from scipy.signal import resample_poly

from tide.store import read_native

MODEL = "laion/clap-htsat-unfused"
REVISION = "8fa0f1c6d0433df6e97c127f64b2a1d6c0dcda8a"
_SCORABLE = {"measured", "incomplete_sampling"}


def score_batches(batches: list[tuple[Path, dict[str, Any]]]) -> None:
    """Score playable, non-silent takes against the input prompt and a common reference."""
    torch = import_module("torch")
    transformers = import_module("transformers")
    torch.set_num_threads(2)
    snapshot = import_module("huggingface_hub").snapshot_download(
        MODEL, revision=REVISION, token=False, local_files_only=True
    )
    model = (
        transformers.ClapModel.from_pretrained(snapshot, local_files_only=True)
        .cpu()
        .eval()
    )
    tokenizer = transformers.AutoTokenizer.from_pretrained(
        snapshot, local_files_only=True
    )
    extractor = transformers.AutoFeatureExtractor.from_pretrained(
        snapshot, local_files_only=True
    )
    prompts = list(
        dict.fromkeys(
            row[key]
            for _, results in batches
            for row in results["takes"]
            if row["status"] in _SCORABLE
            for key in ("prompt", "reference_prompt")
        )
    )
    if not prompts:
        return
    clap_rate = extractor.sampling_rate
    window_s = extractor.max_length_s
    with torch.inference_mode():
        text_features = model.get_text_features(
            **tokenizer(prompts, padding=True, return_tensors="pt")
        ).pooler_output
        text_vectors = dict(zip(prompts, text_features, strict=True))
        audio_vectors = {}
        for root, results in batches:
            results["clap"] = {
                "model": MODEL,
                "revision": REVISION,
                "device": "cpu",
                "window_s": window_s,
                "sample_rate": clap_rate,
                "torch": torch.__version__,
                "transformers": transformers.__version__,
            }
            for row in results["takes"]:
                if row["status"] not in _SCORABLE:
                    continue
                source = row["source_id"]
                if source not in audio_vectors:
                    rate, audio = read_native(root, source)
                    mono = np.mean(audio[: int(window_s * rate)], axis=1)
                    divisor = gcd(clap_rate, rate)
                    resampled = resample_poly(
                        mono, clap_rate // divisor, rate // divisor
                    )
                    features = extractor(
                        resampled[: int(window_s * clap_rate)],
                        sampling_rate=clap_rate,
                        return_tensors="pt",
                    )
                    audio_vectors[source] = model.get_audio_features(
                        **features
                    ).pooler_output[0]
                for prompt, column in (
                    ("prompt", "clap_prompt_cosine"),
                    ("reference_prompt", "clap_reference_cosine"),
                ):
                    cosine = torch.nn.functional.cosine_similarity(
                        audio_vectors[source], text_vectors[row[prompt]], dim=0
                    )
                    if not torch.isfinite(cosine):
                        raise ValueError(f"Nonfinite CLAP score for {row['id']}")
                    row[column] = float(cosine.clamp(-1, 1))
                print(f"{row['id']}: CLAP {row['clap_prompt_cosine']:.3f}", flush=True)
