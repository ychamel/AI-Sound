"""verify_export: independently re-check an exported bank tree."""

from __future__ import annotations

from pathlib import Path
from typing import Any

Doc = dict[str, Any]


def verify_export(bank: Path, use: str) -> Doc:
    """Verify the exported tree around `bank` (an export's bank.json) for `use`.

    Checks, raising TideError CHECK_FAILED (path = offending file or pointer, message =
    observed failure, hint = remedy) on the first group of failures it finds:
    bank.use == use; rights.json present, bank_sha256 equals the bank.json bytes and
    `included` equals the bank's assets; each asset file exists with matching sha256 and
    decodes as 48 kHz stereo PCM16 with `frames` frames; no file outside bank.json,
    rights.json, provenance.json, audio/<asset>.wav, traces/<scene>.json; cue loops satisfy
    0 <= start < end <= frames; every reference resolves (event takes/start/release -> cue ->
    asset, score stems and stingers, ducks -> events, event buses -> mix.buses, scene trace
    sha256 and every play/decision reference); no orphan asset or source, source parents
    closed; decisions recomputed with closure.decide_assets for `use` allow every asset;
    no run of >= 4 consecutive full-scale samples (hard clipping) in any decoded asset;
    for use == "game", rights.json.incomplete_scenes is empty (complete-game check).
    Returns {valid:true,assets:<count>,use}.
    """
    raise NotImplementedError
