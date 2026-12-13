"""T2 acceptance: validate_score accepts the fixture and rejects each defect with code and pointer."""

from __future__ import annotations

import music_fixtures as fx
import pytest

from tide.common import TideError
from tide.music import validate_score


def check(score: dict, records: dict | None = None) -> None:
    validate_score(
        score,
        records=fx.records() if records is None else records,
        buses=fx.BUSES,
        events=fx.EVENTS,
    )


def test_the_fixture_with_sampler_and_performance_is_valid():
    check(fx.base_score())
    check(fx.with_sampler_and_performance(fx.base_score()))


def mutate(fn):
    def apply(score):
        fn(score)
        return score

    return apply


def _set(path, value):
    def apply(score):
        node = score
        for key in path[:-1]:
            node = node[key]
        node[path[-1]] = value

    return apply


def _full(score):
    return fx.with_sampler_and_performance(score)


CASES = [
    ("meter_denominator", _set(["meter"], [4, 3]), "INVALID_DOCUMENT", "/meter"),
    (
        "tempo_not_from_zero",
        _set(["tempo", 0, "tick"], 5),
        "INVALID_DOCUMENT",
        "/tempo/0/tick",
    ),
    (
        "harmony_not_from_zero",
        _set(["harmony", 0, "tick"], 960),
        "INVALID_DOCUMENT",
        "/harmony/0/tick",
    ),
    (
        "harmony_unordered",
        _set(["harmony", 2, "tick"], 100),
        "INVALID_DOCUMENT",
        "/harmony/2/tick",
    ),
    (
        "length_not_whole_bars",
        _set(["length_ticks"], 12 * 3840 + 960),
        "INVALID_DOCUMENT",
        "/length_ticks",
    ),
    (
        "section_gap",
        _set(["sections", 1, "start_tick"], 8 * 3840 + 3840),
        "INVALID_DOCUMENT",
        "/sections/1/start_tick",
    ),
    (
        "section_off_bar",
        _set(["sections", 0, "end_tick"], 8 * 3840 - 960),
        "INVALID_DOCUMENT",
        "/sections/0/end_tick",
    ),
    (
        "sections_short_of_length",
        _set(["sections", 1, "end_tick"], 11 * 3840),
        "INVALID_DOCUMENT",
        "/sections/1/end_tick",
    ),
    (
        "duplicate_section",
        _set(["sections", 1, "id"], "shore"),
        "INVALID_DOCUMENT",
        "/sections/1/id",
    ),
    (
        "unknown_bus",
        _set(["stems", "score", "bus"], "reverb"),
        "BAD_ROUTE",
        "/stems/score/bus",
    ),
    (
        "no_level_zero_stem",
        _set(["stems", "score", "min_level"], 1),
        "INVALID_DOCUMENT",
        "/stems",
    ),
    (
        "unknown_motif",
        _set(["stems", "score", "parts", 0, "motif"], "nope"),
        "BAD_REFERENCE",
        "/stems/score/parts/0/motif",
    ),
    (
        "unknown_instrument",
        _set(["stems", "score", "parts", 0, "instrument"], "nope"),
        "BAD_REFERENCE",
        "/stems/score/parts/0/instrument",
    ),
    (
        "unknown_patch",
        _set(["instruments", "harp", "patch"], "kazoo"),
        "INVALID_DOCUMENT",
        "/instruments/harp/patch",
    ),
    (
        "unknown_setting",
        _set(["instruments", "harp", "settings"], {"nope": 1}),
        "INVALID_DOCUMENT",
        "/instruments/harp/settings/nope",
    ),
    (
        "setting_out_of_range",
        _set(["instruments", "harp", "settings"], {"decay_s": 9999}),
        "INVALID_DOCUMENT",
        "/instruments/harp/settings/decay_s",
    ),
    (
        "setting_wrong_type",
        _set(["instruments", "harp", "settings"], {"decay_s": "long"}),
        "INVALID_DOCUMENT",
        "/instruments/harp/settings/decay_s",
    ),
    (
        "unknown_articulation",
        _set(["motifs", "theme", "notes", 0, "articulation"], "buzz"),
        "INVALID_DOCUMENT",
        "/motifs/theme/notes/0/articulation",
    ),
    (
        "motif_note_outside_motif",
        _set(["motifs", "theme", "notes", 3, "duration_ticks"], 5000),
        "INVALID_DOCUMENT",
        "/motifs/theme/notes/3/duration_ticks",
    ),
    (
        "placement_past_end",
        _set(["stems", "score", "parts", 2, "tick"], 11 * 3840 + 960),
        "INVALID_DOCUMENT",
        "/stems/score/parts/2",
    ),
    (
        "note_crosses_section_end",
        _set(["stems", "score", "parts", 1, "tick"], 7 * 3840 + 2400),
        "INVALID_DOCUMENT",
        "/stems/score/parts/1",
    ),
    (
        "unplayable_pitch",
        _set(["stems", "score", "parts", 0, "transpose_st"], 96),
        "INVALID_DOCUMENT",
        "/stems/score/parts/0",
    ),
    (
        "transition_unknown_section",
        _set(["transitions", 0, "from"], "nowhere"),
        "BAD_REFERENCE",
        "/transitions/0/from",
    ),
    (
        "transition_unknown_stinger",
        _set(["transitions", 0, "stinger_event_id"], "nothing"),
        "BAD_REFERENCE",
        "/transitions/0/stinger_event_id",
    ),
    (
        "transition_duplicate_pair",
        lambda s: s["transitions"].append(dict(s["transitions"][0])),
        "INVALID_DOCUMENT",
        "/transitions/2",
    ),
    (
        "transition_to_itself",
        _set(["transitions", 1, "to"], "beyond"),
        "INVALID_DOCUMENT",
        "/transitions/1",
    ),
]

