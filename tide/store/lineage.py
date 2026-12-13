"""Transitive parent closure of source records, with dangling and cycle detection."""

from __future__ import annotations

from collections import deque
from pathlib import Path
from typing import Any

from tide.common import TideError
from tide.store.layout import sidecar_path
from tide.store.read import record

Doc = dict[str, Any]


def lineage(project: Path, source_ids: list[str]) -> dict[str, Doc]:
    """Verified records for `source_ids` and every ancestor (for `bank.sources`), keyed by id and ordered by id.

    A missing ancestor raises MISSING_SOURCE with the child record path; a cycle raises INVALID_DOCUMENT.
    """
    records: dict[str, Doc] = {}
    parents_by_source: dict[str, list[str]] = {}
    requested_by: dict[str, str] = {}
    queue = deque(source_ids)

    while queue:
        source_id = queue.popleft()
        if source_id in records:
            continue
        try:
            source_record = record(project, source_id)
        except TideError as exc:
            child_id = requested_by.get(source_id)
            if child_id is not None and exc.code == "MISSING_SOURCE":
                child_path = sidecar_path(project, child_id)
                raise TideError(
                    "MISSING_SOURCE",
                    str(child_path),
                    f"ancestor {source_id} referenced by {child_id} is missing",
                    "Restore the ancestor SourceRecord and WAV.",
                ) from exc
            raise
        records[source_id] = source_record
        parents = list(source_record.get("parents", []))
        parents_by_source[source_id] = parents
        for parent_id in parents:
            requested_by.setdefault(parent_id, source_id)
            queue.append(parent_id)

    colors: dict[str, int] = {}
    for root_id in records:
        if colors.get(root_id, 0) != 0:
            continue
        colors[root_id] = 1
        stack: list[tuple[str, int]] = [(root_id, 0)]
        while stack:
            source_id, child_index = stack[-1]
            parents = parents_by_source[source_id]
            if child_index >= len(parents):
                colors[source_id] = 2
                stack.pop()
                continue
            parent_id = parents[child_index]
            stack[-1] = (source_id, child_index + 1)
            color = colors.get(parent_id, 0)
            if color == 1:
                raise TideError(
                    "INVALID_DOCUMENT",
                    str(sidecar_path(project, source_id)),
                    f"lineage cycle reaches {parent_id}",
                    "Remove the cyclic parent reference.",
                )
            if color == 0:
                colors[parent_id] = 1
                stack.append((parent_id, 0))

    return {source_id: records[source_id] for source_id in sorted(records)}
