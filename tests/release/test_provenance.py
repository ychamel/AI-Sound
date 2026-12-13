"""Provenance summaries reflect only the roots retained in a projected bank."""

from copy import deepcopy

from tide.release.provenance import build_provenance


def test_build_provenance_sorts_asset_references_and_summarizes_first_contribution():
    first = {
        "kind": "recording",
        "rights": {
            "holder": "Artist A",
            "license": "CC-BY",
            "attribution": "Recorded by Artist A",
        },
    }
    second = {
        "kind": "synthesis",
        "rights": {
            "holder": "Artist B",
            "license": "Internal",
            "attribution": "Second contribution",
        },
    }
    bank = {
        "use": "pack",
        "assets": {
            "asset-a": {
                "source_ids": ["source-z", "source-a", "source-z"],
                "lineage": [first, second],
            },
            "asset-b": {"source_ids": [], "lineage": [second]},
        },
        "sources": {
            "source-z": {"provenance": second, "parents": ["source-a"]},
            "source-a": {"provenance": first, "parents": []},
        },
        "cues": {
            "cue-z": {"asset_id": "asset-a"},
            "cue-b": {"asset_id": "asset-b"},
            "cue-a": {"asset_id": "asset-a"},
        },
        "events": {
            "event-z": {"takes": [{"cue_id": "cue-z"}], "start_cue_id": "cue-b"},
            "event-a": {"takes": [{"cue_id": "cue-a"}]},
        },
        "scores": {
            "score-z": {"stems": {"stem-z": {"asset_id": "asset-a"}}},
            "score-a": {"stems": {"stem-a": {"asset_id": "asset-a"}}},
        },
    }
    original = deepcopy(bank)

    provenance = build_provenance(bank)

    assert provenance == {
        "version": 1,
        "use": "pack",
        "assets": {
            "asset-a": {
                "cue_ids": ["cue-a", "cue-z"],
                "event_ids": ["event-a", "event-z"],
                "score_ids": ["score-a", "score-z"],
                "source_ids": ["source-a", "source-z"],
                "lineage": [first, second],
                "rights_summary": {
                    "holder": "Artist A",
                    "license": "CC-BY",
                    "attribution": "Recorded by Artist A",
                },
            },
            "asset-b": {
                "cue_ids": ["cue-b"],
                "event_ids": ["event-z"],
                "score_ids": [],
                "source_ids": [],
                "lineage": [second],
                "rights_summary": {
                    "holder": "Artist B",
                    "license": "Internal",
                    "attribution": "Second contribution",
                },
            },
        },
        "sources": {
            "source-a": {"provenance": first, "parents": []},
            "source-z": {"provenance": second, "parents": ["source-a"]},
        },
    }
    assert bank == original
