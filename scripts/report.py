"""Render a deterministic release report from runner evidence."""

from __future__ import annotations

import argparse
import html
import json
import sys
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tide.common import TideError
from tide.release.clearance import Clearance, pack_clearance

Doc = dict[str, Any]
CRITERIA = tuple(f"AC{number}" for number in range(1, 8))
START_MARKER = "<!-- BEGIN GENERATED REPORT -->"
END_MARKER = "<!-- END GENERATED REPORT -->"
SIZE_WARNING_BYTES = 100_000_000


@dataclass(frozen=True)
class ClearanceResult:
    """Pack clearance and its evidence inputs for one rendered target."""

    clearance: Clearance | None
    reason: str | None = None


def _valid_relative_path(value: object) -> bool:
    if not isinstance(value, str) or not value or "\\" in value:
        return False
    path = PurePosixPath(value)
    return (
        not path.is_absolute()
        and value not in {".", ".."}
        and ".." not in path.parts
        and all(part not in {"", "."} for part in path.parts)
    )


def artifact_path(evidence_root: Path, relative_path: str) -> Path:
    """Resolve a runner artifact without allowing it to escape evidence.json's folder."""
    if not _valid_relative_path(relative_path):
        raise ValueError(f"invalid evidence artifact path: {relative_path!r}")
    root = evidence_root.resolve()
    path = (root / PurePosixPath(relative_path)).resolve()
    if not path.is_relative_to(root):
        raise ValueError(f"evidence artifact escapes its root: {relative_path!r}")
    return path


def load_evidence(path: Path) -> Doc:
    """Read and validate the stable fields written by scripts/evidence/steps.py."""
    evidence = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(evidence, dict) or evidence.get("version") != 1:
        raise ValueError("evidence.json must be a version 1 object")
    if not isinstance(evidence.get("git_head"), str) or not isinstance(
        evidence.get("command"), str
    ):
        raise TypeError("evidence.json must contain git_head and command strings")
    steps = evidence.get("steps")
    if not isinstance(steps, list):
        raise TypeError("evidence.json must contain a steps list")
    for row in steps:
        if not isinstance(row, dict):
            raise TypeError("each evidence step must be an object")
        if row.get("status") not in {"verified", "failed", "OPEN"}:
            raise ValueError(f"invalid status in evidence step {row.get('id')!r}")
        if not isinstance(row.get("artifacts", []), list):
            raise TypeError(f"artifacts must be a list in step {row.get('id')!r}")
        if not isinstance(row.get("observed", {}), dict):
            raise TypeError(f"observed must be an object in step {row.get('id')!r}")
    return evidence


def _step_artifacts(row: Doc) -> list[str]:
    return [path for path in row.get("artifacts", []) if isinstance(path, str)]


def find_review_bank(evidence: Doc, target: str | None) -> tuple[Doc, str] | None:
    preferred = {
        "cue": "build_cue",
        "event": "build_family",
        "scene": "build_scene",
        "score": "build_scene",
    }
    kind = target.partition(":")[0] if isinstance(target, str) else ""
    preferred_id = preferred.get(kind)
    for row in evidence["steps"]:
        if (
            row.get("id") == preferred_id
            and row.get("target") == target
            and row.get("deliverable") is True
        ):
            bank = next(
                (
                    path
                    for path in _step_artifacts(row)
                    if PurePosixPath(path).name == "bank.json"
                    and "exports" not in PurePosixPath(path).parts
                ),
                None,
            )
            if bank:
                return row, bank
    for row in evidence["steps"]:
        if row.get("deliverable") is not True or row.get("target") != target:
            continue
        bank = next(
            (
                path
                for path in _step_artifacts(row)
                if PurePosixPath(path).name == "bank.json"
                and "exports" not in PurePosixPath(path).parts
            ),
            None,
        )
        if bank:
            return row, bank
    return None


def clearance_for_target(
    evidence: Doc, evidence_root: Path, target: str | None
) -> ClearanceResult:
    """Check a render against its evidence bank and every listed scene trace."""
    if not isinstance(target, str) or not target:
        return ClearanceResult(None, "render target is missing")
    selected = find_review_bank(evidence, target)
    if selected is None:
        return ClearanceResult(None, f"no deliverable review bank for {target}")

    row, bank_relative = selected
    bank_path = artifact_path(evidence_root, bank_relative)
    if not bank_path.is_file():
        return ClearanceResult(None, f"missing listed review bank: {bank_relative}")
    try:
        bank = json.loads(bank_path.read_text(encoding="utf-8"))
        if not isinstance(bank, dict):
            return ClearanceResult(None, f"invalid review bank: {bank_relative}")
        listed = set(_step_artifacts(row))
        traces: dict[str, Doc] = {}
        for scene_id, scene in bank.get("scenes", {}).items():
            trace_relative = (
                PurePosixPath(bank_relative).parent / scene["trace"]
            ).as_posix()
            if trace_relative not in listed:
                return ClearanceResult(
                    None, f"scene trace is not listed as evidence: {trace_relative}"
                )
            trace_path = artifact_path(evidence_root, trace_relative)
            if not trace_path.is_file():
                return ClearanceResult(
                    None, f"missing listed scene trace: {trace_relative}"
                )
            traces[scene_id] = json.loads(trace_path.read_text(encoding="utf-8"))
        return ClearanceResult(pack_clearance(bank, traces, target))
    except (KeyError, TypeError, json.JSONDecodeError, ValueError, TideError) as exc:
        return ClearanceResult(
            None, f"cannot establish pack clearance for {target}: {exc}"
        )


