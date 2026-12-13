"""Search over the index: text, tags and descriptor similarity."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from tide.common import TideError
from tide.store.descriptors import distance
from tide.store.index import rows, sync
from tide.store.layout import check_source_id, sidecar_path

Doc = dict[str, Any]


def _token_list(value: str) -> list[str]:
    result: list[str] = []
    current: list[str] = []
    for character in value.lower():
        if character.isalnum():
            current.append(character)
        elif current:
            result.append("".join(current))
            current = []
    if current:
        result.append("".join(current))
    return result


def _tokens(value: str) -> set[str]:
    return set(_token_list(value))


def _invalid(path: str, message: str) -> TideError:
    return TideError(
        "INVALID_INPUT",
        path,
        message,
        "Pass a text query, a list of string tags, a positive limit and a valid source id.",
    )


def _result(record: Doc, score: float, project: Path) -> Doc:
    rights = record["provenance"]["rights"]
    return {
        "source_id": record["source_id"],
        "tags": list(record["tags"]),
        "duration_s": record["duration_s"],
        "pitch_hz": record["pitch_hz"],
        "game": rights["game"],
        "pack": rights["pack"],
        "record": str(sidecar_path(project, record["source_id"]).resolve()),
        "score": score,
    }


def _text_score(record: Doc, query_tokens: list[str]) -> float:
    provenance = record["provenance"]
    rights = provenance["rights"]
    fields = (
        (set().union(*(_tokens(tag) for tag in record["tags"])), 3.0),
        (
            _tokens(str(provenance.get("prompt", "")))
            | _tokens(str(provenance.get("origin", ""))),
            1.0,
        ),
        (_tokens(str(rights.get("holder", ""))), 0.5),
    )
    score = 0.0
    for token in query_tokens:
        score += max(
            (weight for tokens, weight in fields if token in tokens), default=0.0
        )
    return score / (3.0 * len(query_tokens))


def search(
    project: Path,
    query: str = "",
    tags: list[str] | None = None,
    limit: int = 10,
    *,
    like: str | None = None,
) -> list[Doc]:
    """Return matches ordered by text score, descriptor similarity or source id.

    Each result is `{source_id, tags, duration_s, pitch_hz, game, pack, record, score}`;
    `record` is the absolute SourceRecord sidecar path. All requested tags must match.
    """
    if not isinstance(query, str):
        raise _invalid("query", "query must be a string")
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise TideError(
            "INVALID_INPUT",
            "limit",
            "limit must be at least 1",
            "Choose a positive result limit.",
        )
    if tags is not None and (
        not isinstance(tags, list) or any(not isinstance(tag, str) for tag in tags)
    ):
        raise _invalid("tags", "tags must be a list of strings")
    if like is not None:
        like = check_source_id(like)

    query_tokens = _token_list(query) if query.strip() else []
    sync(project)
    indexed = rows(project)
    by_id = {record["source_id"]: record for record in indexed}

    reference: Doc | None = None
    if like is not None:
        reference = by_id.get(like)
        if reference is None:
            raise TideError(
                "MISSING_SOURCE",
                like,
                "source for similarity search is not in the project index",
                "Check the source id and restore its valid WAV and sidecar.",
            )

    requested_tags = {tag.strip().lower() for tag in tags or []}
    matches = [
        record for record in indexed if requested_tags.issubset(set(record["tags"]))
    ]

    if like is not None and reference is not None:
        ranked = [
            (
                record,
                1.0 / (1.0 + distance(reference["descriptors"], record["descriptors"])),
            )
            for record in matches
        ]
    elif not query_tokens:
        if query.strip():
            return []
        ranked = [(record, 0.0) for record in matches]
    else:
        ranked = [(record, _text_score(record, query_tokens)) for record in matches]
        ranked = [(record, score) for record, score in ranked if score > 0.0]

    ranked.sort(key=lambda item: (-item[1], item[0]["source_id"]))
    return [_result(record, score, project) for record, score in ranked[:limit]]
