"""export_bank: write a rights-filtered, self-consistent bank tree for one use."""

from __future__ import annotations

from pathlib import Path
from typing import Any

Doc = dict[str, Any]


def export_bank(bank: Path, out: Path, use: str) -> Doc:
    """Export `bank` (a review bank.json) for `use` to a fresh `out/exports/<use>/`.

    Steps: read and hash-check the review bank (bankio), decide assets (closure), project
    (projection), delete any previous `out/exports/<use>/`, write audio/<hash>.wav copies
    (byte-identical), traces/, provenance.json, bank.json, then rights.json last.
    rights.json is {version:1,use,bank_sha256,source_bank_sha256,included,excluded,
    affected_events,attributions,incomplete_scenes}; bank_sha256 is of the exported
    bank.json, source_bank_sha256 of the review bank. If no asset survives, write only
    rights.json (no bank.json, no audio) and raise TideError RIGHTS_BLOCKED whose path is
    that report. Never modifies the review bank. Returns
    {bank,report,included,excluded,affected_events}: absolute path strings, two int
    counts, and the affected event id list.
    """
    raise NotImplementedError
