"""Verify exported bank trees independently of the export operation."""

from __future__ import annotations

import hashlib
import json
import struct
from pathlib import Path
from typing import Any, NoReturn

from tide.common import TideError, read_wav
from tide.release import bankio, closure

Doc = dict[str, Any]


def verify_export(bank: Path, use: str) -> Doc:
    """Verify an exported tree and return its asset count and intended use."""
    bank_path = Path(bank)
    if use not in ("game", "pack"):
        raise TideError(
            "INVALID_INPUT",
            f"{bank_path}#/use",
            f"Unknown use {use!r}",
            "Choose game or pack.",
        )

    try:
        document = bankio.read_bank(bank_path)
    except TideError as exc:
        _fail(exc.path, exc.message, exc.hint)

    if document.get("use") != use:
        _fail(
            f"{bank_path}#/use",
            f"bank use {document.get('use')!r} does not match requested use {use!r}",
        )

    assets = _mapping(document["assets"], f"{bank_path}#/assets", "assets")
    sources = _mapping(document["sources"], f"{bank_path}#/sources", "sources")
    cues = _mapping(document["cues"], f"{bank_path}#/cues", "cues")
    events = _mapping(document["events"], f"{bank_path}#/events", "events")
    scores = _mapping(document["scores"], f"{bank_path}#/scores", "scores")
    scenes = _mapping(document["scenes"], f"{bank_path}#/scenes", "scenes")
    mix = _mapping(document["mix"], f"{bank_path}#/mix", "mix")

    root = bank_path.parent
    rights_path = root / "rights.json"
    rights = _read_json(rights_path)
    if rights.get("version") != 1:
        _fail(
            f"{rights_path}#/version",
            f"unsupported rights report version {rights.get('version')!r}",
        )
    if rights.get("use") != use:
        _fail(
            f"{rights_path}#/use",
            f"rights use {rights.get('use')!r} does not match {use!r}",
        )
    bank_hash = hashlib.sha256(bank_path.read_bytes()).hexdigest()
    if rights.get("included") != sorted(assets):
        _fail(
            f"{rights_path}#/included", "included must equal the sorted bank asset IDs"
        )
    if use == "game" and rights.get("incomplete_scenes") != []:
        _fail(
            f"{rights_path}#/incomplete_scenes",
            f"game export has incomplete scenes: {rights.get('incomplete_scenes')!r}",
        )

    expected_files = {"bank.json", "rights.json", "provenance.json"}
    for asset_id, asset_value in assets.items():
        asset_path = f"{bank_path}#/assets/{asset_id}"
        asset = _mapping(asset_value, asset_path, "asset")
        expected_audio = f"audio/{asset_id}.wav"
        if asset.get("path") != expected_audio:
            _fail(f"{asset_path}/path", f"asset path must be {expected_audio!r}")
        expected_files.add(expected_audio)
    for scene_id, scene_value in scenes.items():
        scene_path = f"{bank_path}#/scenes/{scene_id}"
        scene = _mapping(scene_value, scene_path, "scene")
        expected_trace = f"traces/{scene_id}.json"
        if scene.get("trace") != expected_trace:
            _fail(f"{scene_path}/trace", f"trace path must be {expected_trace!r}")
        expected_files.add(expected_trace)

    actual_files = {
        path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file()
    }
    extra_files = sorted(actual_files - expected_files)
    if extra_files:
        _fail(str(root / extra_files[0]), "unexpected file in export tree")
    missing_files = sorted(expected_files - actual_files)
    if missing_files:
        _fail(str(root / missing_files[0]), "required export file is missing")

    audio_frames: dict[str, int] = {}
    for asset_id, asset_value in sorted(assets.items()):
        asset_path = f"{bank_path}#/assets/{asset_id}"
        asset = _mapping(asset_value, asset_path, "asset")
        audio_path = root / "audio" / f"{asset_id}.wav"
        try:
            audio_bytes = audio_path.read_bytes()
        except OSError as exc:
            _fail(str(audio_path), f"cannot read audio file: {exc.strerror}")
        actual_hash = hashlib.sha256(audio_bytes).hexdigest()
        if asset.get("sha256") != actual_hash or asset.get("sha256") != asset_id:
            _fail(
                f"{asset_path}/sha256",
                f"audio/{asset_id}.wav bytes do not match the asset hash",
            )

        try:
            sample_rate, channels, bits, pcm = _pcm_header(audio_bytes)
        except ValueError as exc:
            _fail(str(audio_path), str(exc), "Re-export 48 kHz stereo PCM16 audio.")
        if (sample_rate, channels, bits) != (48_000, 2, 16):
            _fail(
                str(audio_path),
                f"WAV header is {sample_rate} Hz, {channels} channel(s), {bits}-bit; expected 48000 Hz stereo PCM16",
            )
        if len(pcm) % 4:
            _fail(str(audio_path), "PCM data does not contain complete stereo frames")
        frames = len(pcm) // 4
        if type(asset.get("frames")) is not int or asset["frames"] != frames:
            _fail(
                f"{asset_path}/frames",
                f"asset frames {asset.get('frames')!r} do not match decoded frames {frames}",
            )
        try:
            decoded_rate, decoded = read_wav(audio_path)
        except TideError as exc:
            _fail(
                str(audio_path),
                exc.message,
                "Re-export a decodable 48 kHz stereo PCM16 WAV.",
            )
        if (
            decoded_rate != 48_000
            or decoded.ndim != 2
            or decoded.shape[1] != 2
            or len(decoded) != frames
        ):
            _fail(
                str(audio_path),
                "decoded audio is not 48 kHz stereo with the declared frame count",
            )
        if _has_clipping_run(pcm):
            _fail(
                str(audio_path),
                f"asset {asset_id} has hard clipping: at least four consecutive full-scale PCM16 samples in one channel",
            )
        audio_frames[asset_id] = frames

    buses = _mapping(mix.get("buses"), f"{bank_path}#/mix/buses", "buses")
    referenced_assets: set[str] = set()
    for cue_id, cue_value in cues.items():
        cue_path = f"{bank_path}#/cues/{cue_id}"
        cue = _mapping(cue_value, cue_path, "cue")
        asset_id = _require_reference(
            cue.get("asset_id"), assets, f"{cue_path}/asset_id", "asset"
        )
        referenced_assets.add(asset_id)
        if "loop" in cue:
            loop = cue["loop"]
            if (
                not isinstance(loop, list)
                or len(loop) != 2
                or type(loop[0]) is not int
                or type(loop[1]) is not int
                or not 0 <= loop[0] < loop[1] <= audio_frames[asset_id]
            ):
                _fail(
                    f"{cue_path}/loop",
                    f"invalid loop bounds {loop!r} for {audio_frames[asset_id]} frames",
                )

    for event_id, event_value in events.items():
        event_path = f"{bank_path}#/events/{event_id}"
        event = _mapping(event_value, event_path, "event")
        if event.get("bus") not in buses:
            _fail(
                f"{event_path}/bus",
                f"event bus {event.get('bus')!r} is missing from mix.buses",
            )
        takes = event.get("takes")
        if not isinstance(takes, list):
            _fail(f"{event_path}/takes", "event takes must be a list")
        for index, take_value in enumerate(takes):
            take_path = f"{event_path}/takes/{index}"
            take = _mapping(take_value, take_path, "take")
            _require_reference(take.get("cue_id"), cues, f"{take_path}/cue_id", "cue")
        for field in ("start_cue_id", "release_cue_id"):
            if field in event:
                _require_reference(event[field], cues, f"{event_path}/{field}", "cue")

    for score_id, score_value in scores.items():
        score_path = f"{bank_path}#/scores/{score_id}"
        score = _mapping(score_value, score_path, "score")
        stems = _mapping(score.get("stems"), f"{score_path}/stems", "stems")
        for stem_id, stem_value in stems.items():
            stem_path = f"{score_path}/stems/{stem_id}"
            stem = _mapping(stem_value, stem_path, "stem")
            asset_id = _require_reference(
                stem.get("asset_id"), assets, f"{stem_path}/asset_id", "asset"
            )
            referenced_assets.add(asset_id)
            if stem.get("bus") not in buses:
                _fail(
                    f"{stem_path}/bus",
                    f"stem bus {stem.get('bus')!r} is missing from mix.buses",
                )
        transitions = score.get("transitions", [])
        if not isinstance(transitions, list):
            _fail(f"{score_path}/transitions", "score transitions must be a list")
        for index, transition_value in enumerate(transitions):
            transition_path = f"{score_path}/transitions/{index}"
            transition = _mapping(transition_value, transition_path, "transition")
            if "stinger_event_id" in transition:
                _require_reference(
                    transition["stinger_event_id"],
                    events,
                    f"{transition_path}/stinger_event_id",
                    "event",
                )

    profiles = _mapping(mix.get("profiles"), f"{bank_path}#/mix/profiles", "profiles")
    for profile_id, ducks in profiles.items():
        profile_path = f"{bank_path}#/mix/profiles/{profile_id}"
        if not isinstance(ducks, list):
            _fail(profile_path, "duck profile must be a list")
        for index, duck_value in enumerate(ducks):
            duck_path = f"{profile_path}/{index}"
            duck = _mapping(duck_value, duck_path, "duck")
            _require_reference(
                duck.get("trigger"), events, f"{duck_path}/trigger", "event"
            )

    for scene_id, scene_value in sorted(scenes.items()):
        scene_path = f"{bank_path}#/scenes/{scene_id}"
        scene = _mapping(scene_value, scene_path, "scene")
        trace_path = root / "traces" / f"{scene_id}.json"
        try:
            trace_bytes = trace_path.read_bytes()
        except OSError as exc:
            _fail(str(trace_path), f"cannot read trace: {exc.strerror}")
        if hashlib.sha256(trace_bytes).hexdigest() != scene.get("trace_sha256"):
            _fail(
                f"{scene_path}/trace_sha256",
                f"trace bytes of traces/{scene_id}.json do not match trace_sha256",
            )
        try:
            trace = json.loads(trace_bytes.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            _fail(str(trace_path), f"invalid trace JSON: {exc}")
        if not isinstance(trace, dict):
            _fail(str(trace_path), "trace must contain a JSON object")
        if trace.get("scene_id") != scene_id:
            _fail(
                f"{trace_path}#/scene_id",
                f"trace scene_id {trace.get('scene_id')!r} does not match {scene_id!r}",
            )
        _check_music_reference(
            scene.get("music"), scores, f"{scene_path}/music/score_id"
        )
        _check_music_reference(
            trace.get("music"), scores, f"{trace_path}#/music/score_id"
        )
        _check_trace_references(trace, events, cues, assets, scores, trace_path)

    if rights.get("bank_sha256") != bank_hash:
        _fail(
            f"{rights_path}#/bank_sha256", "bank_sha256 does not match bank.json bytes"
        )

    orphan_assets = sorted(set(assets) - referenced_assets)
    if orphan_assets:
        _fail(
            f"{bank_path}#/assets/{orphan_assets[0]}",
            "asset is not referenced by a cue or score stem",
        )

    try:
        decisions = closure.decide_assets(document, use)
    except TideError as exc:
        _fail(exc.path, exc.message, exc.hint)
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        _fail(
            f"{bank_path}#/assets", f"cannot evaluate rights and lineage closure: {exc}"
        )

    needed_sources = {
        source_id
        for decision in decisions.values()
        for source_id in decision.source_ids
    }
    orphan_sources = sorted(set(sources) - needed_sources)
    if orphan_sources:
        _fail(
            f"{bank_path}#/sources/{orphan_sources[0]}",
            "source is not required by any asset or its ancestors",
        )

    for asset_id, decision in sorted(decisions.items()):
        if not decision.allowed:
            reasons = "; ".join(reason.text() for reason in decision.reasons)
            _fail(
                f"{bank_path}#/assets/{asset_id}",
                f"asset is not allowed for {use}: {reasons}",
            )

    return {"valid": True, "assets": len(assets), "use": use}


def _read_json(path: Path) -> Doc:
    try:
        value = bankio.read_json(path)
    except TideError as exc:
        _fail(exc.path, exc.message, exc.hint)
    if not isinstance(value, dict):
        _fail(str(path), "JSON document must contain an object")
    return value


def _mapping(value: object, path: str, label: str) -> Doc:
    if not isinstance(value, dict):
        _fail(path, f"{label} must be an object")
    return value


def _require_reference(value: object, records: Doc, path: str, label: str) -> str:
    if not isinstance(value, str) or value not in records:
        _fail(path, f"{label} reference {value!r} does not resolve")
    return value


def _check_music_reference(value: object, scores: Doc, path: str) -> None:
    if value is None:
        return
    music = _mapping(value, path.rsplit("/", 1)[0], "music reference")
    _require_reference(music.get("score_id"), scores, path, "score")


def _check_trace_references(
    trace: Doc, events: Doc, cues: Doc, assets: Doc, scores: Doc, path: Path
) -> None:
    plays = trace.get("plays", [])
    if not isinstance(plays, list):
        _fail(f"{path}#/plays", "trace plays must be a list")
    for index, play_value in enumerate(plays):
        play_path = f"{path}#/plays/{index}"
        play = _mapping(play_value, play_path, "play")
        event_id = _require_reference(
            play.get("event_id"), events, f"{play_path}/event_id", "event"
        )
        event = events[event_id]
        takes = event.get("takes", [])
        take_by_id = {take.get("id"): take for take in takes if isinstance(take, dict)}
        take_id = play.get("take_id")
        take = None
        if take_id is not None:
            if not isinstance(take_id, str) or take_id not in take_by_id:
                _fail(
                    f"{play_path}/take_id",
                    f"take reference {take_id!r} does not resolve in event {event_id!r}",
                )
            take = take_by_id[take_id]
        cue_id = play.get("cue_id")
        if cue_id is not None:
            _require_reference(cue_id, cues, f"{play_path}/cue_id", "cue")
        if take is not None:
            take_cue = take.get("cue_id")
            _require_reference(take_cue, cues, f"{play_path}/take_id", "take cue")
            if cue_id is not None and cue_id != take_cue:
                _fail(
                    f"{play_path}/cue_id",
                    f"cue {cue_id!r} does not match event take {take_id!r}",
                )
            cue_id = take_cue
        asset_id = play.get("asset_id")
        if asset_id is not None:
            _require_reference(asset_id, assets, f"{play_path}/asset_id", "asset")
            if cue_id is not None and cues[cue_id].get("asset_id") != asset_id:
                _fail(
                    f"{play_path}/asset_id",
                    f"asset {asset_id!r} does not match cue {cue_id!r}",
                )

    decisions = trace.get("decisions", [])
    if not isinstance(decisions, list):
        _fail(f"{path}#/decisions", "trace decisions must be a list")
    for index, decision_value in enumerate(decisions):
        decision_path = f"{path}#/decisions/{index}"
        decision = _mapping(decision_value, decision_path, "decision")
        for field, records, label in (
            ("event_id", events, "event"),
            ("stinger_event_id", events, "event"),
            ("score_id", scores, "score"),
            ("cue_id", cues, "cue"),
            ("asset_id", assets, "asset"),
        ):
            if field in decision:
                _require_reference(
                    decision[field], records, f"{decision_path}/{field}", label
                )

    actions = trace.get("actions", [])
    if not isinstance(actions, list):
        _fail(f"{path}#/actions", "trace actions must be a list")
    for index, action_value in enumerate(actions):
        action_path = f"{path}#/actions/{index}"
        action = _mapping(action_value, action_path, "action")
        if action.get("op") in ("play", "stop", "update"):
            _require_reference(
                action.get("event_id"), events, f"{action_path}/event_id", "event"
            )
        for field, records, label in (
            ("cue_id", cues, "cue"),
            ("asset_id", assets, "asset"),
            ("score_id", scores, "score"),
        ):
            if field in action:
                _require_reference(
                    action[field], records, f"{action_path}/{field}", label
                )


def _pcm_header(data: bytes) -> tuple[int, int, int, bytes]:
    if len(data) < 12 or data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise ValueError("not a RIFF/WAVE file")
    riff_end = struct.unpack_from("<I", data, 4)[0] + 8
    if riff_end < 12 or riff_end > len(data):
        raise ValueError("RIFF length exceeds the file size")
    position = 12
    fmt: bytes | None = None
    pcm: bytes | None = None
    while position + 8 <= riff_end:
        chunk_id = data[position : position + 4]
        chunk_size = struct.unpack_from("<I", data, position + 4)[0]
        body_start = position + 8
        body_end = body_start + chunk_size
        if body_end > riff_end:
            raise ValueError("WAV chunk exceeds the RIFF length")
        body = data[body_start:body_end]
        if chunk_id == b"fmt ":
            fmt = body
        elif chunk_id == b"data":
            pcm = body
        position = body_end + (chunk_size & 1)
    if fmt is None or pcm is None or len(fmt) < 16:
        raise ValueError("WAV is missing a valid fmt or data chunk")
    tag, channels, sample_rate, byte_rate, block_align, bits = struct.unpack_from(
        "<HHIIHH", fmt
    )
    if tag != 1:
        raise ValueError(f"WAV format tag {tag} is not integer PCM")
    if block_align != channels * (bits // 8) or byte_rate != sample_rate * block_align:
        raise ValueError("WAV header has inconsistent byte rate or block alignment")
    return sample_rate, channels, bits, pcm


def _has_clipping_run(pcm: bytes) -> bool:
    run = [0, 0]
    for left, right in struct.iter_unpack("<hh", pcm):
        for channel, sample in enumerate((left, right)):
            run[channel] = run[channel] + 1 if sample in (-32768, 32767) else 0
            if run[channel] >= 4:
                return True
    return False


def _fail(
    path: str, message: str, hint: str = "Repair the exported bank and export it again."
) -> NoReturn:
    raise TideError("CHECK_FAILED", path, message, hint)
