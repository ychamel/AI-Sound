"""Generate the deterministic review banks used by the release rights cases."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
CASE_NAMES = (
    "original_both",
    "game_only_license",
    "unknown_rights",
    "missing_evidence",
    "derived_mix",
    "model_unverified",
    "score_with_excluded_stinger",
    "unrelated_roots",
)


def _use(
    assets: list[str],
    events: list[str],
    scenes: list[str],
    excluded: dict[str, str] | None = None,
    incomplete_scenes: list[str] | None = None,
    scores: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "assets": sorted(assets),
        "events": sorted(events),
        "scenes": sorted(scenes),
        "scores": sorted(scores or []),
        "excluded": dict(sorted((excluded or {}).items())),
        "incomplete_scenes": sorted(incomplete_scenes or []),
    }


def _add_root(
    builder: Any,
    asset_name: str,
    cue_id: str,
    event_id: str,
    *,
    rights_: dict[str, Any] | None = None,
    sources: list[str] | None = None,
    inputs: list[str] | None = None,
    lineage: list[dict[str, Any]] | None = None,
) -> str:
    asset_id = builder.asset(
        asset_name,
        sources=sources,
        inputs=inputs,
        rights_=rights_,
        lineage=lineage,
    )
    builder.cue(cue_id, asset_id)
    builder.event(event_id, [cue_id])
    return asset_id


def _write_case(
    root: Path,
    builder: Any,
    asset_names: dict[str, str],
    game: dict[str, Any],
    pack: dict[str, Any],
) -> None:
    builder.write()
    expected = {
        "names": dict(sorted(asset_names.items())),
        "game": game,
        "pack": pack,
    }
    (root / "expected.json").write_text(
        json.dumps(expected, sort_keys=True, indent=2) + "\n", encoding="utf-8"
    )


def _write_live_only_case(
    builder_factory: Any,
    output_root: Path,
    case_name: str,
    safe_asset_name: str,
    excluded_asset_name: str,
    excluded_cue_id: str,
    excluded_event_id: str,
    reason_code: str,
    *,
    rights_: dict[str, Any] | None = None,
    lineage: list[dict[str, Any]] | None = None,
) -> None:
    """Keep a scene trace independent from one excluded, live-only event."""
    case_root = output_root / case_name
    builder = builder_factory(case_root)
    safe_asset = _add_root(builder, safe_asset_name, "safe_cue", "safe_event")
    excluded_asset = _add_root(
        builder,
        excluded_asset_name,
        excluded_cue_id,
        excluded_event_id,
        rights_=rights_,
        lineage=lineage,
    )
    builder.scene("replay", [("safe_event", safe_asset)])
    expectation = _use(
        [safe_asset_name],
        ["safe_event"],
        ["replay"],
        {excluded_asset_name: reason_code},
        ["replay"],
    )
    _write_case(
        case_root,
        builder,
        {safe_asset_name: safe_asset, excluded_asset_name: excluded_asset},
        expectation,
        expectation,
    )


def build_cases(output_root: Path) -> None:
    """Recreate every bank and its independent, named expectation data."""
    fixture_path = PROJECT_ROOT / "tests" / "release"
    if str(fixture_path) not in sys.path:
        sys.path.insert(0, str(fixture_path))
    from bankfx import BankBuilder, contribution, rights

    output_root.mkdir(parents=True, exist_ok=True)
    for case_name in CASE_NAMES:
        case_path = output_root / case_name
        if case_path.exists():
            shutil.rmtree(case_path)
    readme_path = output_root / "README.md"
    if readme_path.exists():
        readme_path.unlink()

    case_root = output_root / "original_both"
    builder = BankBuilder(case_root)
    original = _add_root(builder, "original", "original_cue", "original_event")
    builder.scene("replay", [("original_event", original)])
    _write_case(
        case_root,
        builder,
        {"original": original},
        _use(["original"], ["original_event"], ["replay"]),
        _use(["original"], ["original_event"], ["replay"]),
    )

    case_root = output_root / "game_only_license"
    builder = BankBuilder(case_root)
    original = _add_root(builder, "original", "original_cue", "original_event")
    licensed_source = builder.source(
        "licensed recording",
        rights_=rights(
            game="allow",
            pack="deny",
            license="Game distribution only; no sample redistribution",
        ),
    )
    licensed = _add_root(
        builder,
        "licensed_cue",
        "licensed_cue",
        "licensed_event",
        sources=[licensed_source],
    )
    builder.scene("replay", [("original_event", original)])
    _write_case(
        case_root,
        builder,
        {"original": original, "licensed_cue": licensed},
        _use(
            ["original", "licensed_cue"],
            ["original_event", "licensed_event"],
            ["replay"],
        ),
        _use(
            ["original"],
            ["original_event"],
            ["replay"],
            {"licensed_cue": "RIGHTS_DENY"},
            ["replay"],
        ),
    )

    _write_live_only_case(
        BankBuilder,
        output_root,
        "unknown_rights",
        "original",
        "unknown_rights",
        "unknown_cue",
        "unknown_event",
        "RIGHTS_UNKNOWN",
        rights_=rights(game="unknown", pack="unknown"),
    )
    _write_live_only_case(
        BankBuilder,
        output_root,
        "missing_evidence",
        "original",
        "missing_evidence",
        "missing_cue",
        "missing_event",
        "EVIDENCE_MISSING",
        rights_=rights(evidence=[]),
    )

    case_root = output_root / "derived_mix"
    builder = BankBuilder(case_root)
    original = _add_root(builder, "original", "original_cue", "original_event")
    licensed_source = builder.source(
        "licensed source",
        rights_=rights(
            game="allow",
            pack="deny",
            license="Game distribution only; no sample redistribution",
        ),
    )
    game_only = _add_root(
        builder,
        "game_only_input",
        "game_only_cue",
        "game_only_event",
        sources=[licensed_source],
    )
    unknown = _add_root(
        builder,
        "unknown_input",
        "unknown_cue",
        "unknown_event",
        rights_=rights(game="unknown", pack="unknown"),
    )
    game_mix = _add_root(
        builder,
        "mix_game_only",
        "mix_game_only_cue",
        "mix_game_only_event",
        inputs=[original, game_only],
    )
    unknown_mix = _add_root(
        builder,
        "mix_unknown",
        "mix_unknown_cue",
        "mix_unknown_event",
        inputs=[original, unknown],
    )
    builder.scene("replay", [("original_event", original)])
    _write_case(
        case_root,
        builder,
        {
            "original": original,
            "game_only_input": game_only,
            "unknown_input": unknown,
            "mix_game_only": game_mix,
            "mix_unknown": unknown_mix,
        },
        _use(
            ["original", "game_only_input", "mix_game_only"],
            ["original_event", "game_only_event", "mix_game_only_event"],
            ["replay"],
            {
                "unknown_input": "RIGHTS_UNKNOWN",
                "mix_unknown": "INPUT_EXCLUDED",
            },
            ["replay"],
        ),
        _use(
            ["original"],
            ["original_event"],
            ["replay"],
            {
                "game_only_input": "RIGHTS_DENY",
                "unknown_input": "RIGHTS_UNKNOWN",
                "mix_game_only": "INPUT_EXCLUDED",
                "mix_unknown": "INPUT_EXCLUDED",
            },
            ["replay"],
        ),
    )

    _write_live_only_case(
        BankBuilder,
        output_root,
        "model_unverified",
        "original",
        "model_output",
        "model_cue",
        "model_event",
        "MODEL_UNVERIFIED",
        lineage=[
            contribution(
                "model",
                rights_=rights(),
                model="Fixture model",
                prompt="A short airy tone",
                seed=41,
            )
        ],
    )

    case_root = output_root / "score_with_excluded_stinger"
    builder = BankBuilder(case_root)
    original = _add_root(builder, "original", "original_cue", "original_event")
    stem = _add_root(builder, "score_stem", "stem_cue", "stem_event")
    stinger = _add_root(
        builder,
        "excluded_stinger",
        "stinger_cue",
        "stinger_event",
        rights_=rights(game="unknown", pack="unknown"),
    )
    builder.score("score", {"bed": stem}, stinger="stinger_event")
    builder.scene("replay", [("original_event", original)], score="score")
    _write_case(
        case_root,
        builder,
        {
            "original": original,
            "score_stem": stem,
            "excluded_stinger": stinger,
        },
        _use(
            ["original", "score_stem"],
            ["original_event", "stem_event"],
            [],
            {"excluded_stinger": "RIGHTS_UNKNOWN"},
            ["replay"],
        ),
        _use(
            ["original", "score_stem"],
            ["original_event", "stem_event"],
            [],
            {"excluded_stinger": "RIGHTS_UNKNOWN"},
            ["replay"],
        ),
    )

    _write_live_only_case(
        BankBuilder,
        output_root,
        "unrelated_roots",
        "unrelated_original",
        "live_only_unknown",
        "live_only_cue",
        "live_only_event",
        "RIGHTS_UNKNOWN",
        rights_=rights(game="unknown", pack="unknown"),
    )

    (output_root / "README.md").write_text(
        """# Release rights cases

