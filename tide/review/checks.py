"""Report bank measurements, decoded replay proof and engine evidence."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

from tide.common import TideError
from tide.common.constants import SAMPLE_RATE
from tide.common.hashing import canonical_json, sha256_file
from tide.review import measure
from tide.review.diagnostics import write_diagnostics
from tide.review.engine import check_engine
from tide.review.proof import SPEC, prove_duck
from tide.review.wavio import read_pcm16

Doc = dict[str, Any]
_WARNING_CODES = {"PEAK_HEADROOM", "DC_OFFSET_WARNING"}


def _issue(
    code: str,
    file: Path,
    message: str,
    value: object,
    threshold: object,
    unit: str = "document",
    frames: int = 0,
) -> Doc:
    return {
        "code": code,
        "file": str(file),
        "message": message,
        "value": value,
        "threshold": threshold,
        "unit": unit,
        "range": [0, frames],
    }


def _document(path: Path) -> Doc:
    data = json.loads(path.read_bytes())
    if not isinstance(data, dict):
        raise TypeError("expected a JSON object")
    return data


def _measure(path: Path, issues: list[Doc], expected: int | None = None) -> Doc:
    result: Doc = measure.measure_file(path, expected_frames=expected)
    issues.extend(result["issues"])
    return result


def _bank_audio(bank: Path, data: Doc, measurements: Doc, issues: list[Doc]) -> None:
    assets: Doc = {}
    loops: Doc = {}
    measurements.update(assets=assets, loops=loops)
    for key, asset in data["assets"].items():
        path = bank.parent / asset["path"]
        frames = asset["frames"]
        if type(frames) is not int or frames < 1:
            issues.append(
                _issue(
                    "INVALID_DOCUMENT",
                    bank,
                    f"Invalid length for {key}",
                    frames,
                    ">0",
                    "frames",
                )
            )
            frames = None
        result = _measure(path, issues, frames)
        assets[key] = result
        if result["frames"] is None:
            continue
        actual = sha256_file(path)
        result["sha256"] = actual
        if actual != key or actual != asset.get("sha256"):
            issues.append(
                _issue(
                    "ASSET_HASH",
                    path,
                    "File hash must equal asset key and sha256",
                    actual,
                    {"key": key, "sha256": asset.get("sha256")},
                    "SHA-256",
                    result["frames"],
                )
            )
    for name, cue in data.get("cues", {}).items():
        if "loop" not in cue:
            continue
        loop = cue["loop"]
        source = assets.get(cue.get("asset_id"))
        path = Path(source["file"]) if source else bank
        try:
            if (
                not source
                or not isinstance(loop, list)
                or len(loop) != 2
                or not all(type(v) is int for v in loop)
            ):
                raise TypeError("expected asset and two frame indices")
            seam: Doc = measure.loop_seam(read_pcm16(path).samples, (loop[0], loop[1]))
        except (TypeError, ValueError, TideError) as exc:
            issues.append(
                _issue(
                    "BAD_LOOP",
                    path,
                    f"{name}: {exc}",
                    loop,
                    "valid loop within asset",
                    "frames",
                )
            )
            continue
        loops[name] = seam
        issues.extend(dict(issue, file=str(path), cue=name) for issue in seam["issues"])


def _review_audio(
    review: Path, data: Doc, measurements: Doc, issues: list[Doc]
) -> None:
    frames = data["frames"]
    profiles = data["profiles"]
    if (
        type(frames) is not int
        or frames < 1
        or data.get("sample_rate") != SAMPLE_RATE
        or not isinstance(data.get("target"), str)
    ):
        raise ValueError("invalid review timing or target")
    files: Doc = {}
    sums: Doc = {}
    measurements.update(review=files, layer_sums=sums)
    for name in ("A", "B"):
        if name not in profiles:
            raise ValueError(f"missing profile {name}")
    headers: Doc = {}
    for name, profile in profiles.items():
        layers = profile["layers"]
        if not isinstance(layers, dict) or not layers:
            raise ValueError(f"missing layers for {name}")
        refs = [profile["mix"], *layers.values()]
        for ref in refs:
            if ref in files:
                continue
            result = _measure(review.parent / ref, issues)
            files[ref] = result
            if result["frames"] is not None:
                headers[ref] = result
        if all(
            ref in headers
            and headers[ref]["frames"] == frames
            and headers[ref]["measurements"]["format"]["valid"]
            for ref in refs
        ):
            mix, *tracks = [read_pcm16(review.parent / ref).samples for ref in refs]
            total: Doc = measure.layer_sum_error(mix, tracks)
            sums[name] = total
            issues.extend(
                dict(issue, file=refs[0], profile=name) for issue in total["issues"]
            )
    alignment: Doc = measure.alignment(headers, frames)
    measurements["alignment"] = alignment
    issues.extend(alignment["issues"])


def _proof(
    bank: Path, bank_data: Doc, review: Path | None, data: Doc
) -> Doc | str | None:
    scenes = bank_data.get("scenes", {})
    if not isinstance(scenes, dict):
        scenes = {}
    target = data.get("target")
    if (
        "replay" not in scenes
        and target not in ("scene:replay", "replay")
        and bank_data.get("target") != "scene:replay"
    ):
        if review is None or str(target).startswith("scene:"):
            return None
        return "not applicable"
    if review is None:
        issue = _issue(
            "EVIDENCE_MISSING", bank, "Replay requires a review", None, "review.json"
        )
        return {"passed": False, "issues": [issue]}
    scene = scenes.get("replay", {})
    reference = (
        scene.get("trace", "traces/replay.json") if isinstance(scene, dict) else None
    )
    trace = bank.parent / reference if isinstance(reference, str) else None
    proof = prove_duck(review, trace=trace, bank=bank)
    for item in proof["issues"]:
        item.update(
            file=item["files"][0],
            message=f"Replay proof failed: {item['id']}",
            value=item["observed"],
            threshold=item["expected"],
        )
    # The PCM proof checks WAV headers independently of the manifest duration.
    if data.get("frames") != SPEC.frames:
        proof["issues"].append(
            _issue(
                "CHECK_FAILED",
                review,
                "Replay duration differs from fixed proof",
                data.get("frames"),
                SPEC.frames,
                "frames",
                SPEC.frames,
            )
        )
    if proof["evidence"].get("comparison") == "unavailable":
        proof["issues"].append(
            _issue(
                "EVIDENCE_MISSING",
                review,
                "Missing replay comparison",
                None,
                data.get("metrics", "comparison.json"),
            )
        )
    proof["passed"] = not proof["issues"]
    return proof


def _notes(review: Path | None) -> Doc:
    kinds: Counter[str] = Counter()
    if review:
        path = review.parent / "notes.json"
        try:
            notes = _document(path)["notes"]
            kinds.update(
                note["kind"]
                for note in notes
                if note["kind"] in ("listener", "critique")
            )
        except FileNotFoundError:
            pass
        except (OSError, ValueError, KeyError, TypeError):
            return {"count": 0, "kinds": {}, "status": "unreadable"}
    return {"count": kinds.total(), "kinds": dict(kinds)}


def run_checks(
    bank: Path,
    out: Path,
    *,
    review: Path | None,
    engine: Path | None,
    game_bank: Path | None = None,
) -> Doc:
    """Report headroom and DC warnings separately from check failures."""
    issues: list[Doc] = []
    measurements: Doc = {}
    generated: Doc = {"bank_sha256": None, "review": str(review) if review else None}
    bank_data: Doc = {}
    data: Doc = {}
    diagnostics = None
    try:
        generated["bank_sha256"] = sha256_file(bank)
        bank_data = _document(bank)
        if not isinstance(bank_data.get("scenes", {}), dict):
            raise TypeError("expected a scene map")
        _bank_audio(bank, bank_data, measurements, issues)
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        issues.append(
            _issue("INVALID_DOCUMENT", bank, "Cannot check bank", str(exc), "bank.v1")
        )
    if review:
        try:
            data = _document(review)
            _review_audio(review, data, measurements, issues)
        except (
            OSError,
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            TideError,
        ) as exc:
            issues.append(
                _issue(
                    "INVALID_DOCUMENT",
                    review,
                    "Cannot check review",
                    str(exc),
                    "trace.v1",
                )
            )
        try:
            diagnostics = str(write_diagnostics(review).resolve())
        except (TideError, OSError, ValueError, TypeError) as exc:
            issues.append(
                _issue(
                    "DIAGNOSTICS_FAILED",
                    review,
                    "Cannot generate diagnostics",
                    str(exc),
                    "aligned review audio",
                )
            )
    proof = _proof(bank, bank_data, review, data)
    checked = check_engine(engine, game_bank)
    issues.extend(checked.get("issues", []))
    warnings = [i for i in issues if i["code"] in _WARNING_CODES]
    issues = [i for i in issues if i["code"] not in _WARNING_CODES]
    report: Doc = {
        "version": 1,
        "generated_for": generated,
        "measurements": measurements,
        "engine": checked,
        "issues": issues,
        "warnings": warnings,
        "open": [checked["reason"]] if checked["status"] == "OPEN" else [],
        "listening_notes": _notes(review),
    }
    if proof is not None:
        report["proof"] = proof
        if isinstance(proof, dict):
            issues.extend(proof["issues"])
    report["passed"] = not issues
    path = out.resolve() / "check/report.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(canonical_json(report) + "\n", encoding="utf-8")
    return {
        "passed": not issues,
        "report": str(path),
        "diagnostics": diagnostics,
        "issues": issues,
    }
