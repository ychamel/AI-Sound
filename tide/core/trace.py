"""Resolve a validated scene to a deterministic, JSON-compatible replay trace."""

from collections import defaultdict
from dataclasses import dataclass
from math import ceil
from operator import itemgetter
from typing import Protocol

from tide.common import SAMPLE_RATE, TideError
from tide.core.ports import Doc, Ports
from tide.core.selection import SelectionState, merge_params, select_take


class Project(Protocol):
    """Only document lookup is required from the loaded project."""

    def doc(self, kind: str, id: str) -> Doc: ...


def _offsets(event: Doc, take: Doc, params: Doc) -> Doc:
    offsets = {key: event.get(key, 0) + take.get(key, 0) for key in ("gain_db", "pitch_st")}
    for rule in event.get("modulation", []):
        key = rule["parameter"]
        spec = event["parameters"][key]
        fraction = (params[key] - spec["min"]) / (spec["max"] - spec["min"])
        low, high = rule["range"]
        offsets[rule["target"]] += low + fraction * (high - low)
    return offsets


@dataclass
class _Voice:
    play: Doc
    rank: tuple[int, int, int, int]
    end: int | None

    def stop(self, frame: int, event: Doc, assets: dict[str, Doc]) -> None:
        # Only looping voices without a scheduled end can begin release.
        if self.end is not None:
            return
        start = event.get("start_cue_id")
        if start and frame < self.play["frame"] + assets[start]["frames"]:
            self.play["interrupted"] = True
        self.end = frame + event["release_frames"]
        if "release_cue_id" in event:
            self.end += assets[event["release_cue_id"]]["frames"]


class _Playback:
    """Track active voices in acceptance order and retain independent histories."""

    def __init__(self, scene: Doc, assets: dict[str, Doc], mix: Doc):
        self.seed = scene["seed"]
        self.positions = scene["emitters"].copy()
        self.assets = assets
        self.mix = mix
        self.active: list[_Voice] = []
        self.history: defaultdict[tuple[str, str], SelectionState] = defaultdict(SelectionState)

    def stop(self, action: Doc, event: Doc) -> None:
        for voice in self.active:
            if voice.play["event_id"] == event["id"] and voice.play["emitter"] == action["emitter"]:
                voice.stop(action["frame"], event, self.assets)

    def _admit(self, event: Doc, voice: _Voice) -> bool:
        frame = voice.play["frame"]
        self.active = [v for v in self.active if v.end is None or v.end > frame]
        same = [v for v in self.active if v.play["event_id"] == event["id"]]
        victim = None
        if len(same) >= event["polyphony"]:
            victim = same[0]
        elif len(self.active) >= self.mix["max_voices"]:
            victim = min(self.active, key=lambda v: v.rank)
            if voice.rank < victim.rank:
                return False
        if victim:
            old = victim.play
            voice.play["stolen"] = f"{old['event_id']}@{old['emitter']}@{old['frame']}"
            self.active.remove(victim)
        self.active.append(voice)
        return True

    def play(self, action: Doc, event: Doc, order: int) -> Doc:
        frame, emitter = action["frame"], action["emitter"]
        if "position" in action:
            self.positions.setdefault(emitter, action["position"])
        params = merge_params(event, action.get("params", {}))
        row = {
            "frame": frame,
            "event_id": event["id"],
            "emitter": emitter,
            "layer": action["layer"],
            "params": params,
        }
        state = self.history[event["id"], emitter]
        if state.last_frame is not None and frame - state.last_frame < event["cooldown_frames"]:
            return dict(row, status="dropped", reason="cooldown")
        take = select_take(event, params, state, self.seed, emitter)
        if take is None:
            return dict(row, status="dropped", reason="no_match")

        asset = self.assets[take["cue_id"]]
        offsets = _offsets(event, take, params)
        end = None
        if event["behavior"] == "one_shot":
            end = frame + ceil(asset["frames"] / 2 ** (offsets["pitch_st"] / 12))
        rank = (event["priority"], self.mix["buses"][event["bus"]]["priority"], frame, order)
        if not self._admit(event, _Voice(row, rank, end)):
            return dict(row, status="dropped", reason="voice_budget")
        state.accept(take["id"], frame)
        row.update(
            status="played",
            take_id=take["id"],
            cue_id=take["cue_id"],
            asset_id=asset["asset_id"],
            **offsets,
        )
        position = action.get("position", self.positions.get(emitter))
        if position is not None:
            row["position"] = position
        return row


def _timeline(actions: list[Doc], decisions: list[Doc]) -> list[Doc]:
    """Pending stingers precede input, immediate ones follow their request."""
    if not decisions:
        return actions
    timed = [(action["frame"], i, action) for i, action in enumerate(actions)]
    # Decisions arrive in request order, so match each immediate request only once.
    requests = enumerate(actions)
    for decision in decisions:
        if decision["status"] != "applied" or "stinger_event_id" not in decision:
            continue
        frame = decision["resolved_frame"]
        order = -1
        if frame == decision["request_frame"]:
            kind = decision["kind"]
            for i, action in requests:
                if (
                    action["frame"] == frame
                    and action["op"] == kind
                    and action[kind] == decision["value"]
                ):
                    order = i
                    break
            else:
                raise TideError(
                    "INVALID_INPUT",
                    "trace#/decisions",
                    f"No matching {kind} request at frame {frame}",
                    "Recompile the schedule with the scene's ordered actions.",
                )
        timed.append(
            (
                frame,
                order,
                {
                    "op": "play",
                    "frame": frame,
                    "event_id": decision["stinger_event_id"],
                    "emitter": "music",
                    "layer": "stinger",
                },
            )
        )
    return [action for _, _, action in sorted(timed, key=itemgetter(0, 1))]


def compile_trace(
    project: Project,
    scene_id: str,
    assets: dict[str, Doc],
    music: dict[str, Doc],
    mix: Doc,
    ports: Ports,
) -> Doc:
    """Resolve requests while preserving authored controls and scheduler decisions."""
    scene = project.doc("scene", scene_id)
    actions = sorted(scene["actions"], key=itemgetter("frame"))
    trace = {
        key: scene[key] for key in ("frames", "seed", "listener", "emitters", "markers", "expected")
    }
    decisions: list[Doc] = []
    if "music" in scene:
        initial = trace["music"] = scene["music"]
        requests = [a for a in actions if a["op"] in ("level", "section", "cancel")]
        decisions = ports.music.schedule(
            music[initial["score_id"]], initial, requests, scene["frames"]
        )

    playback = _Playback(scene, assets, mix)
    plays: list[Doc] = []
    for action in _timeline(actions, decisions):
        if action["op"] == "move":
            playback.positions[action["emitter"]] = action["position"]
        elif action["op"] == "stop":
            playback.stop(action, project.doc("event", action["event_id"]))
        elif action["op"] == "play":
            plays.append(
                playback.play(action, project.doc("event", action["event_id"]), len(plays))
            )
    return dict(
        trace,
        version=1,
        scene_id=scene_id,
        sample_rate=SAMPLE_RATE,
        actions=actions,
        decisions=decisions,
        plays=plays,
    )
