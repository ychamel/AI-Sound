"""Validate event inputs and choose deterministic takes without consuming requests."""

from dataclasses import dataclass
from hashlib import sha256

from tide.common import TideError
from tide.core.ports import Doc


@dataclass
class SelectionState:
    """Accepted history for one event and emitter pair."""

    count: int = 0
    last_take_id: str | None = None
    last_frame: int | None = None

    def accept(self, take_id: str, frame: int) -> None:
        self.count += 1
        self.last_take_id = take_id
        self.last_frame = frame


def _valid(spec: Doc, value: object) -> bool:
    if spec["type"] == "boolean":
        return isinstance(value, bool)
    if spec["type"] == "enum":
        return value in spec["values"]
    return type(value) in (int, float) and spec["min"] <= value <= spec["max"]


def merge_params(event: Doc, supplied: Doc) -> Doc:
    """Overlay supplied values on defaults, rejecting invalid offline inputs."""
    specs = event["parameters"]
    params = {name: spec["default"] for name, spec in specs.items()} | supplied
    for name, value in params.items():
        path = f"event:{event['id']}#/parameters/{name}"
        if name not in specs:
            raise TideError(
                "INVALID_INPUT",
                path,
                f"Unknown parameter {name!r}",
                "Remove it or declare it on the event.",
            )
        if not _valid(specs[name], value):
            raise TideError(
                "INVALID_INPUT",
                path,
                f"Invalid value {value!r}",
                f"Supply a value matching {specs[name]}.",
            )
    return params


def _matches(params: Doc, conditions: Doc) -> bool:
    # JSON booleans and numbers are distinct even though Python equates True and 1.
    return all(
        params.get(key) == value and isinstance(params[key], bool) == isinstance(value, bool)
        for key, value in conditions.items()
    )


def select_take(
    event: Doc, params: Doc, state: SelectionState, seed: int, emitter: str
) -> Doc | None:
    """Preview the next eligible take in authored order or by the v1 hash."""
    choices = [take for take in event["takes"] if _matches(params, take.get("when", {}))]
    if not choices:
        return None
    if event["selection"] == "first" or len(choices) == 1:
        return choices[0]
    choices = [take for take in choices if take["id"] != state.last_take_id]
    key = f"{seed}|{event['id']}|{emitter}|{state.count}"
    index = int(sha256(key.encode("utf-8")).hexdigest()[:7], 16)
    return choices[index % len(choices)]
