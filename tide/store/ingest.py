"""Ingest native audio into `<project>/sources/` as an immutable, hash-named master with a sidecar."""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path
from typing import Any

import numpy as np

from tide.common import TideError, canonical_json, sha256_file
from tide.store.layout import sidecar_path, sources_dir, wav_path
from tide.store.native_wav import wav_format, write_native
from tide.store.read import record
from tide.store.record import build_record, rights_conflict, validate_metadata

Doc = dict[str, Any]


def _io_error(path: Path, action: str, exc: OSError) -> TideError:
    return TideError(
        "IO_ERROR",
        str(path),
        f"cannot {action}: {exc.strerror or exc}",
        "Check the input and project paths.",
    )


def _copy_master(source: Path, destination: Path, source_id: str) -> None:
    """Publish exact input bytes atomically without replacing an existing master."""
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{source_id}.", suffix=".tmp", dir=destination.parent
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as output, source.open("rb") as input_file:
            shutil.copyfileobj(input_file, output)
            output.flush()
            os.fsync(output.fileno())
        if sha256_file(temporary) != source_id:
            raise TideError(
                "CHECK_FAILED",
                str(source),
                "input changed while it was being ingested",
                "Keep the source file unchanged and retry.",
            )
        if destination.exists():
            if sha256_file(destination) != source_id:
                raise TideError(
                    "CHECK_FAILED",
                    str(destination),
                    "existing master does not match its content id",
                    "Restore the immutable source bytes before retrying.",
                )
        else:
            os.replace(temporary, destination)
    except OSError as exc:
        raise _io_error(destination, "copy source WAV", exc) from exc
    finally:
        temporary.unlink(missing_ok=True)


def _write_sidecar(path: Path, record_doc: Doc) -> bool:
    encoded = (canonical_json(record_doc) + "\n").encode("utf-8")
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.stem}.", suffix=".tmp", dir=path.parent
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as output:
            output.write(encoded)
            output.flush()
            os.fsync(output.fileno())
        try:
            os.link(temporary, path)
        except FileExistsError:
            return False
        return True
    except OSError as exc:
        raise _io_error(path, "write SourceRecord sidecar", exc) from exc
    finally:
        temporary.unlink(missing_ok=True)


def _check_duplicate(existing: Doc, incoming: Doc) -> Doc:
    conflict = rights_conflict(existing, incoming)
    if conflict is not None:
        raise TideError(
            "INVALID_INPUT",
            f"metadata/{conflict}",
            "duplicate source has conflicting rights",
            "Use the permissions already recorded for these immutable source bytes.",
        )
    return existing


def ingest(project: Path, path: Path, metadata: Doc) -> Doc:
    """Copy `path` byte-for-byte to `sources/<sha256>.wav` and write the SourceRecord sidecar last. Return the record.

    Idempotent for identical bytes. A duplicate whose permissions conflict with the existing sidecar raises INVALID_INPUT
    naming the field and never changes the sidecar. Unresolvable `parents` raise MISSING_SOURCE.
    """
    project = Path(project)
    path = Path(path)
    normalized = validate_metadata(metadata)
    native = wav_format(path)
    try:
        source_id = sha256_file(path)
    except OSError as exc:
        raise _io_error(path, "hash source WAV", exc) from exc

    for parent_id in normalized["parents"]:
        record(project, parent_id)

    directory = sources_dir(project)
    destination = wav_path(project, source_id)
    sidecar = sidecar_path(project, source_id)
    try:
        directory.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise _io_error(directory, "create sources directory", exc) from exc

    if sidecar.exists():
        existing = record(project, source_id)
        return _check_duplicate(existing, normalized)

    if destination.exists():
        try:
            existing_hash = sha256_file(destination)
        except OSError as exc:
            raise _io_error(destination, "verify existing master", exc) from exc
        if existing_hash != source_id:
            raise TideError(
                "CHECK_FAILED",
                str(destination),
                "existing master does not match its content id",
                "Restore the immutable source bytes before retrying.",
            )
    else:
        _copy_master(path, destination, source_id)

    source_record = build_record(source_id, native, normalized)
    if not _write_sidecar(sidecar, source_record):
        return _check_duplicate(record(project, source_id), normalized)
    return source_record


def ingest_audio(project: Path, rate: int, audio: np.ndarray, metadata: Doc) -> Doc:
    """Write `(frames, channels)` float audio as a native 24-bit WAV at `rate`, then `ingest` it (used by the worker)."""
    project = Path(project)
    temporary_directory = project / ".tide" / "tmp"
    try:
        temporary_directory.mkdir(parents=True, exist_ok=True)
        descriptor, temporary_name = tempfile.mkstemp(
            prefix="ingest-audio-", suffix=".wav", dir=temporary_directory
        )
        os.close(descriptor)
    except OSError as exc:
        raise _io_error(
            temporary_directory, "create ingest temporary file", exc
        ) from exc

    temporary = Path(temporary_name)
    try:
        write_native(temporary, rate, audio)
        return ingest(project, temporary, metadata)
    finally:
        temporary.unlink(missing_ok=True)
