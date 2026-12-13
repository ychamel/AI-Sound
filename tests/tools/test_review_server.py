"""Real-socket behavior tests for the review server and notes API."""

from __future__ import annotations

import hashlib
import json
import os
import struct
import urllib.error
import urllib.parse
import urllib.request
import wave
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from tide.common import TideError
from tide.common.hashing import digest
from tide.review.server import ReviewServer, start

_FRAMES = 4800
_SAMPLE_RATE = 48_000
_LAYER_ORDER = ("score", "pulse", "ambience", "steps", "gate")


def _write_wav(path: Path, amplitude: int, frames: int = _FRAMES) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    stereo_frame = struct.pack("<hh", amplitude, -amplitude)
    with wave.open(str(path), "wb") as audio:
        audio.setnchannels(2)
        audio.setsampwidth(2)
        audio.setframerate(_SAMPLE_RATE)
        audio.writeframes(stereo_frame * frames)


def _build_review(
    directory: Path,
    *,
    profiles: tuple[str, ...] = ("A", "B"),
    layers: tuple[str, ...] = _LAYER_ORDER,
    frames: int = _FRAMES,
    sample_rate: int = _SAMPLE_RATE,
    salt: int = 0,
) -> Path:
    """Write a compact review whose mix and layer files have distinct hashes."""
    directory.mkdir(parents=True, exist_ok=True)
    profile_docs: dict[str, dict[str, Any]] = {}
    for profile_index, name in enumerate(profiles):
        layer_files: dict[str, str] = {}
        amplitudes: list[int] = []
        for layer_index, layer in enumerate(layers):
            relative = f"{name}/{layer}.wav"
            amplitude = 100 + salt * 17 + profile_index * 100 + layer_index * 10
            _write_wav(directory / relative, amplitude, frames)
            layer_files[layer] = relative
            amplitudes.append(amplitude)
        mix_relative = f"{name}/mix.wav"
        _write_wav(directory / mix_relative, sum(amplitudes), frames)
        profile_docs[name] = {"mix": mix_relative, "layers": layer_files}

    review_path = directory / "review.json"
    review_path.write_text(
        json.dumps(
            {
                "version": 1,
                "target": "test-review",
                "sample_rate": sample_rate,
                "frames": frames,
                "markers": [{"frame": 24, "label": "test marker"}],
                "profiles": profile_docs,
                "metrics": "comparison.json",
            }
        ),
        encoding="utf-8",
    )
    return review_path


@contextmanager
def _running(review: Path, other: Path | None = None) -> Iterator[ReviewServer]:
    server = start(review, other)
    try:
        yield server
    finally:
        server.shutdown()


def _request(
    server: ReviewServer,
    path: str,
    *,
    method: str = "GET",
    payload: object | None = None,
    headers: Mapping[str, str] | None = None,
) -> tuple[int, Any, bytes]:
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        f"{server.url}{path.lstrip('/')}",
        data=data,
        method=method,
        headers=dict(headers or {}),
    )
    try:
        response = urllib.request.urlopen(request, timeout=5)
    except urllib.error.HTTPError as error:
        response = error
    with response:
        return response.getcode(), response.headers, response.read()


def _json_request(
    server: ReviewServer,
    path: str,
    *,
    method: str = "GET",
    payload: object | None = None,
    headers: Mapping[str, str] | None = None,
) -> tuple[int, Any, Any]:
    status, response_headers, body = _request(
        server, path, method=method, payload=payload, headers=headers
    )
    return status, response_headers, json.loads(body)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _note(
    *,
    frame: int = 120,
    profile: str = "A",
    layer: str | None = None,
    text: str = "The transition is abrupt.",
    author: str = "listener",
    kind: str = "listener",
) -> dict[str, object]:
    note: dict[str, object] = {
        "frame": frame,
        "profile": profile,
        "text": text,
        "author": author,
        "kind": kind,
    }
    if layer is not None:
        note["layer"] = layer
    return note


def _expected_id(note: Mapping[str, object], index: int) -> str:
    identity = "|".join(
        (
            str(note["frame"]),
            str(note["profile"]),
            str(note.get("layer") or ""),
            str(note["text"]),
            str(note["author"]),
            str(note["kind"]),
            str(index),
        )
    )
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()[:10]