def _render_artifacts(row: Doc) -> list[str]:
    """Return artifact paths that are review-derived audio or diagnostics."""
    if row.get("deliverable") is not True:
        return []
    step_id = row.get("id")
    paths = _step_artifacts(row)
    if step_id in {"build_cue", "build_family", "build_scene"}:
        return [
            path
            for path in paths
            if PurePosixPath(path).suffix.lower() == ".wav"
            and "exports" not in PurePosixPath(path).parts
        ]
    if any(
        PurePosixPath(path).suffix.lower() == ".wav"
        and "bank" in PurePosixPath(path).parts
        and "audio" in PurePosixPath(path).parts
        and "exports" not in PurePosixPath(path).parts
        for path in paths
    ):
        return [
            path
            for path in paths
            if PurePosixPath(path).suffix.lower() == ".wav"
            and "bank" in PurePosixPath(path).parts
            and "audio" in PurePosixPath(path).parts
            and "exports" not in PurePosixPath(path).parts
        ]
    if step_id == "audition":
        review_files = [
            path for path in paths if PurePosixPath(path).name == "review.json"
        ]
        if not review_files:
            return [
                path for path in paths if PurePosixPath(path).suffix.lower() == ".wav"
            ]
        page = PurePosixPath(review_files[0]).parent
        return [
            path
            for path in paths
            if PurePosixPath(path).is_relative_to(page)
            and PurePosixPath(path).name != "notes.json"
        ]
    return [
        path
        for path in paths
        if PurePosixPath(path).suffix.lower() in {".json", ".png"}
        and (
            "diagnostic" in path.lower()
            or "diagnostic" in PurePosixPath(path).name.lower()
            or (step_id == "check" and PurePosixPath(path).name != "report.json")
        )
    ]


def suppression_records(evidence: Doc, evidence_root: Path) -> list[Doc]:
    """List review renders whose contributing bank assets are not pack-cleared."""
    records: list[Doc] = []
    for row in evidence["steps"]:
        artifacts = _render_artifacts(row)
        if not artifacts:
            continue
        target = row.get("target")
        result = clearance_for_target(evidence, evidence_root, target)
        clearance = result.clearance
        if clearance is not None and clearance.cleared:
            continue
        reasons = (
            list(clearance.reasons)
            if clearance is not None
            else [result.reason or "pack clearance could not be established"]
        )
        blocked = sorted(
            {
                reason.split(":", 1)[0]
                for reason in reasons
                if clearance is not None and ":" in reason
            }
        )
        records.append(
            {
                "target": target,
                "step": row.get("id"),
                "artifacts": sorted(set(artifacts)),
                "blocking_asset_ids": blocked,
                "reasons": reasons,
            }
        )
    return sorted(
        records,
        key=lambda row: (str(row.get("target")), str(row.get("step"))),
    )


def _escape(value: object) -> str:
    return html.escape(str(value), quote=False).replace("|", "&#124;")


def _with_unit(key: str, value: Any) -> Any:
    name = key.lower()
    if any(marker in name for marker in ("timestamp", "created_at", "finished_at")):
        return "[omitted date/time]"
    if isinstance(value, dict):
        return {name: _with_unit(name, item) for name, item in sorted(value.items())}
    if isinstance(value, list):
        return [_with_unit(key, item) for item in value]
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return value

    if name in {"sample_rate", "sample_rate_hz"} or name.endswith("_hz"):
        unit = "Hz"
    elif name == "frames" or name.endswith("_frames"):
        unit = "frames"
    elif name == "seconds" or name.endswith(("_seconds", "_s")):
        unit = "s"
    elif name.endswith("_ms"):
        unit = "ms"
    elif name.endswith("_dbfs"):
        unit = "dBFS"
    elif name.endswith("_db"):
        unit = "dB"
    elif name.endswith("_bytes") or name in {"bytes", "size"}:
        unit = "bytes"
    elif name.endswith("_percent"):
        unit = "%"
    elif name.endswith("_count") or name in {
        "assets",
        "documents",
        "hits",
        "misses",
        "issues",
        "matching_banks",
    }:
        unit = "count"
    else:
        return value
    return f"{value:g} {unit}" if isinstance(value, float) else f"{value} {unit}"


