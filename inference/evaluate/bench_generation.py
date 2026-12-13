"""Run or score an offline Stable Audio generation benchmark."""

import argparse
import csv
import json
import os
import sys
from dataclasses import asdict
from pathlib import Path
from time import perf_counter
from typing import Any

from tide_inference.backend import GenerationSpec
from tide_inference.catalog import PRECISIONS, catalog
from tide_inference.rights import load_attestation, model_contribution
from tide_inference.sa3_backend import StableAudio3Backend

from tide.common import TideError
from tide.store import ingest_audio, read_native
from tide.worker.probe import device_probe

from .bench_config import Matrix, Take, load_matrix
from .bench_metrics import measure_audio

Doc = dict[str, Any]


def write_results(output: Path, results: Doc) -> None:
    """Save take rows for analysis and keep run metadata in JSON."""
    rows = results["takes"]
    fields = list(dict.fromkeys(key for row in rows for key in row))
    json_path = output / "results.json"
    csv_path = output / "results.csv"
    json_tmp = output / "results.json.tmp"
    csv_tmp = output / "results.csv.tmp"
    with csv_tmp.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n")
        if fields:
            writer.writeheader()
            writer.writerows(rows)
    json_tmp.write_text(
        json.dumps(results, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )
    csv_tmp.replace(csv_path)
    json_tmp.replace(json_path)


def _take(
    backend: StableAudio3Backend,
    take: Take,
    output: Path,
    parent: str | None,
    attestation: Doc | None,
    tools: dict[str, str],
    row: Doc,
) -> None:
    """Measure one generation and publish its playable native master when valid."""
    settings: Doc = {
        "steps": take.steps,
        "cfg_scale": take.cfg,
        "sampler": take.sampler,
    }
    if parent:
        settings["init_noise_level"] = take.init_noise_level
    rate, audio = read_native(output, parent) if parent else (None, None)
    spec = GenerationSpec(
        take.prompt.kind,
        take.prompt.text,
        take.seed,
        take.duration_s,
        settings,
        rate,
        audio,
    )
    sampler_steps = 0

    def progress(_: float, stage: str) -> None:
        nonlocal sampler_steps
        if stage == "sample":
            sampler_steps += 1

    start = perf_counter()
    generated = backend.generate(spec, progress, lambda: False)
    wall_s = perf_counter() - start
    if generated.rate != 44100:
        raise ValueError(f"Expected 44100 Hz, got {generated.rate}")
    frames = len(generated.audio)
    actual_duration = frames / generated.rate
    row.update(
        warm=generated.warm,
        wall_s=wall_s,
        inference_s=generated.inference_s,
        real_time_factor=wall_s / actual_duration if frames else None,
        peak_allocated_mib=generated.peak_vram_mb,
        peak_reserved_mib=generated.settings.get("peak_vram_reserved_mb"),
        sample_rate=generated.rate,
        frames=frames,
        actual_duration_s=actual_duration,
        conditioning_source_id=parent,
        sampler_steps_observed=sampler_steps,
    )
    metrics = measure_audio(generated.audio, generated.rate)
    row.update(metrics)
    if metrics["nan_samples"] or metrics["infinite_samples"]:
        row["status"] = "nonfinite_audio"
        return
    parents = [parent] if parent else []
    provenance = model_contribution(
        catalog()[backend.model_id],
        spec,
        {
            **generated.settings,
            "device": backend.device,
            "sampler_steps_observed": sampler_steps,
        },
        tools,
        parents,
        attestation,
    )
    source = ingest_audio(
        output,
        generated.rate,
        generated.audio,
        {
            "tags": ["benchmark", take.prompt.kind],
            "pitch_hz": None,
            "parents": parents,
            "provenance": provenance,
        },
    )
    source_id = source["source_id"]
    status = "silent" if metrics["silent"] else "measured"
    if sampler_steps != take.steps:
        status = "incomplete_sampling"
    row.update(
        status=status,
        source_id=source_id,
        wav=f"sources/{source_id}.wav",
        sidecar=f"sources/{source_id}.json",
    )


def generate(
    matrix: Matrix,
    precision: str,
    home: Path,
    output: Path,
    attestation_path: Path | None,
) -> int:
    """Measure all selected cases with one resident backend."""
    takes = [take for take in matrix.takes if take.precision == precision]
    if not takes:
        raise ValueError(f"No cases configured for {precision}")
    attestation = load_attestation(attestation_path)
    output.mkdir(parents=True, exist_ok=False)
    gpu = device_probe()
    entry = matrix.entry
    backend = StableAudio3Backend(
        entry.model_id,
        entry.revision,
        "cuda",
        str(home / "models"),
        precision=precision,
    )
    results: Doc = {
        "version": 1,
        "gpu": gpu,
        "precision": precision,
        "model": entry.model_id,
        "revision": entry.revision,
        "model_repo": entry.repo,
        "tools": backend.tool_versions(),
        "matrix": matrix.config,
        "status": "loading",
        "takes": [],
    }
    write_results(output, results)
    try:
        results["load_s"] = backend.load()
    except TideError as exc:
        results.update(status="load_failed", error=exc.message)
        write_results(output, results)
        print(exc.message, file=sys.stderr)
        return 1

    rows: dict[str, Doc] = {}
    results["status"] = "running"
    for take in takes:
        row = {
            **asdict(take),
            "id": take.id,
            "prompt": take.prompt.text,
            "kind": take.prompt.kind,
            "reference_prompt": take.prompt.reference,
            "technique_only": take.prompt.kind not in entry.kinds,
            "load_s": results["load_s"],
            "clap_prompt_cosine": None,
            "clap_reference_cosine": None,
        }
        parent = rows[f"{take.init_case}-{take.seed}"] if take.init_case else None
        try:
            if parent is not None and parent["status"] != "measured":
                row["status"] = "skipped_invalid_init"
            else:
                _take(
                    backend,
                    take,
                    output,
                    parent["source_id"] if parent else None,
                    attestation,
                    results["tools"],
                    row,
                )
        except (TideError, ValueError, RuntimeError) as exc:
            row.update(
                status="error",
                error=exc.message if isinstance(exc, TideError) else str(exc),
            )

        rows[take.id] = row
        results["takes"].append(row)
        write_results(output, results)
        print(f"{take.id}: {row['status']} {row.get('wall_s', 0):.2f} s", flush=True)
    results["status"] = "complete"
    write_results(output, results)
    return int(any(row["status"] == "error" for row in rows.values()))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    generation = commands.add_parser(
        "generate", help="generate one CUDA precision batch"
    )
    generation.add_argument(
        "--config", type=Path, default=Path(__file__).with_suffix(".json")
    )
    generation.add_argument("--precision", choices=PRECISIONS, required=True)
    generation.add_argument("--output", type=Path, required=True)
    generation.add_argument("--attestation", type=Path)
    scoring = commands.add_parser("score", help="score completed batches on CPU")
    scoring.add_argument("outputs", type=Path, nargs="+")
    args = parser.parse_args()
    if args.command == "generate":
        return generate(
            load_matrix(args.config),
            args.precision,
            Path(os.environ["TIDE_INFERENCE_HOME"]),
            args.output,
            args.attestation,
        )

    from .bench_clap import score_batches

    batches = [
        (output, json.loads((output / "results.json").read_text(encoding="utf-8")))
        for output in args.outputs
    ]
    if any(result["status"] != "complete" for _, result in batches):
        parser.error("Score completed generation batches only")
    score_batches(batches)
    for output, result in batches:
        write_results(output, result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
