"""Explicit CPU benchmark. Run with the inference venv and HF_HOME set."""

import argparse
import json
import sys
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "tests/sources")]

from fixtures.corpus import baseline, build, queries, score

from tide.common import SAMPLE_RATE
from tide.store import read_native

MODEL = "laion/clap-htsat-unfused"
REVISION = "8fa0f1c6d0433df6e97c127f64b2a1d6c0dcda8a"


def fetch() -> None:
    """Print file sizes before the explicit, pinned, anonymous download."""
    hub = import_module("huggingface_hub")
    info = hub.model_info(MODEL, revision=REVISION, token=False, files_metadata=True)
    if info.sha != REVISION:
        raise ValueError("Unexpected CLAP revision")
    for item in info.siblings:
        print(f"{item.rfilename} {item.size} bytes", file=sys.stderr, flush=True)
    hub.snapshot_download(MODEL, revision=REVISION, token=False, max_workers=1)


def clap(project: Path, ids: dict[str, str]) -> list[list[str]]:
    """Rank by cosine similarity between the projected text and audio features."""
    torch = import_module("torch")
    transformers = import_module("transformers")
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
    cases = queries()
    names = list(ids)
    with torch.inference_mode():
        inputs = tokenizer(
            [q["text"] for q in cases], padding=True, return_tensors="pt"
        )
        text = model.get_text_features(**inputs).pooler_output
        embeddings = []
        for name in names:
            rate, audio = read_native(project, ids[name])
            if rate != SAMPLE_RATE:
                raise ValueError("Unexpected fixture rate")
            features = extractor(
                audio.mean(axis=1), sampling_rate=rate, return_tensors="pt"
            )
            embeddings.append(model.get_audio_features(**features).pooler_output)
        similarities = text @ torch.cat(embeddings).T
        if not torch.isfinite(similarities).all():
            raise ValueError("Non-finite CLAP scores")
        order = similarities.argsort(descending=True, stable=True).tolist()
    return [
        [names[i] for i in row if names[i] != q["example"]]
        for q, row in zip(cases, order, strict=True)
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--fetch",
        action="store_true",
        help="Only fetch pinned weights. Omit to evaluate offline.",
    )
    if parser.parse_args().fetch:
        fetch()
        return
    output = ROOT / "build/sources"
    output.mkdir(parents=True, exist_ok=True)
    table = {}
    with TemporaryDirectory(dir=output) as directory:
        full = Path(directory) / "full"
        ids = build(full, sparse=False)
        # Only metadata changes, so encode the masters once.
        embeddings = clap(full, ids)
        for project in (full, Path(directory) / "sparse"):
            if project != full and build(project, sparse=True) != ids:
                raise ValueError("Sparse corpus masters differ")
            rows = baseline(project, ids)
            rows["clap"] = embeddings
            table[project.name] = {
                name: score(results) for name, results in rows.items()
            }
    print(
        json.dumps(
            {"version": 1, "model": MODEL, "revision": REVISION, "table": table},
            sort_keys=True,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