These small review banks are generated by `scripts/make_rights_cases.py`. Each case
contains deterministic 4,800-frame WAVs, source `bank.json`, scene traces, and an
`expected.json` keyed by asset name. The expected data covers both `game` and `pack`.
`incomplete_scenes` records the ARC-010 result when any authored event is excluded,
including a live-only event absent from an otherwise intact trace.

| Case | Permission behavior |
| --- | --- |
| `original_both` | An original contribution explicitly allows game and pack use. |
| `game_only_license` | A licensed native source permits game distribution but denies pack redistribution. |
| `unknown_rights` | Unknown permissions exclude only their dependent event and asset. |
| `missing_evidence` | An allow decision without a holder, license, and evidence is rejected. |
| `derived_mix` | Derived assets inherit restrictions from game-only or unknown inputs. |
| `model_unverified` | A model contribution without a concrete revision is excluded. |
| `score_with_excluded_stinger` | An excluded stinger removes its score and the scene using that score. |
| `unrelated_roots` | A live-only event is excluded while an unrelated cue, event, and intact trace survive. |

Run `python scripts/make_rights_cases.py` from the repository root to recreate the tree.
""",
        encoding="utf-8",
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        default=PROJECT_ROOT / "examples" / "rights",
        help="directory to replace with the generated cases",
    )
    args = parser.parse_args()
    build_cases(args.output)


if __name__ == "__main__":
    main()