def test_manifest_hashes_audio_and_refreshes_only_after_a_wav_changes(
    tmp_path: Path,
) -> None:
    review = _build_review(tmp_path / "review")
    with _running(review) as server:
        status, headers, manifest = _json_request(server, "/api/manifest")
        assert status == 200
        assert headers.get_content_type() == "application/json"
        assert headers["Cache-Control"] == "no-store"
        assert manifest["version"] == 1
        assert manifest["target"] == "test-review"
        assert manifest["sample_rate"] == _SAMPLE_RATE
        assert manifest["frames"] == _FRAMES
        assert manifest["paired"] is False
        assert manifest["layer_order"] == list(_LAYER_ORDER)
        assert manifest["markers"] == [{"frame": 24, "label": "test marker"}]
        assert [variant["id"] for variant in manifest["variants"]] == ["A", "B"]
        assert [variant["profile"] for variant in manifest["variants"]] == ["A", "B"]
        assert manifest["has_diagnostics"] is False
        assert manifest["has_metrics"] is False
        assert (
            manifest["revision"]
            == digest(
                {key: value for key, value in manifest.items() if key != "revision"}
            )[:12]
        )

        for variant in manifest["variants"]:
            slot = variant["slot"]
            mix = variant["mix"]
            relative_mix = f"{variant['profile']}/mix.wav"
            assert mix["sha256"] == _sha256(review.parent / relative_mix)
            assert mix["url"].startswith(f"/files/{slot}/{relative_mix}?")
            mix_query = urllib.parse.parse_qs(urllib.parse.urlsplit(mix["url"]).query)
            assert mix_query["v"] == [mix["sha256"][:12]]
            assert list(variant["layers"]) == list(_LAYER_ORDER)
            for layer, entry in variant["layers"].items():
                path = review.parent / f"{variant['profile']}/{layer}.wav"
                assert entry["sha256"] == _sha256(path)
                layer_query = urllib.parse.parse_qs(
                    urllib.parse.urlsplit(entry["url"]).query
                )
                assert layer_query["v"] == [entry["sha256"][:12]]

        _, _, stable = _json_request(server, "/api/manifest")
        assert stable == manifest

        changed_path = review.parent / "A/score.wav"
        before = changed_path.stat()
        _write_wav(changed_path, amplitude=3456)
        os.utime(
            changed_path,
            ns=(before.st_atime_ns, before.st_mtime_ns + 1_000_000_000),
        )
        _, _, refreshed = _json_request(server, "/api/manifest")

        before_score = manifest["variants"][0]["layers"]["score"]
        after_score = refreshed["variants"][0]["layers"]["score"]
        assert after_score["sha256"] != before_score["sha256"]
        before_url = urllib.parse.urlsplit(before_score["url"])
        after_url = urllib.parse.urlsplit(after_score["url"])
        assert after_url.query != before_url.query
        assert refreshed["revision"] != manifest["revision"]


def test_paired_manifest_selects_named_defaults_and_first_profile_fallbacks(
    tmp_path: Path,
) -> None:
    primary = _build_review(tmp_path / "primary", profiles=("P", "A"), salt=1)
    other = _build_review(tmp_path / "other", profiles=("X", "B"), salt=2)
    with _running(primary, other) as server:
        _, _, manifest = _json_request(server, "/api/manifest")
        assert manifest["paired"] is True
        assert [variant["id"] for variant in manifest["variants"]] == ["A", "B"]
        assert [variant["slot"] for variant in manifest["variants"]] == ["a", "b"]
        assert [variant["profile"] for variant in manifest["variants"]] == ["A", "B"]
        assert all(
            variant["mix"]["url"].startswith(f"/files/{slot}/")
            for variant, slot in zip(manifest["variants"], ("a", "b"), strict=True)
        )

    primary = _build_review(tmp_path / "fallback-primary", profiles=("P", "Q"), salt=3)
    other = _build_review(tmp_path / "fallback-other", profiles=("X", "Y"), salt=4)
    with _running(primary, other) as server:
        _, _, manifest = _json_request(server, "/api/manifest")
        assert [variant["profile"] for variant in manifest["variants"]] == ["P", "X"]


@pytest.mark.parametrize(
    ("other_options", "mismatch"),
    [
        ({"sample_rate": 44_100}, "sample_rate"),
        ({"frames": _FRAMES + 1}, "frames"),
        ({"layers": _LAYER_ORDER[:-1] + ("extra",)}, "layer keys"),
    ],
)
def test_incompatible_pairing_is_refused(
    tmp_path: Path, other_options: dict[str, Any], mismatch: str
) -> None:
    primary = _build_review(tmp_path / "primary")
    other = _build_review(tmp_path / "other", **other_options)

    with pytest.raises(TideError) as captured:
        start(primary, other)

    assert captured.value.code == "INVALID_INPUT"
    assert captured.value.path == str(other.resolve())
    assert mismatch in captured.value.message


