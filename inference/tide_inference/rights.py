"""Portable model provenance and owner-supplied release permissions."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from tide.common import TideError

from tide_inference.backend import GenerationSpec
from tide_inference.catalog import ModelEntry

Doc = dict[str, Any]
_VERSION = "0.1.0"
_PRIVATE = re.compile(
    r"(?:^|[\s=(])(?:/|~/|[A-Za-z]:[\\/]|\\\\)|\bhf_\w+|\b(?:token|api_key)\s*[:=]|\bbearer\s+",
    re.IGNORECASE,
)


def _portable(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip()) and not _PRIVATE.search(value)


def load_attestation(path: Path | None) -> Doc | None:
    """Read the owner's permissions without carrying the file location into evidence."""
    if path is None:
        return None
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as exc:
        raise TideError(
            "INVALID_INPUT",
            "attestation",
            "Cannot read the attestation.",
            "Provide a readable UTF-8 JSON file.",
        ) from exc
    if not isinstance(doc, dict) or set(doc) != {"holder", "game", "pack", "evidence"}:
        raise TideError(
            "INVALID_INPUT",
            "attestation",
            "Invalid attestation fields.",
            "Supply holder, game, pack and evidence.",
        )
    for use in ("game", "pack"):
        if doc[use] not in ("allow", "deny", "unknown"):
            raise TideError(
                "INVALID_INPUT",
                f"attestation.{use}",
                "Invalid permission.",
                "Choose allow, deny or unknown.",
            )
    evidence = doc["evidence"]
    if (
        not _portable(doc["holder"])
        or not isinstance(evidence, list)
        or not evidence
        or not all(map(_portable, evidence))
    ):
        raise TideError(
            "INVALID_INPUT",
            "attestation",
            "Invalid holder or evidence.",
            "Provide a holder and nonempty evidence strings without local paths or credentials.",
        )
    return doc


def model_contribution(
    entry: ModelEntry,
    spec: GenerationSpec,
    resolved: Doc,
    tools: dict[str, str],
    input_hashes: list[str],
    attestation: Doc | None,
) -> Doc:
    """Record actual generation settings and separate permissions for each use."""
    owner = attestation or {}
    licenses = " and ".join(entry.licenses)
    evidence = [
        f"{entry.repo}@{entry.revision} ({licenses}, LICENSE.md, LICENSE_GEMMA.md)"
    ]
    return {
        "kind": "model",
        "origin": entry.repo,
        "model": entry.model_id,
        "revision": entry.revision,
        "prompt": spec.prompt,
        "seed": spec.seed,
        "input_hashes": list(input_hashes),
        "settings": {
            **spec.settings,
            **resolved,
            "duration_s": spec.duration_s,
            "kind": spec.kind,
        },
        "tools": {**tools, "tide_inference": _VERSION},
        "rights": {
            "holder": owner.get("holder", "unknown"),
            "license": licenses,
            "game": owner.get("game", "unknown"),
            "pack": owner.get("pack", "unknown"),
            "attribution": f"Powered by Stability AI ({licenses})",
            "evidence": evidence + owner.get("evidence", []),
        },
    }
