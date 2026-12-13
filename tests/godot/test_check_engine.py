"""Reject corrupted engine evidence without relying on the Godot writer."""

import hashlib
import json
import unittest
from copy import deepcopy

from check_engine import verify


def document() -> dict:
    base = {"case": "pause_resume", "wall_us": 100, "frame": 50}
    play = dict(base, op="play", status="played", take_id="a", event_id="footstep",
                emitter="player", voices=1, cap=2)
    return {
        "version": 1, "sample_rate": 48000, "driver": "Dummy",
        "engine": "Godot 4", "bank_sha256": "a" * 64,
        "clock": {"label": "Dummy", "source": "WAV", "audio_buffer_frames": 4096,
                  "process_interval_frames": 400, "tolerance_frames": 4496},
        "observations": [
            play,
            dict(play, take_id="b"),
            dict(base, op="level_applied", request_frame=1, due_frame=50,
                 observed_frame=50, error_frames=0, measured=True),
            dict(base, op="result", status="pass", orphans=0, voices=0, cap=2),
        ],
        "summary": {
            "counts": {"pause_resume": 4}, "transitions": 1, "tolerance_frames": 4496,
            "misses": 0, "p95_error_frames": 0, "mean_error_frames": 0,
            "worst_error_frames": 0, "peak_voices": 1, "drops": 0, "steals": 0,
        },
    }


class EngineChecks(unittest.TestCase):
    def test_exact_measurement(self):
        verify(document(), case="pause_resume")

    def test_required_fields(self):
        for group in ("clock", "summary", 0, 2, 3):
            doc = document()
            row = doc[group] if isinstance(group, str) else doc["observations"][group]
            for key in list(row):
                with self.subTest(group=group, key=key):
                    value = row.pop(key)
                    with self.assertRaises((ValueError, KeyError)):
                        verify(doc, case="pause_resume")
                    row[key] = value

    def test_invalid_rows(self):
        for index, changes in [
            (0, {"voices": 3}), (0, {"voices": -1}), (1, {"take_id": "a"}),
            (0, {"frame": 0.5}), (0, {"vector": True}), (0, {"status": "unknown"}),
            (2, {"measured": False}), (2, {"error_frames": 1}),
            (2, {"observed_frame": 51, "error_frames": 1}),
            (2, {"request_frame": 51}), (3, {"status": "fail"}),
            (3, {"orphans": 1}), (3, {"voices": 1}),
        ]:
            with self.subTest(index=index, changes=changes):
                doc = document()
                doc["observations"][index].update(changes)
                with self.assertRaises(ValueError):
                    verify(doc, case="pause_resume")

    def test_incorrect_metadata(self):
        for key, value in [
            ("driver", "ALSA"), ("version", 2), ("engine", ""), ("sample_rate", 44100),
            ("bank_sha256", "x" * 64), ("observations", []),
        ]:
            with self.subTest(key=key):
                doc = document()
                doc[key] = value
                with self.assertRaises(ValueError):
                    verify(doc, case="pause_resume")
        with self.assertRaisesRegex(ValueError, "wrong bank"):
            verify(document(), b"{}", "pause_resume")

    def test_summary_corruption(self):
        for key in document()["summary"]:
            with self.subTest(key=key):
                doc = document()
                doc["summary"][key] = 999
                with self.assertRaises(ValueError):
                    verify(doc, case="pause_resume")

    def test_matching_summary_still_fails_outside_bound(self):
        doc = document()
        doc["observations"][2].update(frame=5050, observed_frame=5050, error_frames=5000)
        doc["summary"].update(worst_error_frames=5000, mean_error_frames=5000,
                              p95_error_frames=5000, misses=1)
        with self.assertRaisesRegex(ValueError, "outside"):
            verify(doc, case="pause_resume")

    def test_wrap_evidence(self):
        doc = document()
        wrap = dict(doc["observations"][-1], case="clock_wrap", before_wrap=39,
                    after_wrap=41, loop_frames=40, regressions=0)
        doc["observations"] = [wrap]
        doc["summary"].update(counts={"clock_wrap": 1}, peak_voices=0, transitions=0)
        verify(doc, case="clock_wrap")
        for bad in ({"before_wrap": 42}, {"loop_frames": 51}, {"regressions": 1}):
            with self.subTest(bad=bad):
                doc["observations"] = [wrap | bad]
                with self.assertRaisesRegex(ValueError, "wrap"):
                    verify(doc, case="clock_wrap")

    def test_repeat_depends_on_eligible_takes(self):
        doc = document()
        for row in doc["observations"][:2]:
            row.update(take_id="a", params={"surface": "stone"})
        event = {"selection": "no_repeat", "takes": [
            {"id": "a"}, {"id": "b", "when": {"surface": "wet_wood"}},
        ]}
        bank = json.dumps({"events": {"footstep": event}}).encode()
        doc["bank_sha256"] = hashlib.sha256(bank).hexdigest()
        verify(doc, bank, "pause_resume")
        second = doc["observations"][1]
        second["params"]["surface"] = "wet_wood"
        with self.assertRaisesRegex(ValueError, "avoidable"):
            verify(doc, bank, "pause_resume")
        second["take_id"] = "missing"
        with self.assertRaisesRegex(ValueError, "ineligible"):
            verify(doc, bank, "pause_resume")

    def test_vectors_excluded(self):
        doc = document()
        name = "voices_global_overflow"
        doc["observations"] = [
            dict(doc["observations"][-1], case=name, vector=True, voices=2)
        ]
        doc["summary"].update(counts={}, peak_voices=0, transitions=0)
        verify(doc, case=name)
        for change in ({"peak_voices": 2}, {"counts": {name: 1}}, {"transitions": 1}):
            bad = deepcopy(doc)
            bad["summary"].update(change)
            with self.assertRaises(ValueError):
                verify(bad, case=name)


if __name__ == "__main__":
    unittest.main()