def test_file_route_rejects_traversal_and_symlink_escape(tmp_path: Path) -> None:
    review = _build_review(tmp_path / "review")
    outside = tmp_path / "outside.wav"
    _write_wav(outside, amplitude=42)
    link = review.parent / "escape.wav"
    try:
        link.symlink_to(outside)
    except OSError as exc:
        pytest.skip(f"symlinks are unavailable: {exc}")

    with _running(review) as server:
        for path in (
            "/files/a/../../x",
            "/files/a/%2e%2e/%2e%2e/outside.wav",
            "/files/a/escape.wav",
        ):
            status, _, payload = _json_request(server, path)
            assert status == 404
            assert payload["error"]["code"] == "MISSING_SOURCE"


def test_foreign_host_header_is_forbidden(tmp_path: Path) -> None:
    review = _build_review(tmp_path / "review")
    with _running(review) as server:
        status, _, payload = _json_request(
            server, "/api/manifest", headers={"Host": "example.com"}
        )

    assert status == 403
    assert payload["error"]["code"] == "INVALID_INPUT"


def test_notes_round_trip_conflict_refresh_restart_and_audio_hashes(
    tmp_path: Path,
) -> None:
    review = _build_review(tmp_path / "review")
    first_note = _note(text="The mix is abrupt.")
    layer_note = _note(
        frame=240,
        layer="score",
        text="The score stem jumps.",
        author="reviewer",
        kind="critique",
    )
    request_notes = [first_note, layer_note]
    with _running(review) as server:
        status, _, empty = _json_request(server, "/api/notes")
        assert status == 200
        assert empty == {"version": 1, "revision": "0", "notes": []}

        status, _, saved = _json_request(
            server,
            "/api/notes",
            method="PUT",
            payload={"base_revision": "0", "notes": request_notes},
        )
        assert status == 200
        assert saved["revision"] == digest(saved["notes"])[:12]
        assert [note["id"] for note in saved["notes"]] == [
            _expected_id(first_note, 0),
            _expected_id(layer_note, 1),
        ]
        assert saved["notes"][0]["audio_sha256"] == _sha256(review.parent / "A/mix.wav")
        assert saved["notes"][1]["audio_sha256"] == _sha256(
            review.parent / "A/score.wav"
        )
        assert (review.parent / "notes.json").is_file()

        conflict_status, _, conflict = _json_request(
            server,
            "/api/notes",
            method="PUT",
            payload={"base_revision": "0", "notes": []},
        )
        assert conflict_status == 409
        assert conflict["error"]["code"] == "NOTES_CONFLICT"
        assert conflict["current"] == saved
        _, _, original_manifest = _json_request(server, "/api/manifest")
        audio = review.parent / "A/mix.wav"
        before = audio.stat()
        _write_wav(audio, amplitude=6789)
        os.utime(audio, ns=(before.st_atime_ns, before.st_mtime_ns + 1_000_000_000))
        _, _, refreshed_manifest = _json_request(server, "/api/manifest")
        assert refreshed_manifest["revision"] != original_manifest["revision"]
        _, _, after_refresh = _json_request(server, "/api/notes")
        assert after_refresh == saved

    with _running(review) as restarted:
        _, _, after_restart = _json_request(restarted, "/api/notes")
        assert after_restart == saved


def test_empty_put_materializes_notes_with_digest_revision(tmp_path: Path) -> None:
    review = _build_review(tmp_path / "review")
    with _running(review) as server:
        _, _, initial = _json_request(server, "/api/notes")
        assert initial["revision"] == "0"
        status, _, saved = _json_request(
            server,
            "/api/notes",
            method="PUT",
            payload={"base_revision": "0", "notes": []},
        )
        assert status == 200
        assert saved == {"version": 1, "revision": digest([])[:12], "notes": []}
        assert (review.parent / "notes.json").is_file()
        _, _, fetched = _json_request(server, "/api/notes")
        assert fetched == saved


@pytest.mark.parametrize(
    ("invalid", "field"),
    [
        ({"frame": _FRAMES + 1}, "frame"),
        ({"kind": "model"}, "kind"),
        ({"profile": "missing"}, "profile"),
        ({"layer": "missing"}, "layer"),
    ],
)
def test_invalid_notes_return_field_paths(
    tmp_path: Path, invalid: dict[str, object], field: str
) -> None:
    review = _build_review(tmp_path / "review")
    valid = _note(frame=3, text="valid first row")
    invalid_note = _note(frame=4, text="invalid second row")
    invalid_note.update(invalid)
    with _running(review) as server:
        status, _, payload = _json_request(
            server,
            "/api/notes",
            method="PUT",
            payload={"base_revision": "0", "notes": [valid, invalid_note]},
        )

    assert status == 400
    assert payload["error"]["path"] == f"/notes/1/{field}"


