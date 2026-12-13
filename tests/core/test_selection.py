"""Selection is deterministic, scoped to a caller-owned success history."""

import hashlib

import pytest

from tide.common import TideError
from tide.core.ports import Doc
from tide.core.selection import SelectionState, merge_params, select_take


def step() -> Doc:
    return {
        "id": "step",
        "selection": "no_repeat",
        "parameters": {
            "speed": {"type": "number", "min": 0, "max": 1, "default": 0.5},
            "surface": {"type": "enum", "values": ["stone", "wood"], "default": "stone"},
            "wet": {"type": "boolean", "default": False},
        },
        "takes": [{"id": i, "when": {"surface": "stone"}} for i in "abc"],
    }


@pytest.mark.parametrize(
    "key,value",
    [
        ("noise", 0),
        ("speed", 1.1),
        ("speed", True),
        ("speed", float("nan")),
        ("surface", "sand"),
        ("wet", 1),
    ],
)
def test_invalid_input(key: str, value: object) -> None:
    with pytest.raises(TideError) as exc:
        merge_params(step(), {key: value})
    assert exc.value.code == "INVALID_INPUT"
    assert exc.value.path == f"event:step#/parameters/{key}"
    assert exc.value.hint


def test_defaults_and_eligibility() -> None:
    event = step()
    params = merge_params(event, {"surface": "wood"})
    assert params == {"speed": 0.5, "surface": "wood", "wet": False}
    state = SelectionState(last_take_id="d")
    assert select_take(event, params, state, 42, "hero") is None
    event["takes"].append({"id": "d"})
    assert select_take(event, params, state, 42, "hero") == {"id": "d"}
    event["selection"] = "first"
    assert select_take(event, merge_params(event, {}), state, 42, "hero") == event["takes"][0]


def test_hash_and_no_repeat() -> None:
    event = step()
    params = merge_params(event, {})
    for seed in range(5):
        state = SelectionState()
        previous = None
        for count in range(200):
            choices = [i for i in "abc" if i != previous]
            digest = hashlib.sha256(f"{seed}|step|hero|{count}".encode()).hexdigest()
            expected = choices[int(digest[:7], 16) % len(choices)]
            take = select_take(event, params, state, seed, "hero")
            assert take and take["id"] == expected != previous
            assert state.count == count
            previous = expected
            state.accept(expected, count)
