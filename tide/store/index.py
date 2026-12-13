"""Rebuildable SQLite index of records and spectral descriptors (`.tide/index.sqlite3`)."""

from __future__ import annotations

import json
import math
import sqlite3
import sys
from pathlib import Path
from typing import Any

from tide.common import TideError, sha256_file
from tide.store.descriptors import describe
from tide.store.layout import SOURCE_ID_PATTERN, index_path
from tide.store.read import read_native, record

Doc = dict[str, Any]

_SCHEMA_VERSION = "1"
_TABLE_COLUMNS = {
    "sources": {
        "source_id",
        "sidecar_size",
        "sidecar_mtime_ns",
        "sidecar_sha256",
        "record_json",
    },
    "tags": {"source_id", "tag"},
    "descriptors": {"source_id", "values_json"},
    "meta": {"key", "value"},
}


class _RebuildIndex(Exception):
    """The disposable index is corrupt or does not match this schema."""


def _create_schema(connection: sqlite3.Connection) -> None:
    connection.executescript(
        """
        CREATE TABLE sources (
            source_id TEXT PRIMARY KEY,
            sidecar_size INTEGER NOT NULL,
            sidecar_mtime_ns INTEGER NOT NULL,
            sidecar_sha256 TEXT NOT NULL,
            record_json TEXT NOT NULL
        );
        CREATE TABLE tags (
            source_id TEXT NOT NULL,
            tag TEXT NOT NULL,
            PRIMARY KEY (source_id, tag)
        );
        CREATE TABLE descriptors (
            source_id TEXT PRIMARY KEY,
            values_json TEXT NOT NULL
        );
        CREATE TABLE meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        """
    )
    connection.execute(
        "INSERT INTO meta (key, value) VALUES ('schema_version', ?)",
        (_SCHEMA_VERSION,),
    )
    connection.commit()


def _verify_schema(connection: sqlite3.Connection) -> bool:
    check = connection.execute("PRAGMA quick_check").fetchone()
    if check is None or check[0] != "ok":
        raise _RebuildIndex("database integrity check failed")

    tables = {
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        )
    }
    if not tables:
        return False
    if tables != set(_TABLE_COLUMNS):
        raise _RebuildIndex("database tables do not match the index schema")
    for table, expected_columns in _TABLE_COLUMNS.items():
        columns = {row[1] for row in connection.execute(f"PRAGMA table_info({table})")}
        if columns != expected_columns:
            raise _RebuildIndex(f"database table {table} has the wrong columns")
    version = connection.execute(
        "SELECT value FROM meta WHERE key = 'schema_version'"
    ).fetchone()
    if version is None or version[0] != _SCHEMA_VERSION:
        raise _RebuildIndex("database schema version is unsupported")
    return True