FULL_CASES = [
    (
        "sampler_without_source",
        lambda s: s["instruments"]["bell"].pop("source_id"),
        "MISSING_SOURCE",
        "/instruments/bell/source_id",
    ),
    (
        "sampler_unknown_source",
        _set(["instruments", "bell", "source_id"], "c3" * 32),
        "MISSING_SOURCE",
        "/instruments/bell/source_id",
    ),
    (
        "sampler_without_root",
        lambda s: s["instruments"]["bell"].pop("root_midi"),
        "INVALID_DOCUMENT",
        "/instruments/bell/root_midi",
    ),
    (
        "performance_unknown_source",
        _set(["stems", "crest", "performances", 0, "source_id"], "c3" * 32),
        "MISSING_SOURCE",
        "/stems/crest/performances/0/source_id",
    ),
    (
        "performance_past_native_end",
        _set(
            ["stems", "crest", "performances", 0, "end_native"],
            4 * fx.SAMPLE_RATE_NATIVE + 2,
        ),
        "INVALID_DOCUMENT",
        "/stems/crest/performances/0/end_native",
    ),
    (
        "performance_past_timeline",
        _set(["stems", "crest", "performances", 0, "tick"], 11 * 3840 + 3000),
        "INVALID_DOCUMENT",
        "/stems/crest/performances/0/tick",
    ),
    (
        "performance_crosses_section_end",
        _set(["stems", "crest", "performances", 0, "tick"], 7 * 3840 + 2880),
        "INVALID_DOCUMENT",
        "/stems/crest/performances/0/tick",
    ),
]


@pytest.mark.parametrize("name,edit,code,pointer", CASES, ids=[c[0] for c in CASES])
def test_defect_is_reported_with_code_and_pointer(name, edit, code, pointer):
    score = fx.base_score()
    edit(score)
    with pytest.raises(TideError) as exc:
        check(score)
    assert exc.value.code == code
    assert pointer in exc.value.path and exc.value.path.startswith("score:causeway")
    assert exc.value.message and exc.value.hint


@pytest.mark.parametrize(
    "name,edit,code,pointer", FULL_CASES, ids=[c[0] for c in FULL_CASES]
)
def test_source_defect_is_reported_with_code_and_pointer(name, edit, code, pointer):
    score = _full(fx.base_score())
    edit(score)
    with pytest.raises(TideError) as exc:
        check(score)
    assert exc.value.code == code
    assert pointer in exc.value.path and exc.value.hint


@pytest.mark.parametrize("end_native", [1, 95_999, 77_777])
def test_any_native_length_is_accepted_without_divisibility_rules(end_native):
    score = _full(fx.base_score())
    score["stems"]["crest"]["performances"][0]["end_native"] = end_native
    check(score)


def test_a_44k_performance_of_awkward_length_is_valid():
    score = fx.base_score()
    score["stems"]["crest"]["performances"] = [
        {
            "source_id": fx.SID_44K,
            "start_native": 1,
            "end_native": 44_099,
            "tick": 3 * 3840,
            "gain_db": 0,
        }
    ]
    check(score)


def test_validation_does_not_mutate_the_score():
    score = _full(fx.base_score())
    import copy

    before = copy.deepcopy(score)
    check(score)
    assert score == before
