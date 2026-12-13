"""Write rights-filtered, self-consistent bank trees for one intended use."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from tide.common import TideError, sha256_file
from tide.release.bankio import read_bank, read_traces, verify_audio_files, write_json
from tide.release.closure import USES, decide_assets
from tide.release.projection import Projection, project
from tide.release.provenance import build_provenance

Doc = dict[str, Any]


def export_bank(bank: Path, out: Path, use: str) -> Doc:
    """Export a review bank for ``use`` to a fresh ``out/exports/<use>/`` tree."""
    bank_path = Path(bank)
    if use not in USES:
        raise TideError(
            "INVALID_INPUT",
            f"{bank_path}#/use",
            f"Unknown use {use!r}",
            "Choose game or pack.",
        )

    review_bank = read_bank(bank_path)
    traces = read_traces(bank_path, review_bank)
    verify_audio_files(bank_path, review_bank)
    source_bank_sha256 = sha256_file(bank_path)
    decisions = decide_assets(review_bank, use)
    projection = project(review_bank, traces, decisions, use)

    export_root = Path(out).resolve() / "exports" / use
    if export_root.exists():
        shutil.rmtree(export_root)

    report_path = export_root / "rights.json"
    if not projection.included:
        report = _rights_report(projection, use, source_bank_sha256, None)
        write_json(report_path, report)
        raise TideError(
            "RIGHTS_BLOCKED",
            str(report_path),
            f"No assets survived rights review (included 0, excluded {len(projection.excluded)}).",
            "Review rights in the excluded rows",
        )

    for asset in projection.bank["assets"].values():
        source = bank_path.parent / asset["path"]
        destination = export_root / asset["path"]
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)

    for scene_id, scene in projection.bank["scenes"].items():
        source = bank_path.parent / review_bank["scenes"][scene_id]["trace"]
        destination = export_root / scene["trace"]
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)

    write_json(export_root / "provenance.json", build_provenance(projection.bank))
    bank_sha256 = write_json(export_root / "bank.json", projection.bank)
    report = _rights_report(projection, use, source_bank_sha256, bank_sha256)
    write_json(report_path, report)

    bank_output = (export_root / "bank.json").resolve()
    return {
        "bank": str(bank_output),
        "report": str(report_path.resolve()),
        "included": len(projection.included),
        "excluded": len(projection.excluded),
        "affected_events": list(projection.affected_events),
    }


def _rights_report(
    projection: Projection, use: str, source_bank_sha256: str, bank_sha256: str | None
) -> Doc:
    """Build the deterministic report from a completed projection."""
    return {
        "version": 1,
        "use": use,
        "bank_sha256": bank_sha256,
        "source_bank_sha256": source_bank_sha256,
        "included": list(projection.included),
        "excluded": list(projection.excluded),
        "affected_events": list(projection.affected_events),
        "attributions": _attributions(projection.bank),
        "incomplete_scenes": list(projection.incomplete_scenes),
    }


def _attributions(bank: Doc) -> list[str]:
    """Return sorted unique attributions in included assets and kept sources."""
    values: set[str] = set()
    contributions = [
        contribution
        for asset in bank["assets"].values()
        for contribution in asset.get("lineage", [])
    ]
    contributions.extend(
        source.get("provenance", {}) for source in bank["sources"].values()
    )
    for contribution in contributions:
        rights = contribution.get("rights") or {}
        attribution = rights.get("attribution")
        if isinstance(attribution, str) and attribution.strip():
            values.add(attribution)
    return sorted(values)
