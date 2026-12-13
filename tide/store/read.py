"""Read verified records and native audio from checked-in files only (no database, no worker)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from tide.common import TideError, read_wav, sha256_file
from tide.store.layout import check_source_id, sidecar_path, wav_path
from tide.store.record import validate_record

Doc = dict[str, Any]
Native = tuple[int, Any]


def record(project: Path, source_id: str) -> Doc:
    """Return the sidecar after checking the WAV hash equals `source_id` and the sidecar `source_id` matches.

    Missing files raise MISSING_SOURCE, hash or content mismatch raises CHECK_FAILED, both naming the file.
    """
    source_id = check_source_id(source_id)
    wav = wav_path(project, source_id)
    sidecar = sidecar_path(project, source_id)
    if not wav.is_file():
        raise TideError(
            "MISSING_SOURCE",
            str(wav),
            "source WAV is missing",
            "Restore the immutable master file.",
        )
    if not sidecar.is_file():
        raise TideError(
            "MISSING_SOURCE",
            str(sidecar),
            "source sidecar is missing",
            "Restore the SourceRecord sidecar.",
        )

    try:
        sidecar_doc = json.loads(sidecar.read_text(encoding="utf-8"))
    except (OSError, UnicodeError) as exc:
        raise TideError(
            "IO_ERROR",
            str(sidecar),
            f"cannot read SourceRecord sidecar: {exc}",
            "Check the sidecar file and encoding.",
        ) from exc
    except json.JSONDecodeError as exc:
        raise TideError(
            "INVALID_DOCUMENT",
            str(sidecar),
            f"invalid JSON: {exc.msg}",
            "Repair the SourceRecord sidecar JSON.",
        ) from exc

    validate_record(sidecar_doc, path=str(sidecar))
    if sidecar_doc["source_id"] != source_id:
        raise TideError(
            "CHECK_FAILED",
            str(sidecar),
            "sidecar source_id does not match requested id",
            "Restore the matching SourceRecord sidecar.",
        )
    try:
        actual_id = sha256_file(wav)
    except OSError as exc:
        if not wav.is_file():
            raise TideError(
                "MISSING_SOURCE",
                str(wav),
                "source WAV is missing",
                "Restore the immutable master file.",
            ) from exc
        raise TideError(
            "IO_ERROR",
            str(wav),
            f"cannot hash source WAV: {exc.strerror or exc}",
            "Check the source file.",
        ) from exc
    if actual_id != source_id:
        raise TideError(
            "CHECK_FAILED",
            str(wav),
            "source WAV content does not match its id",
            "Restore the immutable source bytes.",
        )
    return dict(sidecar_doc)


def read_native(project: Path, source_id: str) -> Native:
    """`(native_rate, frames x native_channels float array)` after `record` verification."""
    verified = record(project, source_id)
    wav = wav_path(project, verified["source_id"])
    return read_wav(wav)