def test_server_disambiguates_missing_and_duplicate_supplied_ids(
    tmp_path: Path,
) -> None:
    review = _build_review(tmp_path / "review")
    generated_note = _note(frame=20, text="generated collision")
    colliding_id = _expected_id(generated_note, 1)
    notes = [
        {**_note(frame=19, text="explicit collision"), "id": colliding_id},
        generated_note,
        {**_note(frame=20, text="third collision"), "id": colliding_id},
        {**_note(frame=21, text="first supplied duplicate"), "id": "duplicate"},
        {**_note(frame=22, text="second supplied duplicate"), "id": "duplicate"},
        {**_note(frame=23, text="suffix duplicate"), "id": "duplicate-2"},
    ]
    with _running(review) as server:
        status, _, saved = _json_request(
            server,
            "/api/notes",
            method="PUT",
            payload={"base_revision": "0", "notes": notes},
        )

    assert status == 200
    assert [note["id"] for note in saved["notes"]] == [
        colliding_id,
        f"{colliding_id}-2",
        f"{colliding_id}-3",
        "duplicate",
        "duplicate-2",
        "duplicate-2-2",
    ]


def test_paired_b_notes_hash_other_review_but_all_notes_stay_primary(
    tmp_path: Path,
) -> None:
    primary = _build_review(tmp_path / "primary", profiles=("P", "Q"), salt=1)
    other = _build_review(tmp_path / "other", profiles=("X", "Y"), salt=2)
    notes = [
        _note(frame=10, profile="A", text="primary profile default"),
        _note(frame=11, profile="B", text="paired profile default"),
    ]

    with _running(primary, other) as server:
        _, _, manifest = _json_request(server, "/api/manifest")
        assert [variant["profile"] for variant in manifest["variants"]] == ["P", "X"]
        status, _, saved = _json_request(
            server,
            "/api/notes",
            method="PUT",
            payload={"base_revision": "0", "notes": notes},
        )

    assert status == 200
    assert saved["notes"][0]["audio_sha256"] == _sha256(primary.parent / "P/mix.wav")
    assert saved["notes"][1]["audio_sha256"] == _sha256(other.parent / "X/mix.wav")
    assert (primary.parent / "notes.json").is_file()
    assert not (other.parent / "notes.json").exists()


def test_diagnostics_and_metrics_are_missing_then_served_when_present(
    tmp_path: Path,
) -> None:
    review = _build_review(tmp_path / "review")
    with _running(review) as server:
        for route in ("/api/diagnostics", "/api/metrics"):
            status, _, payload = _json_request(server, route)
            assert status == 404
            assert payload["error"]["code"] == "MISSING_SOURCE"

        diagnostics = {"version": 1, "source": "diagnostics"}
        metrics = {"version": 1, "source": "metrics"}
        (review.parent / "diagnostics").mkdir()
        (review.parent / "diagnostics" / "diagnostics.json").write_text(
            json.dumps(diagnostics), encoding="utf-8"
        )
        (review.parent / "comparison.json").write_text(
            json.dumps(metrics), encoding="utf-8"
        )

        _, _, served_diagnostics = _json_request(server, "/api/diagnostics")
        _, _, served_metrics = _json_request(server, "/api/metrics")
        _, _, manifest = _json_request(server, "/api/manifest")

    assert served_diagnostics == diagnostics
    assert served_metrics == metrics
    assert manifest["has_diagnostics"] is True
    assert manifest["has_metrics"] is True


def test_server_uses_only_loopback_bind_addresses(tmp_path: Path) -> None:
    review = _build_review(tmp_path / "review")

    with pytest.raises(TideError) as captured:
        start(review, host="0.0.0.0")
    assert captured.value.code == "INVALID_INPUT"
    assert captured.value.path == "/host"

    with _running(review) as server:
        bound_host, bound_port = server._httpd.socket.getsockname()[:2]
        assert bound_host == "127.0.0.1"
        assert bound_port == server.port
        assert server.url.startswith("http://127.0.0.1:")
        status, _, _ = _request(server, "/api/manifest")
        assert status == 200
