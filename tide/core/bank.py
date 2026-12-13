"""Portable bank assembly, source ancestry and render provenance."""

from functools import lru_cache
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from tide import __version__
from tide.common import (
    CHANNELS,
    CODEC,
    SAMPLE_RATE,
    TideError,
    digest,
    read_wav,
    sha256_file,
    write_wav,
)
from tide.common.constants import BANK_VERSION
from tide.core.cache import RENDERER_REV
from tide.core.pins import conflict
from tide.core.ports import Doc, SourcePort
from tide.core.project import Project

FORMAT = {"sample_rate": SAMPLE_RATE, "channels": CHANNELS, "codec": CODEC}


def source_records(ids: list[str], sources: SourcePort) -> Doc:
    """Include all ancestors and reject cycles before publishing a bank."""
    records: Doc = {}
    visiting: set[str] = set()

    def visit(key: str) -> None:
        if key in visiting:
            raise TideError(
                "BAD_REFERENCE",
                f"sources/{key}.json#/parents",
                "Cyclic source lineage",
                "Correct the source parent chain.",
            )
        if key in records:
            return
        visiting.add(key)
        record = sources.record(key)
        for parent in record.get("parents", []):
            visit(parent)
        visiting.remove(key)
        records[key] = record

    for key in ids:
        visit(key)
    return records


def new_bank(project: Project, target: str, records: Doc) -> Doc:
    events = project.docs["event"]
    mix = project.doc("mix", "mix")
    profiles = {
        name: [rule for rule in rules if rule["trigger"] in events]
        for name, rules in mix["profiles"].items()
    }
    return dict(
        version=BANK_VERSION,
        project_id=next(iter(project.docs["palette"])),
        target=target,
        use="review",
        assets={},
        sources=records,
        cues={},
        events=events,
        scores={},
        mix=dict(mix, profiles=profiles),
        scenes={},
        **FORMAT,
    )


@lru_cache
def _tools() -> dict[str, str]:
    versions = {name: version(name) for name in ("numpy", "scipy")}
    try:
        versions["tide"] = version("tide")
    except PackageNotFoundError:
        versions["tide"] = __version__
    return versions


def _rights(origin: str, doc_hash: str, ids: list[str], records: Doc) -> Doc:
    rights: Doc = {
        "holder": "Tide Gate project authors",
        "license": "Original work, no third-party audio input",
        "evidence": [
            f"{origin} SHA-256 {doc_hash}",
        ],
        "attribution": "Tide Gate project authors",
        "game": "allow",
        "pack": "allow",
    }
    if not ids:
        rights["evidence"].append(
            "docs/authoring.md#rights (creator authorization for game and pack use)"
        )
    else:
        rights["license"] = "Derived work subject to all input licenses"
        rights["evidence"].extend(
            f"sources/{sid}.json#/provenance/rights" for sid in ids
        )
        ranks = {"deny": 0, "unknown": 1, "allow": 2}
        for use in ("game", "pack"):
            grants = [
                records[sid].get("provenance", {}).get("rights", {}).get(use, "unknown")
                for sid in ids
            ]
            rights[use] = min(grants, key=ranks.__getitem__)
    return rights


def add_asset(
    root: Path,
    bank: Doc,
    origin: str,
    doc: Doc,
    sources: list[str],
    frames: int,
    render: np.ndarray | bytes,
) -> str:
    """Write canonical PCM once per hash, retaining every contributing origin."""
    folder = root / "audio"
    folder.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=folder) as tmp:
        path = Path(tmp) / "render.wav"
        if isinstance(render, bytes):
            path.write_bytes(render)
            try:
                rate, decoded = read_wav(path)
            except TideError as exc:
                raise conflict(origin, "Invalid pinned audio") from exc
            if rate != SAMPLE_RATE or decoded.shape != (frames, CHANNELS):
                raise conflict(
                    origin, "Pinned WAV and current timeline are incompatible"
                )
        else:
            write_wav(path, render)
        key = sha256_file(path)
        path.replace(folder / f"{key}.wav")
    asset = bank["assets"].setdefault(
        key,
        dict(
            path=f"audio/{key}.wav",
            sha256=key,
            frames=frames,
            source_ids=[],
            lineage=[],
            **FORMAT,
        ),
    )
    asset["source_ids"] = sorted(set(asset["source_ids"]).union(sources))
    doc_hash = digest(doc)
    asset["lineage"].append(
        {
            "kind": "score" if doc["kind"] == "score" else "synthesis",
            "origin": origin,
            "input_hashes": sources,
            "seed": doc["seed"],
            "tools": _tools(),
            "settings": {
                "seed": doc["seed"],
                "frames": frames,
                "document_sha256": doc_hash,
                "renderer": RENDERER_REV,
            },
            "rights": _rights(origin, doc_hash, sources, bank["sources"]),
        }
    )
    return key
