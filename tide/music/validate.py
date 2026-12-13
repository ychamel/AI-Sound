"""Semantic validation of one score document (schema validity is checked by the caller)."""

from __future__ import annotations

from typing import Any

from tide.common import SAMPLE_RATE, TideError
from tide.music.clock import bar_ticks, beat_ticks, tick_to_frame
from tide.music.instruments import ARTICULATIONS, validate_instrument
from tide.music.notes import stem_notes

Doc = dict[str, Any]


def _score_path(score: Doc, pointer: str) -> str:
    return f"score:{score.get('id', '?')}#{pointer}"


def _pointer_token(value: str) -> str:
    return value.replace("~", "~0").replace("/", "~1")


def _invalid(
    score: Doc, pointer: str, message: str, hint: str, code: str = "INVALID_DOCUMENT"
) -> TideError:
    return TideError(code, _score_path(score, pointer), message, hint)


def _validate_timeline_entries(score: Doc, field: str) -> None:
    entries = score[field]
    for index, entry in enumerate(entries):
        tick = entry["tick"]
        if index == 0 and tick != 0:
            raise _invalid(
                score,
                f"/{field}/0/tick",
                f"first {field} entry has tick {tick!r}",
                "Set the first entry's tick to 0.",
            )
        if index > 0 and tick <= entries[index - 1]["tick"]:
            previous = entries[index - 1]["tick"]
            raise _invalid(
                score,
                f"/{field}/{index}/tick",
                f"tick {tick!r} is not greater than the previous tick {previous!r}",
                "Use strictly increasing ticks.",
            )


def _validate_sections(score: Doc, ticks_per_bar: int) -> None:
    sections = score["sections"]
    seen: set[str] = set()
    for index, section in enumerate(sections):
        section_id = section["id"]
        if section_id in seen:
            raise _invalid(
                score,
                f"/sections/{index}/id",
                f"section id {section_id!r} is duplicated",
                "Give every section a unique id.",
            )
        seen.add(section_id)

    for index, section in enumerate(sections):
        for field in ("start_tick", "end_tick"):
            tick = section[field]
            if tick % ticks_per_bar != 0:
                raise _invalid(
                    score,
                    f"/sections/{index}/{field}",
                    f"tick {tick!r} is not on a bar boundary",
                    "Move the section boundary to a whole bar.",
                )

    if sections[0]["start_tick"] != 0:
        raise _invalid(
            score,
            "/sections/0/start_tick",
            f"first section starts at tick {sections[0]['start_tick']!r}",
            "Start the first section at tick 0.",
        )
    for index in range(1, len(sections)):
        start_tick = sections[index]["start_tick"]
        previous_end = sections[index - 1]["end_tick"]
        if start_tick != previous_end:
            raise _invalid(
                score,
                f"/sections/{index}/start_tick",
                f"section starts at tick {start_tick!r}, after previous end {previous_end!r}",
                "Make sections contiguous by matching each start to the previous end.",
            )

    length_ticks = score["length_ticks"]
    if sections[-1]["end_tick"] != length_ticks:
        raise _invalid(
            score,
            f"/sections/{len(sections) - 1}/end_tick",
            f"last section ends at tick {sections[-1]['end_tick']!r}, not score length {length_ticks!r}",
            "Extend the last section to the score length.",
        )
    for index, section in enumerate(sections):
        if section["start_tick"] >= section["end_tick"]:
            raise _invalid(
                score,
                f"/sections/{index}/end_tick",
                f"section starts at {section['start_tick']!r} and ends at {section['end_tick']!r}",
                "Set the section end after its start.",
            )


def _validate_motifs(score: Doc) -> None:
    motifs = score["motifs"]
    for motif_id, motif in motifs.items():
        for note_index, note in enumerate(motif["notes"]):
            articulation = note["articulation"]
            if articulation not in ARTICULATIONS:
                raise _invalid(
                    score,
                    f"/motifs/{_pointer_token(motif_id)}/notes/{note_index}/articulation",
                    f"unknown articulation {articulation!r}",
                    "Choose one of: " + ", ".join(ARTICULATIONS) + ".",
                )
    for motif_id, motif in motifs.items():
        for note_index, note in enumerate(motif["notes"]):
            note_end = note["tick"] + note["duration_ticks"]
            if note_end > motif["ticks"]:
                raise _invalid(
                    score,
                    f"/motifs/{_pointer_token(motif_id)}/notes/{note_index}/duration_ticks",
                    f"note ends at tick {note_end!r}, beyond motif length {motif['ticks']!r}",
                    "Shorten the note or extend the motif.",
                )


