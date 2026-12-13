"""Immutable, content-verified revision storage outside the render cache."""

import json
import re
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from tide.common import TideError, canonical_json, digest
from tide.core.ports import Doc


@dataclass(frozen=True)
class PinView:
    """Snapshot shared by revision and build.

    docs follows Project.docs, traces maps scene IDs to resolved traces and audio
    maps WAV SHA-256 to file bytes. manifest contains target(s), dependencies,
    categories[category][selector] = {"hash": ..., ...}, refs["cue"][cue_id]
    and refs["stem"]["score/stem"] = asset ID, and optionally sources (records).
    Only selectors in categories are approved. Other data supports diff/restore.
    """

    manifest: Doc
    docs: dict[str, dict[str, Doc]]
    audio: dict[str, bytes] = field(default_factory=dict)
    traces: dict[str, Doc] = field(default_factory=dict)


def conflict(path: str, message: str) -> TideError:
    return TideError(
        "PIN_CONFLICT",
        path,
        message,
        "Restore the intact snapshot and its dependencies or approve a new pin under a different name.",
    )


def _directory(project: Path, name: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", name):
        raise conflict(
            name, "Invalid pin name. Use letters, digits, dots, underscores or hyphens."
        )
    return project / ".tide" / "pins" / name


def save_pin(project: Path, name: str, view: PinView) -> Path:
    """Publish a complete snapshot once and return its manifest path."""
    dest = _directory(project, name)
    if dest.exists():
        raise conflict(name, "Pin already exists")
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=dest.parent) as staging:
            root = Path(staging)
            (root / "audio").mkdir()
            for key, data in view.audio.items():
                if sha256(data).hexdigest() != key:
                    raise conflict(key, "Incorrect WAV hash")
                (root / "audio" / f"{key}.wav").write_bytes(data)
            hashes: Doc = {"audio": sorted(view.audio)}
            for label, items in (("docs", view.docs), ("traces", view.traces)):
                hashes[label] = digest(items)
                (root / f"{label}.json").write_text(
                    canonical_json(items), encoding="utf-8"
                )
            manifest = dict(view.manifest, version=1, name=name, hashes=hashes)
            (root / "manifest.json").write_text(
                canonical_json(manifest), encoding="utf-8"
            )
            (root / "manifest.sha256").write_text(digest(manifest), encoding="ascii")
            root.rename(dest)
    except OSError as exc:
        raise conflict(name, str(exc)) from exc
    return dest / "manifest.json"


def load_pin(project: Path, name: str) -> Doc:
    """Read and verify just the manifest."""
    root = _directory(project, name)
    try:
        manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
        if (
            not isinstance(manifest, dict)
            or manifest.get("version") != 1
            or manifest.get("name") != name
            or digest(manifest)
            != (root / "manifest.sha256").read_text(encoding="ascii")
        ):
            raise conflict(name, "Invalid or altered manifest")
        return manifest
    except (ValueError, OSError) as exc:
        raise conflict(name, f"Cannot read pin manifest: {exc}") from exc


def resolve_pin(project: Path, name: str) -> PinView:
    """Verify every saved input before it may replace a working input."""
    manifest = load_pin(project, name)
    root = _directory(project, name)
    try:
        hashes = manifest["hashes"]

        def read_group(label: str) -> Doc:
            group = json.loads((root / f"{label}.json").read_text(encoding="utf-8"))
            if not isinstance(group, dict) or digest(group) != hashes[label]:
                raise conflict(name, f"Invalid saved {label}")
            return group

        audio = {}
        for key in hashes["audio"]:
            if not re.fullmatch("[a-f0-9]{64}", key):
                raise conflict(name, "Invalid WAV reference")
            data = (root / "audio" / f"{key}.wav").read_bytes()
            if sha256(data).hexdigest() != key:
                raise conflict(key, "Saved WAV hash mismatch")
            audio[key] = data
        return PinView(manifest, read_group("docs"), audio, read_group("traces"))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise conflict(name, f"Cannot resolve pin: {exc}") from exc