def _discard_index(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError as exc:
        raise TideError(
            "IO_ERROR",
            str(path),
            f"cannot remove the unreadable index: {exc.strerror or exc}",
            "Check permissions on `.tide/index.sqlite3` and retry.",
        ) from exc


def _connect(project: Path) -> sqlite3.Connection:
    path = index_path(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    connection: sqlite3.Connection | None = None
    try:
        connection = sqlite3.connect(path)
        if not _verify_schema(connection):
            _create_schema(connection)
        return connection
    except (_RebuildIndex, sqlite3.DatabaseError):
        if connection is not None:
            connection.close()
        _discard_index(path)
        connection = sqlite3.connect(path)
        _create_schema(connection)
        return connection


def _load_existing(
    connection: sqlite3.Connection,
) -> dict[str, tuple[int, int, str, str, list[float]]]:
    existing: dict[str, tuple[int, int, str, str, list[float]]] = {}
    try:
        source_ids = {
            row[0] for row in connection.execute("SELECT source_id FROM sources")
        }
        descriptor_ids = {
            row[0] for row in connection.execute("SELECT source_id FROM descriptors")
        }
        if source_ids != descriptor_ids:
            raise _RebuildIndex("source and descriptor rows do not match")
        rows = connection.execute(
            """SELECT sources.source_id, sidecar_size, sidecar_mtime_ns,
                      sidecar_sha256, record_json, values_json
               FROM sources JOIN descriptors USING (source_id)"""
        )
        for source_id, size, mtime_ns, sha, record_json, values_json in rows:
            descriptor = json.loads(values_json)
            if (
                not isinstance(descriptor, list)
                or len(descriptor) != 12
                or any(
                    isinstance(value, bool)
                    or not isinstance(value, (int, float))
                    or not math.isfinite(value)
                    for value in descriptor
                )
            ):
                raise _RebuildIndex("database contains an invalid descriptor")
            json.loads(record_json)
            existing[source_id] = (size, mtime_ns, sha, record_json, descriptor)
    except (sqlite3.DatabaseError, json.JSONDecodeError, TypeError) as exc:
        raise _RebuildIndex("database rows are unreadable") from exc
    return existing


def _skip(path: Path, error: object) -> None:
    print(f"Skipping invalid source sidecar {path}: {error}", file=sys.stderr)


def _sync_once(project: Path, connection: sqlite3.Connection) -> dict[str, int]:
    existing = _load_existing(connection)
    current_ids: set[str] = set()
    added = updated = 0
    source_dir = Path(project) / "sources"

    for sidecar in sorted(source_dir.glob("*.json")):
        source_id = sidecar.stem
        if SOURCE_ID_PATTERN.fullmatch(source_id) is None:
            _skip(sidecar, "filename is not a lowercase source id")
            continue
        try:
            stat = sidecar.stat()
            sidecar_sha = sha256_file(sidecar)
            source_record = record(project, source_id)
            verified_stat = sidecar.stat()
            if (stat.st_size, stat.st_mtime_ns) != (
                verified_stat.st_size,
                verified_stat.st_mtime_ns,
            ):
                raise OSError("sidecar changed while being read")
        except (TideError, OSError, ValueError) as exc:
            _skip(sidecar, exc)
            continue

        previous = existing.get(source_id)
        signature = (stat.st_size, stat.st_mtime_ns, sidecar_sha)
        if previous is not None and previous[:3] == signature:
            descriptor = previous[4]
        else:
            try:
                rate, audio = read_native(project, source_id)
                descriptor = describe(rate, audio)
            except (TideError, OSError, ValueError) as exc:
                _skip(sidecar, exc)
                continue

        current_ids.add(source_id)
        record_json = json.dumps(
            source_record, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
        if previous is None:
            added += 1
        elif previous[:3] != signature or previous[3] != record_json:
            updated += 1

        connection.execute(
            """INSERT OR REPLACE INTO sources
               (source_id, sidecar_size, sidecar_mtime_ns, sidecar_sha256, record_json)
               VALUES (?, ?, ?, ?, ?)""",
            (source_id, *signature, record_json),
        )
        connection.execute(
            "INSERT OR REPLACE INTO descriptors (source_id, values_json) VALUES (?, ?)",
            (source_id, json.dumps(descriptor, separators=(",", ":"))),
        )
        connection.execute("DELETE FROM tags WHERE source_id = ?", (source_id,))
        connection.executemany(
            "INSERT INTO tags (source_id, tag) VALUES (?, ?)",
            ((source_id, tag) for tag in source_record["tags"]),
        )

    removed_ids = set(existing) - current_ids
    for source_id in removed_ids:
        connection.execute("DELETE FROM sources WHERE source_id = ?", (source_id,))
        connection.execute("DELETE FROM tags WHERE source_id = ?", (source_id,))
        connection.execute("DELETE FROM descriptors WHERE source_id = ?", (source_id,))

    connection.commit()
    return {"added": added, "updated": updated, "removed": len(removed_ids)}


def sync(project: Path) -> dict[str, int]:
    """Bring the index in line with sidecars; return `{added, updated, removed}`.

    Creates or rebuilds only `.tide/index.sqlite3`. A malformed or unreadable sidecar
    is reported to stderr and omitted. Descriptors are reused while the sidecar
    size, modification time and content hash stay unchanged.
    """
    path = index_path(project)
    for attempt in range(2):
        connection = _connect(project)
        try:
            return _sync_once(project, connection)
        except (_RebuildIndex, sqlite3.DatabaseError):
            connection.close()
            if attempt:
                raise
            _discard_index(path)
        finally:
            if connection:
                try:
                    connection.close()
                except sqlite3.Error:
                    pass
    raise TideError(
        "IO_ERROR",
        str(path),
        "could not rebuild the source index",
        "Check the project `.tide` directory and retry.",
    )


def rows(project: Path) -> list[Doc]:
    """Return all indexed record fields with a `descriptors` vector, ordered by id."""
    connection = _connect(project)
    try:
        result: list[Doc] = []
        indexed = connection.execute(
            """SELECT record_json, values_json FROM sources
               JOIN descriptors USING (source_id) ORDER BY source_id"""
        )
        for record_json, values_json in indexed:
            item = json.loads(record_json)
            item["descriptors"] = json.loads(values_json)
            result.append(item)
        return result
    except (sqlite3.DatabaseError, json.JSONDecodeError) as exc:
        raise TideError(
            "IO_ERROR",
            str(index_path(project)),
            f"cannot read source index: {exc}",
            "Run index sync to rebuild the disposable database.",
        ) from exc
    finally:
        connection.close()
