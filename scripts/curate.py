"""Build a small, rights-cleared release bundle from runner evidence."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path, PurePosixPath
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.evidence.hashes import verify_tree
from scripts.report import (
    SIZE_WARNING_BYTES,
    artifact_path,
    clearance_for_target,
    find_review_bank,
    load_evidence,
    render_report,
    suppression_records,
    write_report,
)
from tide.common import TideError, sha256_file
from tide.release import verify_export

Doc = dict[str, Any]
ROOT = Path(__file__).resolve().parents[1]


class CurateError(Exception):
    """An evidence artifact cannot safely be included in the release bundle."""


def _write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _step_artifacts(row: Doc) -> list[str]:
    return [path for path in row.get("artifacts", []) if isinstance(path, str)]


def _copy_listed(
    evidence_root: Path,
    listed: set[str],
    relative: str,
    destination: Path,
) -> None:
    if relative not in listed:
        raise CurateError(f"required file is not listed in evidence: {relative}")
    source = artifact_path(evidence_root, relative)
    if not source.is_file():
        raise CurateError(f"required listed file is missing: {relative}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, destination)


def _clear_output(output: Path) -> None:
    output.mkdir(parents=True, exist_ok=True)
    for path in output.iterdir():
        if path.name == "README.md" and path.is_file() and not path.is_symlink():
            continue
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        else:
            path.unlink()


def _find_row(evidence: Doc, step_id: str) -> Doc | None:
    return next((row for row in evidence["steps"] if row.get("id") == step_id), None)


def _listed_bank(
    evidence: Doc, evidence_root: Path, target: str
) -> tuple[Doc, str, Doc]:
    match = find_review_bank(evidence, target)
    if match is None:
        raise CurateError(f"no deliverable bank is listed for render target {target}")
    row, bank_relative = match
    bank_path = artifact_path(evidence_root, bank_relative)
    if not bank_path.is_file():
        raise CurateError(f"required listed bank is missing: {bank_relative}")
    document = json.loads(bank_path.read_text(encoding="utf-8"))
    if not isinstance(document, dict):
        raise CurateError(f"invalid bank document: {bank_relative}")
    return row, bank_relative, document


def _asset_destinations(target: str, bank: Doc, asset_id: str) -> list[str]:
    kind, _, object_id = target.partition(":")
    if kind == "cue":
        return [f"{object_id}.wav"]
    if kind == "event":
        event = bank.get("events", {}).get(object_id, {})
        cue_ids = [take.get("cue_id") for take in event.get("takes", [])]
        cue_ids.extend(
            event.get(key)
            for key in ("start_cue_id", "release_cue_id")
            if event.get(key)
        )
        names = sorted(
            cue_id
            for cue_id in set(cue_ids)
            if bank.get("cues", {}).get(cue_id, {}).get("asset_id") == asset_id
        )
        return [f"footstep/{cue_id}.wav" for cue_id in names] or [
            f"footstep/{asset_id}.wav"
        ]
    if kind == "scene":
        return [f"scenes/{object_id}/{asset_id}.wav"]
    if kind == "score":
        return [f"scores/{object_id}/{asset_id}.wav"]
    raise CurateError(f"unsupported render target: {target}")


def _curate_render_step(
    row: Doc, evidence: Doc, evidence_root: Path, output: Path
) -> None:
    target = row.get("target")
    if not isinstance(target, str):
        return
    result = clearance_for_target(evidence, evidence_root, target)
    if result.clearance is None:
        return
    clearance = result.clearance
    if not clearance.cleared:
        return
    bank_row, bank_relative, bank = _listed_bank(evidence, evidence_root, target)
    bank_folder = PurePosixPath(bank_relative).parent
    listed = set(_step_artifacts(bank_row))
    for asset_id in clearance.asset_ids:
        asset = bank.get("assets", {}).get(asset_id)
        if not isinstance(asset, dict) or not isinstance(asset.get("path"), str):
            raise CurateError(
                f"render target {target} references missing asset {asset_id}"
            )
        asset_relative = (bank_folder / PurePosixPath(asset["path"])).as_posix()
        destinations = _asset_destinations(target, bank, asset_id)
        for relative_destination in destinations:
            _copy_listed(
                evidence_root,
                listed,
                asset_relative,
                output / relative_destination,
            )


def _export_row(evidence: Doc, use: str) -> Doc:
    row = _find_row(evidence, f"export_{use}")
    if (
        row is None
        or row.get("deliverable") is not True
        or row.get("status") != "verified"
    ):
        raise CurateError(f"verified {use} export is not available in evidence")
    return row


def _curate_export(evidence: Doc, evidence_root: Path, output: Path, use: str) -> None:
    row = _export_row(evidence, use)
    artifacts = _step_artifacts(row)
    bank_relative = next(
        (
            path
            for path in artifacts
            if PurePosixPath(path).name == "bank.json"
            and PurePosixPath(path).parent.name == use
        ),
        None,
    )
    if bank_relative is None:
        raise CurateError(f"{use} export bank.json is not listed in evidence")
    source_bank = artifact_path(evidence_root, bank_relative)
    if not source_bank.is_file():
        raise CurateError(f"required listed export bank is missing: {bank_relative}")
    for name in ("rights.json", "provenance.json"):
        relative = (PurePosixPath(bank_relative).parent / name).as_posix()
        if relative not in artifacts:
            raise CurateError(f"required {use} export file is not listed: {relative}")
        if not artifact_path(evidence_root, relative).is_file():
            raise CurateError(f"required listed export file is missing: {relative}")

    verification = verify_export(source_bank, use)
    if verification.get("valid") is not True:
        raise CurateError(f"{use} export verification failed: {verification}")

    source = source_bank.parent
    destination = output / "exports" / use
    shutil.copytree(source, destination)
    copied = verify_export(destination / "bank.json", use)
    if copied.get("valid") is not True:
        raise CurateError(f"copied {use} export verification failed: {copied}")


def _review_page(
    evidence: Doc, evidence_root: Path
) -> tuple[Doc | None, str | None, Doc | None, set[str], list[str]]:
    row = _find_row(evidence, "audition")
    if row is None or row.get("deliverable") is not True:
        return None, None, None, set(), ["no deliverable audition step"]
    artifacts = set(_step_artifacts(row))
    review_relative = next(
        (path for path in artifacts if PurePosixPath(path).name == "review.json"),
        None,
    )
    if review_relative is None:
        return row, None, None, artifacts, ["review.json is not listed in evidence"]
    review_path = artifact_path(evidence_root, review_relative)
    if not review_path.is_file():
        return (
            row,
            review_relative,
            None,
            artifacts,
            [f"missing review.json: {review_relative}"],
        )
    try:
        review = json.loads(review_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return row, review_relative, None, artifacts, [f"invalid review.json: {exc}"]
    if not isinstance(review, dict):
        return row, review_relative, None, artifacts, ["review.json is not an object"]
    missing = []
    if review.get("target") != row.get("target"):
        missing.append("review.json target does not match its evidence step")

    page_root = PurePosixPath(review_relative).parent
    expected = {review_relative}
    metrics = review.get("metrics", "comparison.json")
    if not isinstance(metrics, str) or not metrics:
        missing.append("review.json has no comparison.json path")
    else:
        expected.add((page_root / PurePosixPath(metrics)).as_posix())

    profiles = review.get("profiles")
    if not isinstance(profiles, dict):
        missing.append("review.json has no profiles object")
    else:
        for profile in ("A", "B"):
            profile_data = profiles.get(profile)
            if not isinstance(profile_data, dict):
                missing.append(f"profile {profile} is missing")
                continue
            referenced: list[str] = []
            if isinstance(profile_data.get("mix"), str):
                referenced.append(profile_data["mix"])
            else:
                missing.append(f"profile {profile} has no mix WAV")
            layers = profile_data.get("layers")
            if not isinstance(layers, dict) or not layers:
                missing.append(f"profile {profile} has no layer WAVs")
            else:
                referenced.extend(
                    value for value in layers.values() if isinstance(value, str)
                )
                if any(not isinstance(value, str) for value in layers.values()):
                    missing.append(f"profile {profile} has an invalid layer path")
            for relative in referenced:
                path = PurePosixPath(relative)
                if path.suffix.lower() != ".wav" or not path.parts:
                    missing.append(
                        f"profile {profile} contains an invalid WAV path: {relative}"
                    )
                    continue
                expected.add((page_root / path).as_posix())

    listed_page = {
        path
        for path in artifacts
        if PurePosixPath(path).is_relative_to(page_root)
        and PurePosixPath(path).name != "notes.json"
    }
    for relative in sorted(expected - artifacts):
        missing.append(f"not listed in evidence: {relative}")
    for relative in sorted(listed_page):
        if not artifact_path(evidence_root, relative).is_file():
            missing.append(f"missing listed page asset: {relative}")
    for relative in sorted(expected & artifacts):
        if not artifact_path(evidence_root, relative).is_file():
            missing.append(f"missing listed page asset: {relative}")
    return row, review_relative, review, artifacts, sorted(set(missing))


def _copy_review_page(
    evidence: Doc,
    evidence_root: Path,
    output: Path,
    suppressions: list[Doc],
) -> None:
    row, review_relative, review, artifacts, incomplete = _review_page(
        evidence, evidence_root
    )
    if row is None or review_relative is None or review is None:
        if row is not None:
            suppressions.append(
                {
                    "target": row.get("target"),
                    "step": "audition",
                    "artifacts": sorted(artifacts),
                    "blocking_asset_ids": [],
                    "reasons": ["review page omitted: " + "; ".join(incomplete)],
                }
            )
        return

    target = row.get("target")
    clearance_result = clearance_for_target(evidence, evidence_root, target)
    clearance = clearance_result.clearance
    if clearance is None or not clearance.cleared:
        return

    if incomplete:
        page_root = PurePosixPath(review_relative).parent
        page_files = sorted(
            path for path in artifacts if PurePosixPath(path).is_relative_to(page_root)
        )
        suppressions.append(
            {
                "target": target,
                "step": "audition",
                "artifacts": page_files,
                "blocking_asset_ids": [],
                "reasons": ["review page omitted: " + "; ".join(incomplete)],
            }
        )
        if review.get("target") == target:
            _copy_available_mixes(row, review_relative, review, evidence_root, output)
        return

    page_root = PurePosixPath(review_relative).parent
    for relative in sorted(artifacts):
        path = PurePosixPath(relative)
        if not path.is_relative_to(page_root) or path.name == "notes.json":
            continue
        source = artifact_path(evidence_root, relative)
        destination = output / "review" / path.relative_to(page_root)
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
    _copy_available_mixes(row, review_relative, review, evidence_root, output)


def _copy_available_mixes(
    row: Doc,
    review_relative: str,
    review: Doc,
    evidence_root: Path,
    output: Path,
) -> None:
    # The caller has already checked clearance for this review target.
    page_root = PurePosixPath(review_relative).parent
    artifacts = set(_step_artifacts(row))
    profiles = review.get("profiles", {})
    mixes: list[tuple[Path, str]] = []
    for profile, destination_name in (("A", "A.mix.wav"), ("B", "B.mix.wav")):
        profile_data = profiles.get(profile, {})
        mix = profile_data.get("mix") if isinstance(profile_data, dict) else None
        if not isinstance(mix, str):
            continue
        source_relative = (page_root / PurePosixPath(mix)).as_posix()
        if source_relative not in artifacts:
            continue
        source = artifact_path(evidence_root, source_relative)
        if not source.is_file():
            return
        mixes.append((source, destination_name))
    if len(mixes) != 2:
        return
    for source, destination_name in mixes:
        shutil.copy2(source, output / destination_name)


def _curate_diagnostics(evidence: Doc, evidence_root: Path, output: Path) -> None:
    for row in evidence["steps"]:
        if row.get("deliverable") is not True:
            continue
        target = row.get("target")
        candidates = [
            relative
            for relative in _step_artifacts(row)
            if PurePosixPath(relative).suffix.lower() in {".json", ".png"}
            and (
                "diagnostic" in relative.lower()
                or "diagnostic" in PurePosixPath(relative).name.lower()
                or (
                    row.get("id") == "check"
                    and PurePosixPath(relative).name != "report.json"
                )
            )
        ]
        if not candidates:
            continue
        clearance = clearance_for_target(evidence, evidence_root, target).clearance
        if clearance is None or not clearance.cleared:
            continue
        for relative in candidates:
            destination = (
                output
                / "diagnostics"
                / str(row.get("id"))
                / PurePosixPath(relative).name
            )
            _copy_listed(
                evidence_root, set(_step_artifacts(row)), relative, destination
            )


def _tree_files(root: Path) -> list[Path]:
    return sorted(
        (path for path in root.rglob("*") if path.is_file()),
        key=lambda path: path.relative_to(root).as_posix(),
    )


def _file_manifest(root: Path) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): sha256_file(path)
        for path in _tree_files(root)
        if path.name != "MANIFEST.json"
    }


def _verify_payload(root: Path, manifest: Doc) -> None:
    """Verify payload before writing its self-excluded manifest in the output root."""
    with tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        prefix=".curate-manifest-",
        suffix=".json",
        dir=root.parent,
        delete=False,
    ) as temporary:
        temporary.write(
            json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        )
        temporary_path = Path(temporary.name)
    try:
        result = verify_tree(root, temporary_path)
        if result.get("status") != "verified":
            raise CurateError(f"curated file manifest verification failed: {result}")
    finally:
        temporary_path.unlink(missing_ok=True)


def _write_manifest(output: Path) -> Doc:
    manifest = {"version": 1, "files": _file_manifest(output)}
    _verify_payload(output, manifest)
    _write_json(output / "MANIFEST.json", manifest)
    return manifest


def _update_report(
    evidence: Doc,
    evidence_root: Path,
    output: Path,
    project_root: Path,
    suppressions: list[Doc],
) -> int:
    report_path = project_root / "docs" / "report.md"
    size = 0
    for _ in range(4):
        body = render_report(
            evidence,
            evidence_root,
            suppressions=suppressions,
            curation_size_bytes=size,
        )
        write_report(report_path, body)
        shutil.copy2(report_path, output / "report.md")
        files = _file_manifest(output)
        manifest = {"version": 1, "files": files}
        manifest_bytes = len(
            (
                json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True)
                + "\n"
            ).encode("utf-8")
        )
        actual = (
            sum(path.stat().st_size for path in _tree_files(output)) + manifest_bytes
        )
        if actual == size:
            break
        size = actual
    return actual


def curate(evidence_path: Path, output: Path) -> Doc:
    """Curate verified exports and individually cleared review deliverables."""
    evidence_path = evidence_path.resolve()
    evidence_root = evidence_path.parent
    evidence = load_evidence(evidence_path)
    output = output.resolve()
    _clear_output(output)

    readme = output / "README.md"
    if not readme.is_file():
        shutil.copy2(ROOT / "deliverables" / "README.md", readme)

    suppressions = suppression_records(evidence, evidence_root)

    for use in ("game", "pack"):
        _curate_export(evidence, evidence_root, output, use)

    for row in evidence["steps"]:
        artifacts = _step_artifacts(row)
        is_bank_render = any(
            PurePosixPath(path).suffix.lower() == ".wav"
            and "bank" in PurePosixPath(path).parts
            and "audio" in PurePosixPath(path).parts
            and "exports" not in PurePosixPath(path).parts
            for path in artifacts
        )
        if row.get("deliverable") is True and (
            row.get("id") in {"build_cue", "build_family", "build_scene"}
            or is_bank_render
        ):
            _curate_render_step(row, evidence, evidence_root, output)

    _copy_review_page(evidence, evidence_root, output, suppressions)
    _curate_diagnostics(evidence, evidence_root, output)

    _write_json(
        output / "SUPPRESSED.json",
        {
            "version": 1,
            "suppressed": sorted(
                suppressions,
                key=lambda row: (
                    str(row.get("target")),
                    str(row.get("step")),
                    row.get("reasons", [""])[0],
                ),
            ),
        },
    )

    project_root = evidence_path.parent.parent.parent
    total_bytes = _update_report(
        evidence, evidence_root, output, project_root, suppressions
    )
    manifest = _write_manifest(output)
    actual_size = sum(path.stat().st_size for path in _tree_files(output))
    if actual_size != total_bytes:
        (output / "MANIFEST.json").unlink()
        total_bytes = _update_report(
            evidence, evidence_root, output, project_root, suppressions
        )
        manifest = _write_manifest(output)
        actual_size = sum(path.stat().st_size for path in _tree_files(output))
    return {
        "version": 1,
        "files": len(manifest["files"]),
        "size_bytes": actual_size,
        "warning": actual_size > SIZE_WARNING_BYTES,
        "suppressed": len(suppressions),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        result = curate(args.evidence, args.out)
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        json.JSONDecodeError,
        TideError,
        CurateError,
    ) as exc:
        print(f"curate: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
