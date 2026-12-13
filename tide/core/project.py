"""Read versioned project documents and retain their diagnostic locations."""

import json
import math
import re
from dataclasses import dataclass
from difflib import get_close_matches
from pathlib import Path

from tide.common import TideError
from tide.common.constants import ID_PATTERN
from tide.core.ports import Doc
from tide.schemas.documents import KINDS, schema_errors

Key = tuple[str, str]
ID = re.compile(ID_PATTERN)
COLLECTIONS = ("cue", "event", "score", "scene")


def suggestion(name: str, choices: list[str]) -> str:
    nearest = get_close_matches(name, choices, n=1, cutoff=0)
    return (
        f"Use an existing ID such as {nearest[0]!r}."
        if nearest
        else f"Define {name!r} first."
    )


@dataclass(frozen=True)
class Project:
    root: Path
    docs: dict[str, dict[str, Doc]]
    files: dict[Key, str]

    def doc(self, kind: str, id: str) -> Doc:
        group = self.docs.get(kind, {})
        if id not in group:
            raise TideError(
                "BAD_REFERENCE",
                f"{kind}:{id}#",
                f"Unknown {kind} {id!r}",
                suggestion(id, list(group)),
            )
        return group[id]


def filename(kind: str, name: str) -> str:
    if kind in ("palette", "mix"):
        return f"{kind}.json"
    if kind not in COLLECTIONS or not ID.fullmatch(name):
        raise TideError(
            "INVALID_DOCUMENT",
            f"{kind}:{name}#",
            "Invalid document name",
            "Use a lowercase v1 ID.",
        )
    return f"{kind}s/{name}.json"


class _Object(dict[str, object]):
    """Preserve duplicate keys until the containing JSON pointer is known."""

    def __init__(self, pairs: list[tuple[str, object]]) -> None:
        super().__init__()
        self.duplicates = []
        for key, value in pairs:
            if key in self:
                self.duplicates.append(key)
            self[key] = value


def _check_json(value: object, path: str) -> None:
    if isinstance(value, _Object):
        for key, item in value.items():
            child = path + "/" + key.replace("~", "~0").replace("/", "~1")
            if key in value.duplicates:
                raise TideError(
                    "INVALID_DOCUMENT",
                    child,
                    f"Duplicate key {key!r}",
                    "Use unique keys.",
                )
            _check_json(item, child)
    elif isinstance(value, list):
        for i, item in enumerate(value):
            _check_json(item, f"{path}/{i}")
    elif isinstance(value, float) and not math.isfinite(value):
        raise TideError(
            "INVALID_DOCUMENT",
            path,
            f"Non-finite number {value}",
            "Use a finite value.",
        )


def read_document(root: Path, file: str, kind: str) -> Doc:
    try:
        doc = json.loads(
            (root / file).read_text(encoding="utf-8"), object_pairs_hook=_Object
        )
        _check_json(doc, file + "#")
    except FileNotFoundError as exc:
        raise TideError(
            "BAD_REFERENCE",
            file + "#",
            f"Missing {file}",
            f"Create {file} or correct its reference.",
        ) from exc
    except OSError as exc:
        raise TideError(
            "IO_ERROR", file + "#", str(exc), "Check file permissions."
        ) from exc
    except (ValueError, RecursionError) as exc:
        raise TideError(
            "INVALID_DOCUMENT", file + "#", str(exc), "Write valid UTF-8 JSON."
        ) from exc
    if not isinstance(doc, dict) or doc.get("kind") != kind:
        raise TideError(
            "INVALID_DOCUMENT",
            file + "#/kind",
            f"Expected {kind} in {file}",
            f"Set kind to {kind!r} or move the file.",
        )
    return doc


def collect_project(
    root: Path, only: set[Key] | None
) -> tuple[Project, list[TideError]]:
    """Collect independent schema errors before starting graph validation."""
    project = Project(root, {kind: {} for kind in KINDS}, {})
    errors: list[TideError] = []
    paths = [("palette", "palette.json"), ("mix", "mix.json")]
    if only is None:
        paths.extend(
            (kind, path.relative_to(root).as_posix())
            for kind in COLLECTIONS
            for path in sorted((root / f"{kind}s").glob("*.json"))
        )
    else:
        paths.extend(
            (kind, filename(kind, name))
            for kind, name in sorted(only)
            if kind in COLLECTIONS
        )
    for kind, file in paths:
        try:
            doc = read_document(root, file, kind)
        except TideError as exc:
            errors.append(exc)
            continue
        problems = schema_errors(doc, file)
        if kind in COLLECTIONS and "id" in doc and doc["id"] != Path(file).stem:
            problems.append(
                TideError(
                    "INVALID_DOCUMENT",
                    file + "#/id",
                    f"ID {doc['id']!r} differs from filename",
                    f"Set id to {Path(file).stem!r}.",
                )
            )
        if problems:
            errors.extend(problems)
            continue
        name = doc.get("id", "mix")
        project.docs[kind][name] = doc
        project.files[kind, name] = file
    return project, errors


def load_project(root: Path, *, only: set[Key] | None = None) -> Project:
    """Load the requested files plus palette and mix, failing on the first problem."""
    project, errors = collect_project(root, only)
    if errors:
        raise errors[0]
    return project