def _validate_stem_notes(score: Doc, stem_id: str, stem: Doc) -> None:
    expanded = stem_notes(score, stem_id)
    by_location = {
        (note["part_index"], note["note_index"]): note for note in expanded
    }
    sections = {section["id"]: section for section in score["sections"]}
    for part_index, part in enumerate(stem["parts"]):
        motif = score["motifs"][part["motif"]]
        for note_index, motif_note in enumerate(motif["notes"]):
            note = by_location[(part_index, note_index)]
            end_tick = note["tick"] + motif_note["duration_ticks"]
            section_id = note["section"]
            if (
                section_id is None
                or end_tick > sections[section_id]["end_tick"]
                or end_tick > score["length_ticks"]
            ):
                raise _invalid(
                    score,
                    f"/stems/{_pointer_token(stem_id)}/parts/{part_index}",
                    f"note {note_index} at tick {note['tick']} with pitch {note['midi']} does not fit within one section and the score",
                    "Move the part or shorten its motif notes so each note stays inside its section and score.",
                )
            if not 0 <= note["midi"] <= 127:
                raise _invalid(
                    score,
                    f"/stems/{_pointer_token(stem_id)}/parts/{part_index}",
                    f"note {note_index} at tick {note['tick']} resolves to pitch {note['midi']}",
                    "Transpose the part or change its harmony so every pitch is in MIDI range 0..127.",
                )


def _missing_source(score: Doc, pointer: str, source_id: object) -> TideError:
    return _invalid(
        score,
        pointer,
        f"source {source_id!r} is missing or unusable",
        "Use a registered source with valid sample rate, frame count, and channel count.",
        "MISSING_SOURCE",
    )


def _validate_performances(
    score: Doc, stem_id: str, performances: list[Doc], records: dict[str, Doc]
) -> None:
    for index, performance in enumerate(performances):
        base = f"/stems/{_pointer_token(stem_id)}/performances/{index}"
        source_id = performance["source_id"]
        if source_id not in records:
            raise _missing_source(score, base + "/source_id", source_id)

        record = records[source_id]
        if not isinstance(record, dict):
            raise _missing_source(score, base + "/source_id", source_id)
        rate = record.get("sample_rate")
        record_frames = record.get("frames")
        channels = record.get("channels")
        if (
            type(rate) is not int
            or rate <= 0
            or type(record_frames) is not int
            or record_frames < 0
            or type(channels) is not int
            or channels <= 0
        ):
            raise _missing_source(score, base + "/source_id", source_id)

        start_native = performance["start_native"]
        end_native = performance["end_native"]
        if not 0 <= start_native < end_native <= record_frames:
            raise _invalid(
                score,
                base + "/end_native",
                f"native range [{start_native!r}, {end_native!r}) exceeds source frames {record_frames!r}",
                "Use a non-empty native range within the source frame count.",
            )
        if channels > 2:
            raise _invalid(
                score,
                base + "/source_id",
                f"source {source_id!r} has {channels} channels",
                "Use a mono or stereo source for a performance.",
            )

        native_length = end_native - start_native
        # Integer arithmetic implements floor(length * rate + 1/2) exactly.
        placed_frames = (2 * native_length * SAMPLE_RATE + rate) // (2 * rate)
        start_frame = tick_to_frame(score, performance["tick"])
        end_frame = start_frame + placed_frames
        if end_frame > tick_to_frame(score, score["length_ticks"]):
            raise _invalid(
                score,
                base + "/tick",
                f"performance at tick {performance['tick']!r} ends at frame {end_frame}, after the score",
                "Move the performance earlier or use a shorter native range.",
            )

        section = next(
            (
                section
                for section in score["sections"]
                if section["start_tick"] <= performance["tick"] < section["end_tick"]
            ),
            None,
        )
        if section is None or end_frame > tick_to_frame(score, section["end_tick"]):
            raise _invalid(
                score,
                base + "/tick",
                f"performance at tick {performance['tick']!r} ends outside its section",
                "Move the performance or shorten its native range to fit its section.",
            )


