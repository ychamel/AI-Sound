"""Static bus routing and sample-accurate dry duck envelopes."""

import numpy as np

from tide.common import TideError


def duck_envelope(frames: int, triggers: list[int], duck: dict) -> np.ndarray:
    """Combine overlapping dB-linear dips by taking the deepest gain."""
    result = np.ones(frames)
    attack = duck["attack_frames"]
    hold_end = attack + duck["hold_frames"]
    end = hold_end + duck["release_frames"]
    for start in triggers:
        size = min(frames - start, end)
        if size <= 0:
            continue
        depth = duck["depth_db"]
        db = np.interp(np.arange(size), [0, attack, hold_end, end], [0, depth, depth, 0])
        region = result[start : start + size]
        np.minimum(region, 10 ** (db / 20), out=region)
    return result


def bus_gains(
    frames: int, plays: list[dict], mix: dict, profile: str
) -> tuple[dict[str, float], dict[str, np.ndarray]]:
    """Resolve each bus once, sharing unchanged parent envelopes."""
    if profile not in ("A", "B"):
        raise TideError("INVALID_INPUT", "profile", "Choose A or B.")
    buses = mix["buses"]
    static: dict[str, float] = {}
    gains: dict[str, np.ndarray] = {}
    unity = np.ones(frames)
    rules = mix["profiles"]["B"] if profile == "B" else []
    for name in buses:
        chain: list[str] = []
        bus = name
        while bus is not None and bus not in gains:
            if bus in chain:
                raise TideError("INVALID_INPUT", bus, "Remove the bus parent cycle.")
            chain.append(bus)
            bus = buses[bus]["parent"]
        gain = static[bus] if bus is not None else 1.0
        envelope = gains[bus] if bus is not None else unity
        for child in reversed(chain):
            gain *= 10 ** (buses[child]["gain_db"] / 20)
            for rule in rules:
                if rule["bus"] == child:
                    triggers = [p["frame"] for p in plays if p["event_id"] == rule["trigger"]]
                    if triggers:
                        envelope = np.minimum(envelope, duck_envelope(frames, triggers, rule))
            static[child] = gain
            gains[child] = envelope
    return static, gains
