"""T4 acceptance: MusicTransport pause/resume against wall time, seek replay, score position."""

from __future__ import annotations

from music_fixtures import (
    BAR,
    INITIAL,
    decision,
    hand_music,
    level_action,
    section_action,
)

from tide.music import MusicTransport, schedule, state_at


def test_state_reports_section_level_and_loop_wrapped_score_frame():
    t = MusicTransport(hand_music(shore_to_beyond="now"), INITIAL)
    t.advance(100_000)
    assert (
        t.state()["section"] == "shore"
        and t.state()["score_frame"] == 100_000
        and t.state()["level"] == 0
    )
    t.request_section("beyond")
    assert t.state()["section"] == "beyond" and t.state()["score_frame"] == 8 * BAR
    t.advance(30_000)
    assert t.state()["score_frame"] == 8 * BAR + 30_000
    t.advance(4 * BAR - 30_000 + 5)
    assert t.state()["score_frame"] == 8 * BAR + 5  # looped inside the section


def test_shore_loops_at_its_end_without_restarting_the_transport():
    t = MusicTransport(hand_music(), INITIAL)
    t.advance(8 * BAR + 7)
    s = t.state()
    assert (s["section"], s["score_frame"], s["frame"]) == ("shore", 7, 8 * BAR + 7)


def test_pause_freezes_state_frame_and_pending_work_then_resume_matches_an_unpaused_run():
    straight = MusicTransport(hand_music(), INITIAL)
    straight.advance(330_240)
    straight.request_level(1)
    straight.advance(40_000)

    paused = MusicTransport(hand_music(), INITIAL)
    paused.advance(330_240)
    paused.request_level(1)
    paused.advance(10_000)
    paused.pause()
    paused.advance(500_000)  # wall time passes, transport does not
    assert paused.paused and paused.frame == 340_240
    assert (
        paused.state()["pending"][0]["due_frame"] == 360_000
        and paused.state()["level"] == 0
    )
    paused.resume()
    paused.advance(29_760)
    assert paused.frame == 370_000 and paused.state()["level"] == 1
    assert paused.decisions() == straight.decisions()
    assert paused.decisions()[0]["resolved_frame"] == 360_000


def test_pause_exactly_on_a_boundary_applies_due_work_once():
    t = MusicTransport(hand_music(), INITIAL)
    t.advance(330_240)
    t.request_level(1)
    t.advance(29_760)
    t.pause()
    t.advance(1_000_000)
    t.resume()
    assert t.state()["level"] == 1 and len(t.decisions()) == 1 and t.frame == 360_000


def test_seek_replays_requests_and_discards_later_history():
    reference = [
        (330_240, "level", 1),
        (350_000, "level", 0),
        (400_000, "level", 2),
        (700_800, "level", 0),
        (750_000, "section", "beyond"),
    ]

    def run_to(frame):
        t = MusicTransport(hand_music(), INITIAL)
        for f, kind, value in reference:
            if f > frame:
                break
            t.advance(f - t.frame)
            (t.request_level if kind == "level" else t.request_section)(value)
        t.advance(frame - t.frame)
        return t

    run_to(1_000_000)
    for target in (0, 340_000, 360_000, 380_000, 420_000, 720_000, 760_000, 870_000):
        seeked = run_to(1_000_000)
        seeked.seek(target)
        fresh = run_to(target)
        assert seeked.state() == fresh.state(), target
        assert seeked.decisions() == fresh.decisions(), target
    # seeking forward after a rewind replays the same history
    t = run_to(1_000_000)
    t.seek(345_000)
    t.advance(1_000_000 - 345_000)
    assert t.frame == 1_000_000
    assert t.decisions() == [
        decision("level", 330_240, 360_000, 1, "applied", 360_000, 2400)
    ]


def test_state_at_agrees_with_the_transport_over_many_frames():
    actions = [
        level_action(330_240, 1),
        level_action(700_800, 0),
        section_action(750_000, "beyond"),
    ]
    decisions = schedule(hand_music(), INITIAL, actions, 2 * 8 * BAR)
    MusicTransport(hand_music(), INITIAL)
    pending = sorted(actions, key=lambda a: a["frame"])
    for frame in (
        0,
        1,
        359_999,
        360_000,
        719_999,
        720_000,
        870_000,
        1_000_000,
        1_500_000,
    ):
        fresh = MusicTransport(hand_music(), INITIAL)
        for a in pending:
            if a["frame"] > frame:
                break
            fresh.advance(a["frame"] - fresh.frame)
            (
                fresh.request_level(a["level"])
                if a["op"] == "level"
                else fresh.request_section(a["section"])
            )
        fresh.advance(frame - fresh.frame)
        want = fresh.state()
        got = state_at(hand_music(), INITIAL, decisions, frame)
        assert (got["section"], got["level"], got["score_frame"]) == (
            want["section"],
            want["level"],
            want["score_frame"],
        ), frame
    assert state_at(hand_music(), INITIAL, decisions, 870_000)["section"] == "beyond"


def test_now_requests_apply_at_the_frozen_frame_while_paused():
    t = MusicTransport(hand_music(shore_to_beyond="now"), INITIAL)
    t.advance(1_000)
    t.pause()
    t.request_section("beyond")
    assert (
        t.state()["section"] == "beyond" and t.frame == 1_000
    )  # "now" applies at the frozen frame