def validate_score(
    score: Doc,
    *,
    records: dict[str, Doc],
    buses: list[str],
    events: list[str],
) -> None:
    """Raise TideError for the first semantic defect; return None when the score is renderable."""
    try:
        beat_ticks(score)
    except TideError as error:
        if error.path.endswith("#/meter"):
            raise TideError(
                error.code,
                error.path,
                f"invalid meter {score.get('meter')!r}: {error.message}",
                error.hint,
            ) from error
        raise
    _validate_timeline_entries(score, "tempo")
    _validate_timeline_entries(score, "harmony")

    ticks_per_bar = bar_ticks(score)
    length_ticks = score["length_ticks"]
    if length_ticks % ticks_per_bar != 0:
        raise _invalid(
            score,
            "/length_ticks",
            f"length {length_ticks!r} is not a whole number of bars ({ticks_per_bar} ticks per bar)",
            "Set the score length to a whole number of bars.",
        )

    _validate_sections(score, ticks_per_bar)

    for instrument_id, instrument in score["instruments"].items():
        try:
            validate_instrument(instrument_id, instrument, records)
        except TideError as error:
            path = error.path
            if path.startswith("#"):
                path = f"score:{score.get('id', '?')}" + path
            raise TideError(error.code, path, error.message, error.hint) from error

    _validate_motifs(score)

    stems = score["stems"]
    for stem_id, stem in stems.items():
        if stem["bus"] not in buses:
            raise _invalid(
                score,
                f"/stems/{_pointer_token(stem_id)}/bus",
                f"unknown bus {stem['bus']!r}",
                "Choose a bus from the bank's configured buses.",
                "BAD_ROUTE",
            )
    if not any(stem["min_level"] == 0 for stem in stems.values()):
        raise _invalid(
            score,
            "/stems",
            "no stem has min_level 0",
            "Set at least one stem's min_level to 0.",
        )

    instruments = score["instruments"]
    motifs = score["motifs"]
    for stem_id, stem in stems.items():
        for part_index, part in enumerate(stem["parts"]):
            if part["motif"] not in motifs:
                raise _invalid(
                    score,
                    f"/stems/{_pointer_token(stem_id)}/parts/{part_index}/motif",
                    f"unknown motif {part['motif']!r}",
                    "Use an id from the score's motifs object.",
                    "BAD_REFERENCE",
                )
            if part["instrument"] not in instruments:
                raise _invalid(
                    score,
                    f"/stems/{_pointer_token(stem_id)}/parts/{part_index}/instrument",
                    f"unknown instrument {part['instrument']!r}",
                    "Use an id from the score's instruments object.",
                    "BAD_REFERENCE",
                )
        _validate_stem_notes(score, stem_id, stem)
        _validate_performances(score, stem_id, stem["performances"], records)

    section_ids = {section["id"] for section in score["sections"]}
    transition_pairs: set[tuple[str, str]] = set()
    for index, transition in enumerate(score["transitions"]):
        source = transition["from"]
        target = transition["to"]
        if source not in section_ids:
            raise _invalid(
                score,
                f"/transitions/{index}/from",
                f"unknown section {source!r}",
                "Use an id from the score's sections.",
                "BAD_REFERENCE",
            )
        if target not in section_ids:
            raise _invalid(
                score,
                f"/transitions/{index}/to",
                f"unknown section {target!r}",
                "Use an id from the score's sections.",
                "BAD_REFERENCE",
            )
        if source == target:
            raise _invalid(
                score,
                f"/transitions/{index}",
                f"transition from {source!r} targets the same section",
                "Choose two different section ids.",
            )
        pair = (source, target)
        if pair in transition_pairs:
            raise _invalid(
                score,
                f"/transitions/{index}",
                f"transition pair {pair!r} is duplicated",
                "Keep each from/to pair unique.",
            )
        transition_pairs.add(pair)
        stinger = transition.get("stinger_event_id")
        if stinger is not None and stinger not in events:
            raise _invalid(
                score,
                f"/transitions/{index}/stinger_event_id",
                f"unknown stinger event {stinger!r}",
                "Use an id from the bank's events.",
                "BAD_REFERENCE",
            )