MAX_FACTS = 14


def _is_fact(value: Any) -> bool:
    """Short scalar values are facts; paths and long strings stay in evidence.json."""
    if isinstance(value, str):
        return len(value) <= 48 and not value.startswith("/")
    return value is None or isinstance(value, (bool, int, float))


def _facts(observed: Doc) -> list[str]:
    """Condense an observed document: proof verdicts, then short scalar values."""
    facts: list[str] = []
    for key, value in sorted(observed.items()):
        if isinstance(value, dict) and isinstance(value.get("checks"), list):
            checks = [c for c in value["checks"] if isinstance(c, dict)]
            failed = [str(c.get("name")) for c in checks if c.get("ok") is not True]
            verdict = f"{key}: {value.get('status')} ({len(checks) - len(failed)}/{len(checks)} checks)"
            facts.append(verdict + (f", failed {', '.join(failed)}" if failed else ""))
        elif _is_fact(value):
            facts.append(f"{key}={_with_unit(key, value)}")
        elif isinstance(value, dict):
            facts.extend(
                f"{key}.{name}={_with_unit(name, item)}"
                for name, item in sorted(value.items())
                if _is_fact(item)
            )
    return facts


def _observed_text(rows: list[Doc]) -> str:
    entries = []
    for row in rows:
        facts = _facts(row.get("observed", {}))
        shown = facts[:MAX_FACTS]
        if len(facts) > MAX_FACTS:
            shown.append(f"… {len(facts) - MAX_FACTS} more in evidence.json")
        entries.append(f"{row.get('id')}: " + "; ".join(shown or ["no scalar values"]))
    return "<br>".join(_escape(entry) for entry in entries) or "—"


def _commands_text(rows: list[Doc]) -> str:
    commands = []
    for row in rows:
        command = row.get("command", "")
        if not command:
            continue
        commands.extend(command.splitlines())
    return (
        "<br>".join(f"<code>{_escape(command)}</code>" for command in commands) or "—"
    )


def _artifacts_text(rows: list[Doc]) -> str:
    paths = sorted({path for row in rows for path in _step_artifacts(row)})
    if not paths:
        return "—"
    return f"{len(paths)} files; first <code>{_escape(paths[0])}</code> (full list in evidence.json)"


def _reason_text(rows: list[Doc]) -> str:
    reasons = [
        f"{row.get('id')}: {row['reason']}"
        for row in rows
        if isinstance(row.get("reason"), str) and row["reason"]
    ]
    return "<br>".join(_escape(reason) for reason in reasons) or "—"


def _notes(evidence: Doc, evidence_root: Path) -> list[Doc]:
    notes: list[Doc] = []
    for row in evidence["steps"]:
        for relative in _step_artifacts(row):
            if PurePosixPath(relative).name != "notes.json":
                continue
            path = artifact_path(evidence_root, relative)
            if not path.is_file():
                raise ValueError(f"missing listed notes file: {relative}")
            document = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(document, dict) or not isinstance(
                document.get("notes"), list
            ):
                raise TypeError(f"invalid notes document: {relative}")
            notes.extend(
                note
                for note in document["notes"]
                if isinstance(note, dict)
                and note.get("kind") in {"listener", "critique"}
            )
    return notes


def _notes_section(evidence: Doc, evidence_root: Path) -> str:
    notes = _notes(evidence, evidence_root)
    if not notes:
        return "No listener or critique notes are present in the evidence."
    lines = []
    for note in notes:
        details = [str(note["kind"])]
        for key in ("profile", "layer", "frame", "author"):
            if note.get(key) is not None:
                details.append(f"{key} {note[key]}")
        text = _escape(note.get("text", ""))
        lines.append(f"- `{_escape(' · '.join(details))}`: {text}")
    return "\n".join(lines)


def _suppression_section(records: list[Doc]) -> str:
    if not records:
        return "No review-derived renders were suppressed."
    lines = [
        "| Target | Step | Artifacts | Blocking asset ids | Reasons |",
        "| --- | --- | --- | --- | --- |",
    ]
    for row in records:
        artifacts = "<br>".join(
            f"<code>{_escape(path)}</code>" for path in row["artifacts"]
        )
        ids = ", ".join(row["blocking_asset_ids"]) or "—"
        reasons = "<br>".join(_escape(reason) for reason in row["reasons"])
        lines.append(
            f"| {_escape(row.get('target') or 'missing')} | {_escape(row.get('step') or '')} | "
            f"{artifacts} | {_escape(ids)} | {reasons} |"
        )
    return "\n".join(lines)


