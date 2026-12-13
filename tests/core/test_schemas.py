"""Schema package data loads and per-kind validation reports JSON pointers."""

import copy

from tide.schemas import KINDS, load_schema, schema_errors, validate_document

CUE = {"version": 1, "kind": "cue", "id": "tone", "intent": "test tone", "frames": 4800, "seed": 1,
       "layers": [{"type": "osc", "offset_frame": 0, "frames": 4800, "gain_db": -6, "attack_frames": 10,
                   "release_frames": 10, "wave": "sine", "hz": 440}]}


def test_schema_is_packaged_and_covers_every_kind():
    assert set(load_schema()["$defs"]) >= set(KINDS)


def test_valid_document_passes():
    validate_document(CUE, "cues/tone.json")


def test_error_path_is_json_pointer_with_file():
    bad = copy.deepcopy(CUE)
    bad["layers"][0]["hz"] = 0
    (err,) = schema_errors(bad, "cues/tone.json")
    assert err.path == "cues/tone.json#/layers/0/hz" and err.code == "INVALID_DOCUMENT"


def test_unknown_kind_and_version():
    assert schema_errors({"kind": "zzz", "version": 1}, "f.json")[0].path == "f.json#/kind"
    assert schema_errors({**CUE, "version": 2}, "f.json")[0].code == "UNSUPPORTED_VERSION"
    assert schema_errors([], "f.json")[0].code == "INVALID_DOCUMENT"


def test_unknown_key_rejected():
    assert schema_errors({**CUE, "extra": 1}, "f.json")
