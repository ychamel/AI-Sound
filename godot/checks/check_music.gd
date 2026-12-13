extends SceneTree
## Exercises live synchronized stems, schedule restoration and measured Dummy timing.

const BANK := "res://../build/godot_fixture/bank/bank.json"
const RATE := TideClock.RATE

var _check := TideCheck.new()
var _clock := TideClock.new()
var _music := TideMusicPlayer.new()
var _mix := TideMix.new()
var _observer: TideObserver
var _score: Dictionary
var _stingers: Array[String] = []
var _levels: Array[int] = []
var _sections: Array[String] = []
var _interval := 0


func _initialize() -> void:
	_run.call_deferred()


func _run() -> void:
	var bank := TideBank.open(ProjectSettings.globalize_path(BANK).simplify_path())
	_check.expect(bank.ok, "fixture bank " + str(bank.errors))
	if not bank.ok:
		quit(1)
		return
	_score = bank.score("causeway")
	_mix.build(bank.mix())
	root.add_child(_clock)
	root.add_child(_music)
	_clock.start()
	await create_timer(0.12).timeout
	var buffer := _clock.audio_buffer_frames()
	_observer = TideObserver.new({
		"engine": Engine.get_version_info().string, "driver": _clock.driver_name(),
		"bank_sha256": bank.sha256, "clock": {"audio_buffer_frames": buffer}
	})
	_music.setup(bank, _clock, _observer, func(id: String) -> void: _stingers.append(id))
	_music.level_applied.connect(func(level: int, _at: int) -> void: _levels.append(level))
	_music.section_applied.connect(func(section: String, _at: int) -> void: _sections.append(section))
	_music.start("causeway", "shore", 0)
	var bar := int(_score.bars[1])
	_music.seek(2 * bar + RATE / 4)
	var deck := _music.get_child(0) as AudioStreamPlayer
	var sync := deck.stream as AudioStreamSynchronized
	_check.expect_eq(sync.stream_count, 3, "silent stems included")
	var wav := sync.get_sync_stream(0) as AudioStreamWAV
	_check.expect_eq(wav.loop_end, int(_score.sections[0].end_frame), "section loop end")
	var retreat := _music.request_level(1)
	_music.request_level(0)
	await create_timer(0.15).timeout
	_check.expect_eq(retreat.status, "cancelled", "retreat cancels pending level")
	_check.expect_eq(_pulse(sync), 0.0, "pulse stays silent after retreat")
	var row := _music.request_level(1)
	_check.expect_eq(row.due_frame, 3 * bar, "request within third bar")
	var saved := _music.snapshot()
	await _watch(row, sync)
	_check.expect_eq(_levels, [1], "one level signal")
	_check.expect_near(_pulse(sync), 1.0, 0.001, "pulse reaches authored gain")
	_check.expect(deck.playing and deck.stream == sync, "same performance across gate change")
	await _pause()
	var change := _music.request_section("beyond")
	await _watch(change, sync)
	_check.expect_eq(_sections, ["beyond"], "one section signal")
	_check.expect_eq(_stingers, ["arrival"], "one stinger")
	_check.expect_eq(_music.get_child_count(), 1, "outgoing deck freed")
	_check.expect_eq(_music.stats().stems, 3, "only destination stems remain")
	_check.expect(not is_instance_valid(deck), "old player released")
	_evidence(buffer)
	_music.seek(int(change.due_frame) + 12000)
	_check.expect_eq(_music.stats().decks, 2, "seek reconstructs fade")
	_check.expect_eq(_music.state().level, 1, "seek replays level")
	_music.restore(saved)
	var restored := _music.state()
	_check.expect_eq([restored.section, restored.level, restored.pending], ["shore", 0, []],
			"restore saved schedule without pending work")
	_check.expect_eq(_stingers.size(), 1, "no stinger replay")
	_music.queue_free()
	_clock.queue_free()
	await create_timer(4.0 * buffer / RATE).timeout
	_mix.teardown()
	quit(_check.finish("check_music"))


func _pulse(sync: AudioStreamSynchronized) -> float:
	var index: int = _score.stems.keys().find("pulse")
	return db_to_linear(sync.get_sync_stream_volume(index) - float(_score.stems.pulse.gain_db))


func _watch(row: Dictionary, sync: AudioStreamSynchronized) -> void:
	var previous := Time.get_ticks_usec()
	var deadline := previous + 4000000
	var intermediate := false
	while Time.get_ticks_usec() < deadline:
		await process_frame
		var now := Time.get_ticks_usec()
		_interval = maxi(_interval, ceili((now - previous) * RATE / 1e6))
		previous = now
		if row.kind == "level":
			var gain := _pulse(sync)
			intermediate = intermediate or (gain > 0 and gain < 0.99)
		else:
			intermediate = intermediate or _music.stats().decks == 2
		if _music.state().frame > row.due_frame + row.fade_frames + _interval:
			break
	_check.expect(intermediate, row.kind + " intermediate fade observed")
	_check.expect_eq(row.status, "applied", row.kind + " applied")


func _pause() -> void:
	_clock.set_paused(true)
	_music.set_paused(true)
	var frozen := _music.state().score_frame as int
	await create_timer(0.4).timeout
	_check.expect_eq(_music.state().score_frame, frozen, "400 ms pause freezes score")
	_check.expect(_music.get_child(0).stream_paused, "deck paused")
	_clock.set_paused(false)
	_music.set_paused(false)


func _evidence(buffer: int) -> void:
	var path := ProjectSettings.globalize_path("res://../build/godot_fixture/music.json").simplify_path()
	_check.expect_eq(_observer.write(path), OK, "write timing evidence")
	var doc: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(path))
	var samples := 0
	for row: Dictionary in doc.observations:
		if row.op == "drift":
			samples += 1
			_check.expect(absf(row.drift_frames) < 2 * buffer + _interval,
					"drift %d frames (buffer %d, tick %d)" % [row.drift_frames, buffer, _interval])
		elif row.op == "section_applied":
			_check.expect(row.error_frames >= 0 and row.error_frames <= buffer + _interval,
					"section late %d frames" % row.error_frames)
		elif row.op == "level_applied":
			_check.expect(row.error_frames >= 0 and row.error_frames <= 2 * _interval,
					"level late %d frames" % row.error_frames)
	_check.expect(samples >= 5, "per-second drift samples")
	_check.expect_eq(int(doc.summary.transitions), 2, "both decisions measured")