def render_report(
    evidence: Doc,
    evidence_root: Path,
    *,
    suppressions: list[Doc] | None = None,
    curation_size_bytes: int | None = None,
) -> str:
    """Create the generated report body without reading the clock."""
    grouped: dict[str, list[Doc]] = {criterion: [] for criterion in CRITERIA}
    for row in evidence["steps"]:
        criterion = row.get("ac")
        if criterion in grouped:
            grouped[criterion].append(row)

    criterion_rows: list[tuple[str, str, list[Doc], str]] = []
    for criterion in CRITERIA:
        rows = grouped[criterion]
        if not rows:
            criterion_rows.append(
                (criterion, "OPEN", [], f"No evidence row for {criterion}")
            )
            continue
        statuses = {row["status"] for row in rows}
        status = (
            "OPEN"
            if "OPEN" in statuses
            else "failed"
            if "failed" in statuses
            else "verified"
        )
        reasons = _reason_text(rows)
        criterion_rows.append((criterion, status, rows, reasons))

    ordered = sorted(
        criterion_rows,
        key=lambda item: (item[1] != "OPEN", int(item[0][2:])),
    )
    open_lines = []
    for criterion, status, rows, _ in ordered:
        if status != "OPEN":
            continue
        open_reasons = [
            f"{row.get('id')}: {row.get('reason', 'no evidence row')}"
            for row in rows
            if row.get("status") == "OPEN"
        ]
        if not rows:
            open_reasons = [f"No evidence row for {criterion}"]
        open_lines.append(f"- **{criterion}**: {_escape('; '.join(open_reasons))}")
    open_section = (
        "\n".join(open_lines) if open_lines else "No OPEN acceptance criteria."
    )

    table = [
        "| Criterion | Status | Observed values | Exact command | Artifact paths | Reason |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for criterion, status, rows, reason in ordered:
        table.append(
            f"| {criterion} | {status} | {_observed_text(rows)} | {_commands_text(rows)} | "
            f"{_artifacts_text(rows)} | {reason} |"
        )

    records = (
        suppressions
        if suppressions is not None
        else suppression_records(evidence, evidence_root)
    )
    curation = ""
    if curation_size_bytes is not None:
        mib = curation_size_bytes / (1024 * 1024)
        warning = (
            "\n\n**Warning:** curated output exceeds 100 MB; size is report-only and does not block curation."
            if curation_size_bytes > SIZE_WARNING_BYTES
            else ""
        )
        curation = (
            f"\n\n## Curated size\n\n"
            f"{curation_size_bytes} bytes ({mib:.2f} MiB).{warning}"
        )

    return (
        "## Evidence\n\n"
        f"- Git head: `{_escape(evidence['git_head'])}`\n"
        f"- Command: <code>{_escape(evidence['command'])}</code>\n\n"
        "## OPEN items\n\n"
        f"{open_section}\n\n"
        "## Acceptance criteria\n\n"
        + "\n".join(table)
        + "\n\n## Measurements vs listening judgments\n\n"
        + _notes_section(evidence, evidence_root)
        + "\n\n## Suppressed review renders\n\n"
        + _suppression_section(records)
        + "\n\n## Known limitations\n\n"
        "- **GPU:** GPU acceptance reports only evidence recorded for that step; a CPU check does not establish GPU performance.\n"
        "- **Engine timing source:** engine timing values come from the recorded engine report and driver source. They are not inferred from runner wall time.\n"
        "- **Dummy driver labelling:** evidence from a dummy or software driver must remain labelled as software-only and must not be presented as hardware GPU timing."
        + curation
        + "\n"
    )


def write_report(path: Path, body: str) -> None:
    """Replace only the generated section, preserving report notes around markers."""
    if path.exists():
        existing = path.read_text(encoding="utf-8")
        if START_MARKER in existing and END_MARKER in existing:
            start = existing.index(START_MARKER) + len(START_MARKER)
            end = existing.index(END_MARKER)
            if end < start:
                raise ValueError(f"generated report markers are out of order in {path}")
            rendered = (
                existing[:start] + "\n\n" + body.rstrip() + "\n\n" + existing[end:]
            )
        elif START_MARKER not in existing and END_MARKER not in existing:
            raise ValueError(f"report skeleton is missing generated markers: {path}")
        else:
            raise ValueError(f"report skeleton has only one generated marker: {path}")
    else:
        rendered = f"# Release evidence report\n\n{START_MARKER}\n\n{body.rstrip()}\n\n{END_MARKER}\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(rendered, encoding="utf-8")
    temporary.replace(path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        evidence_path = args.evidence.resolve()
        evidence = load_evidence(evidence_path)
        body = render_report(evidence, evidence_path.parent)
        write_report(args.out, body)
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
        print(f"report: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
