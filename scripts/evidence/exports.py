"""Exercise rights exports against game, pack, unknown, and derived-input cases."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import numpy as np

from tide.common import TideError, read_wav, sha256_file, write_wav
from tide.release import export_bank, verify_export

Doc = dict[str, Any]


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, value: object) -> None:
    path.write_text(
        json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)
        + "\n",
        encoding="utf-8",
    )


def _add(
    checks: list[Doc], name: str, observed: object, expected: object, ok: bool
) -> None:
    checks.append(
        {"name": name, "observed": observed, "expected": expected, "ok": bool(ok)}
    )


def _copy_bank_tree(bank: Path, destination: Path) -> Path:
    shutil.copytree(Path(bank).parent, destination)
    return destination / Path(bank).name


def _allowed_rights(game: str, pack: str, template: object = None) -> Doc:
    rights = dict(template) if isinstance(template, dict) else {}
    rights.setdefault("holder", "Evidence fixture")
    rights.setdefault("license", "Evidence fixture license")
    evidence = rights.get("evidence")
    rights["evidence"] = (
        evidence
        if isinstance(evidence, list) and evidence
        else ["fixture: rights scenario"]
    )
    rights["game"] = game
    rights["pack"] = pack
    return rights


def _source_and_assets(bank: Doc) -> tuple[str | None, list[str], str | None]:
    """Pick an asset/source pair when possible, else a single asset contribution."""
    sources = bank.get("sources", {})
    assets = bank.get("assets", {})
    if isinstance(sources, dict) and isinstance(assets, dict):
        for asset_id, asset in sorted(assets.items()):
            if not isinstance(asset, dict):
                continue
            source_ids = asset.get("source_ids", [])
            if isinstance(source_ids, list):
                for source_id in source_ids:
                    if source_id in sources:
                        related = [
                            candidate_id
                            for candidate_id, candidate in assets.items()
                            if isinstance(candidate, dict)
                            and isinstance(candidate.get("source_ids"), list)
                            and source_id in candidate["source_ids"]
                        ]
                        return source_id, related, asset_id
    if isinstance(assets, dict) and assets:
        asset_id = min(assets)
        return None, [asset_id], asset_id
    return None, [], None


def _set_source_rights(bank_path: Path, source_id: str, game: str, pack: str) -> None:
    bank = _json(bank_path)
    source = bank["sources"][source_id]
    provenance = source.setdefault("provenance", {})
    provenance["rights"] = _allowed_rights(game, pack, provenance.get("rights"))
    _write_json(bank_path, bank)


def _set_asset_rights(
    bank_path: Path, asset_ids: list[str], game: str, pack: str
) -> None:
    bank = _json(bank_path)
    for asset_id in asset_ids:
        asset = bank["assets"][asset_id]
        lineage = asset.get("lineage")
        if not isinstance(lineage, list) or not lineage:
            lineage = [
                {
                    "kind": "synthesis",
                    "origin": "evidence fixture",
                    "input_hashes": [],
                    "settings": {},
                    "tools": {"evidence": "1"},
                    "rights": {},
                }
            ]
            asset["lineage"] = lineage
        for contribution in lineage:
            if isinstance(contribution, dict):
                contribution["rights"] = _allowed_rights(
                    game, pack, contribution.get("rights")
                )
    _write_json(bank_path, bank)


def _add_derived_asset(bank_path: Path) -> tuple[str, str]:
    bank = _json(bank_path)
    assets = bank["assets"]
    first_id = min(assets)
    first = assets[first_id]
    input_path = bank_path.parent / first["path"]
    rate, audio = read_wav(input_path)
    changed = audio.copy()
    changed[0, 0] = float(
        np.clip(changed[0, 0] + 1.0 / 32768.0, -1.0, 32767.0 / 32768.0)
    )
    temporary = bank_path.parent / "audio" / "evidence-derived.wav"
    write_wav(temporary, changed)
    derived_id = sha256_file(temporary)
    derived_path = bank_path.parent / "audio" / f"{derived_id}.wav"
    temporary.replace(derived_path)
    first_contribution = first.get("lineage", [{}])[0] if first.get("lineage") else {}
    rights = (
        first_contribution.get("rights")
        if isinstance(first_contribution, dict)
        else None
    )
    bank["assets"][derived_id] = {
        "path": f"audio/{derived_id}.wav",
        "sha256": derived_id,
        "frames": int(changed.shape[0]),
        "sample_rate": rate,
        "channels": int(changed.shape[1]),
        "codec": "pcm_s16le",
        "source_ids": [],
        "lineage": [
            {
                "kind": "synthesis",
                "origin": "evidence mixed asset",
                "input_hashes": [first_id],
                "settings": {},
                "tools": {"evidence": "1"},
                "rights": _allowed_rights("allow", "allow", rights),
            }
        ],
    }
    cue_id = "evidence_derived_asset"
    suffix = 2
    while cue_id in bank.get("cues", {}):
        cue_id = f"evidence_derived_asset_{suffix}"
        suffix += 1
    bank.setdefault("cues", {})[cue_id] = {
        "id": cue_id,
        "asset_id": derived_id,
        "intent": cue_id,
    }
    _write_json(bank_path, bank)
    return first_id, derived_id


def _derived_asset(bank_path: Path) -> tuple[str, str]:
    bank = _json(bank_path)
    asset_ids = set(bank.get("assets", {}))
    selected: tuple[str, str] | None = None
    for derived_id, asset in sorted(bank.get("assets", {}).items()):
        if not isinstance(asset, dict):
            continue
        for contribution in asset.get("lineage", []):
            if not isinstance(contribution, dict):
                continue
            inputs = contribution.get("input_hashes", [])
            input_asset = (
                next(
                    (
                        value
                        for value in inputs
                        if value in asset_ids and value != derived_id
                    ),
                    None,
                )
                if isinstance(inputs, list)
                else None
            )
            if input_asset is not None:
                selected = (input_asset, derived_id)
                break
        if selected is not None:
            break
    if selected is None:
        return _add_derived_asset(bank_path)

    input_asset, derived_id = selected
    cues = bank.setdefault("cues", {})
    if not any(
        isinstance(cue, dict) and cue.get("asset_id") == derived_id
        for cue in cues.values()
    ):
        cue_id = "evidence_derived_asset"
        suffix = 2
        while cue_id in cues:
            cue_id = f"evidence_derived_asset_{suffix}"
            suffix += 1
        cues[cue_id] = {"id": cue_id, "asset_id": derived_id, "intent": cue_id}
        _write_json(bank_path, bank)
    return input_asset, derived_id


def _tree_files(root: Path) -> set[str]:
    return {
        path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file()
    }


def _expected_export_files(export_root: Path, report: object) -> set[str]:
    if not isinstance(report, dict):
        return {"rights.json"}
    if not (export_root / "bank.json").is_file():
        return {"rights.json"}
    bank = _json(export_root / "bank.json")
    expected = {"bank.json", "rights.json", "provenance.json"}
    expected.update(asset["path"] for asset in bank.get("assets", {}).values())
    expected.update(scene["trace"] for scene in bank.get("scenes", {}).values())
    return expected


def demonstrate(bank: Path, work: Path) -> Doc:
    """Run eight real use-specific exports and verify their exact output contents."""
    bank = Path(bank)
    work = Path(work)
    workspace = work / "evidence"
    if workspace.exists():
        shutil.rmtree(workspace)
    input_root = workspace / "inputs"
    input_root.mkdir(parents=True)
    output = workspace / "out"

    bank_document = _json(bank)
    if not isinstance(bank_document, dict):
        setup_checks: list[Doc] = []
        _add(
            setup_checks,
            "scenario_setup",
            type(bank_document).__name__,
            "bank JSON object",
            False,
        )
        return {"status": "failed", "checks": setup_checks}
    source_id, dependent_assets, chosen_asset = _source_and_assets(bank_document)
    if chosen_asset is None:
        empty_checks: list[Doc] = []
        _add(
            empty_checks,
            "scenario_setup",
            "bank has no asset to use in rights scenarios",
            "at least one asset",
            False,
        )
        return {"status": "failed", "checks": empty_checks}
    scenarios: dict[str, dict[str, Any]] = {
        "original": {
            "affected": [],
            "expected_game": [],
            "expected_pack_absent": [],
            "expected_both_absent": [],
        },
        "game_only": {
            "affected": dependent_assets,
            "expected_game": dependent_assets,
            "expected_pack_absent": dependent_assets,
            "expected_both_absent": [],
        },
        "unknown": {
            "affected": dependent_assets,
            "expected_game": [],
            "expected_pack_absent": [],
            "expected_both_absent": dependent_assets,
        },
        "derived_input_excluded": {
            "affected": [],
            "expected_game": [],
            "expected_pack_absent": [],
            "expected_both_absent": [],
        },
    }
    copied: dict[str, Path] = {}
    for name in scenarios:
        copied[name] = _copy_bank_tree(bank, input_root / name)

    if source_id is not None:
        _set_source_rights(copied["game_only"], source_id, "allow", "deny")
        _set_source_rights(copied["unknown"], source_id, "unknown", "unknown")
    elif chosen_asset is not None:
        _set_asset_rights(copied["game_only"], dependent_assets, "allow", "deny")
        _set_asset_rights(copied["unknown"], dependent_assets, "unknown", "unknown")

    input_asset, derived_asset = _derived_asset(copied["derived_input_excluded"])
    _set_asset_rights(copied["derived_input_excluded"], [input_asset], "deny", "deny")
    _set_asset_rights(
        copied["derived_input_excluded"], [derived_asset], "allow", "allow"
    )
    scenarios["derived_input_excluded"]["affected"] = [input_asset, derived_asset]
    scenarios["derived_input_excluded"]["expected_both_absent"] = [
        input_asset,
        derived_asset,
    ]

    checks: list[Doc] = []
    runs: list[Doc] = []
    for scenario_name, scenario in scenarios.items():
        for use in ("game", "pack"):
            input_bank = copied[scenario_name]
            export_root = output / "exports" / use
            run: Doc = {"scenario": scenario_name, "use": use}
            blocked = False
            report_path: Path | None = None
            try:
                exported = export_bank(input_bank, output, use)
                exported_bank = Path(exported["bank"])
                report_path = Path(exported["report"])
            except TideError as error:
                if error.code != "RIGHTS_BLOCKED":
                    run["export_error"] = error.as_dict()
                    report_path = (
                        export_root / "rights.json"
                        if (export_root / "rights.json").is_file()
                        else None
                    )
                    run["verification"] = None
                    run["verification_ok"] = False
                else:
                    blocked = True
                    report_path = Path(error.path)
                    run["blocked"] = error.code
                    run["verification"] = None
                    run["verification_ok"] = False
            else:
                try:
                    run["verification"] = verify_export(exported_bank, use)
                    run["verification_ok"] = run["verification"].get("valid") is True
                except TideError as error:
                    run["verification_error"] = error.as_dict()
                    run["verification"] = None
                    run["verification_ok"] = False
                    # A game export that dropped assets leaves its scene incomplete: a
                    # designed refusal (ARC-010), recorded as blocked.
                    if error.path.endswith("#/incomplete_scenes") and use == "game":
                        blocked = True
                        run["blocked"] = "INCOMPLETE_SCENES"

            report = _json(report_path) if report_path is not None else {}
            included = report.get("included", []) if isinstance(report, dict) else []
            excluded = report.get("excluded", []) if isinstance(report, dict) else []
            included_ids = set(included) if isinstance(included, list) else set()
            excluded_ids = (
                {row.get("asset_id") for row in excluded if isinstance(row, dict)}
                if isinstance(excluded, list)
                else set()
            )
            affected_events = (
                report.get("affected_events", []) if isinstance(report, dict) else []
            )
            run.update(
                {
                    "included_count": len(included_ids),
                    "excluded_count": len(excluded_ids),
                    "affected_events": affected_events,
                    "included": sorted(included_ids),
                    "excluded_asset_ids": sorted(
                        asset_id
                        for asset_id in excluded_ids
                        if isinstance(asset_id, str)
                    ),
                    "blocked": run.get("blocked", None),
                }
            )
            actual_files = _tree_files(export_root) if export_root.exists() else set()
            expected_files = _expected_export_files(export_root, report)
            exact_tree_ok = actual_files == expected_files
            run["export_files"] = sorted(actual_files)
            run["exact_file_set_ok"] = exact_tree_ok
            runs.append(run)

            _add(
                checks,
                f"{scenario_name}_{use}_verify",
                run["verification"],
                "verified export, RIGHTS_BLOCKED or INCOMPLETE_SCENES refusal",
                run["verification_ok"] or blocked,
            )
            _add(
                checks,
                f"{scenario_name}_{use}_file_set",
                sorted(actual_files),
                sorted(expected_files),
                exact_tree_ok,
            )
            if scenario_name == "game_only":
                expected_ids = (
                    scenario["expected_game"]
                    if use == "game"
                    else scenario["expected_pack_absent"]
                )
                membership_ok = all(
                    asset_id in included_ids
                    if use == "game"
                    else asset_id not in included_ids
                    for asset_id in expected_ids
                )
                _add(
                    checks,
                    f"game_only_{use}_rights",
                    sorted(included_ids & set(expected_ids)),
                    sorted(expected_ids) if use == "game" else [],
                    membership_ok,
                )
            elif scenario_name == "unknown":
                absent_ids = set(scenario["expected_both_absent"])
                absent_ok = not (included_ids & absent_ids)
                _add(
                    checks,
                    f"unknown_{use}_rights",
                    sorted(included_ids & absent_ids),
                    [],
                    absent_ok,
                )
            elif scenario_name == "derived_input_excluded":
                absent_ids = set(scenario["expected_both_absent"])
                absent_ok = not (included_ids & absent_ids) and absent_ids.issubset(
                    excluded_ids
                )
                _add(
                    checks,
                    f"derived_input_{use}_rights",
                    {
                        "included": sorted(included_ids & absent_ids),
                        "excluded": sorted(excluded_ids & absent_ids),
                    },
                    {"included": [], "excluded": sorted(absent_ids)},
                    absent_ok,
                )

    return {
        "status": "verified" if all(check["ok"] for check in checks) else "failed",
        "checks": checks,
        "runs": runs,
    }
