extends SceneTree
## Exercises pooled event playback and real mixer state on the Dummy driver.

const BANK := "res://../build/godot_fixture/bank/bank.json"
const SEED := 12345

var _check := TideCheck.new()
var _bank: TideBank
var _clock := TideClock.new()
var _mix := TideMix.new()
var _events: TideEventPlayer


func _initialize() -> void:
	_run.call_deferred()


func _run() -> void:
	_bank = TideBank.open(BANK)
	_check.expect(_bank.ok, "fixture opens %s" % [_bank.errors])
	if not _bank.ok:
		_clock.free()
		quit(1)
		return
	_mix.build(_bank.mix())
	var buses := AudioServer.bus_count
	root.add_child(_clock)
	_clock.start()
	_events = TideEventPlayer.new(_bank, _mix, _clock, SEED)
	root.add_child(_events)
	_check.expect_eq(_clock.driver_name(), "Dummy", "headless playback")
	await _shot_and_bed()
	await _budget_and_motion()
	await _sustain()
	await _paused_pool()
	await _stress()
	_events.free()
	_check.expect_eq(AudioServer.bus_count, buses, "slot buses removed")
	_clock.queue_free()
	_mix.teardown()
	await create_timer(0.2).timeout
	quit(_check.finish("check_events"))


func _playing() -> AudioStreamPlayer:
	for player: AudioStreamPlayer in _events.get_children():
		if player.playing:
			return player
	return null


func _shot_and_bed() -> void:
	var row := _events.play("gate_unlock", "gate", {}, Vector3.ZERO, "live")
	_check.expect_eq(row.status, "played", "one-shot")
	_check.expect_eq(row.layer, "live", "trace layer")
	_check.expect_eq(row.asset_id, _bank.cue(row.cue_id).asset_id, "resolved asset")
	_check.expect_eq(String(_playing().bus), "signal", "direct bus")
	_check.expect_eq(_mix.duck_db("music", row.frame + 1680), -5.0, "trigger duck")
	await create_timer(0.5).timeout
	_check.expect_eq(_events.stats().active, 0, "finished returns slot")
	_events.play("coast", "sea")
	await create_timer(0.5).timeout
	_check.expect(_playing() != null, "bed loops")
	_events.stop("coast", "sea")
	await create_timer(0.12).timeout
	_check.expect_eq(_events.stats().active, 1, "fade counted")
	_check.expect(_playing().volume_db < 0, "bed fades")
	await create_timer(0.3).timeout
	_check.expect_eq(_events.stats().active, 0, "bed released")


func _budget_and_motion() -> void:
	var row: Dictionary
	for i in 5:
		row = _events.play("ui_accept", str(i))
	_check.expect_eq(row.reason, "polyphony", "steal reason")
	_check.expect_eq(row.stolen, "ui_accept:0", "oldest displaced")
	_check.expect_eq(row.stolen_voice_ids.size(), 1, "one stolen id")
	for id: String in ["ui_denied", "gate_unlock", "arrival"]:
		for i in 4:
			_events.play(id, str(i))
	_check.expect_eq(_events.stats().active, 16, "full budget")
	row = _events.play("footstep", "walker")
	_check.expect_eq(row.reason, "voice_budget", "lower priority rejected")
	_check.expect(not row.has("take_id"), "drop has no take")
	await create_timer(0.55).timeout
	var position := Vector3.RIGHT * 4
	row = _events.play("footstep", "walker", {"speed": 1.0}, position)
	var first := TideSelection.new(SEED).peek(_bank.event("footstep"), "walker", row.params)
	_check.expect_eq(row.take_id, first.take.id, "drop preserves first take")
	_check.expect_eq(row.position, [4.0, 0.0, 0.0], "trace position")
	var player := _playing()
	var bus := AudioServer.get_bus_index(player.bus)
	_check.expect_eq(String(AudioServer.get_bus_send(bus)), "foley", "slot send")
	var pan := AudioServer.get_bus_effect(bus, 1) as AudioEffectPanner
	_check.expect_eq(pan.pan, 1.0, "hard right")
	_check.expect_near(player.pitch_scale, pow(2, 2.0 / 12), 0.0001, "pitch applied")
	_check.expect_near(player.volume_db, row.gain_db - 6.0206, 0.001, "distance gain")
	_events.move_emitter("walker", Vector3.FORWARD)
	_check.expect_near(pan.pan, 0, 0.001, "move to center")
	_check.expect_near(AudioServer.get_bus_volume_db(bus), -3.0103, 0.001, "center power")
	_events.set_listener(Vector3.ZERO, -PI / 2)
	_check.expect_near(pan.pan, -1, 0.001, "listener rotation")
	_events.update("footstep", "walker", {"weight": 1.0})
	_check.expect_near(player.volume_db, row.gain_db + 2, 0.001, "live gain")
	_check.expect_near(player.pitch_scale, pow(2, 2.0 / 12), 0.0001, "retain speed")
	_check.expect_eq(_events.play("footstep", "walker").reason, "cooldown", "cooldown")
	await create_timer(0.35).timeout


func _sustain() -> void:
	_events.play("gate_motion", "gate")
	var player := _playing()
	var wav := player.stream as AudioStreamWAV
	_check.expect_eq(wav.loop_begin, 4800, "start before loop")
	_check.expect_eq(wav.loop_end, 14400, "body bounds")
	var body := _bank.cue_stream("gate_motion_loop")
	_check.expect_eq(body.loop_begin, 0, "bank loop unchanged")
	_check.expect_eq(body.loop_end, 9600, "bank end unchanged")
	await create_timer(0.65).timeout
	_check.expect(player.playing and player.get_playback_position() >= 0.1, "loop survived")
	var playback := player.get_stream_playback()
	_events.update("gate_motion", "gate", {"speed": 1.0})
	_check.expect_eq(player.get_stream_playback(), playback, "update keeps cursor")
	_check.expect_near(player.pitch_scale, pow(2, 0.25), 0.0001, "updated pitch")
	_clock.set_paused(true)
	_events.set_paused(true)
	_check.expect(player.stream_paused, "pause live sustain")
	_events.set_paused(false)
	_clock.set_paused(false)
	_check.expect(not player.stream_paused, "resume live sustain")
	_events.stop("gate_motion", "gate")
	await create_timer(0.25).timeout
	_check.expect(player.stream == wav and player.volume_db < 0, "body fades first")
	var deadline := Time.get_ticks_msec() + 1000
	while player.stream == wav and Time.get_ticks_msec() < deadline:
		await process_frame
	_check.expect_eq(player.stream, _bank.cue_stream("gate_motion_release"), "release cue")
	_check.expect_eq(_events.stats().active, 1, "release cue counted")
	await create_timer(0.4).timeout
	_check.expect_eq(_events.stats().active, 0, "release finishes")
	for i in 5:
		_events.play("gate_motion", str(i))
	_check.expect_eq(_playing().stream, wav, "joined stream reused")
	_events.stop("gate_motion", "0")
	_check.expect_eq(_events.stats().active, 4, "mid-start theft")
	_events.stop_all()
	await create_timer(0.35).timeout
	_check.expect(_playing() == null, "interrupted starts never resume")


func _paused_pool() -> void:
	_events.play("ui_denied", "open")
	var existing := _playing()
	_clock.set_paused(true)
	_events.set_paused(true)
	_check.expect(existing != null and not existing.stream_paused, "existing UI keeps playing")
	var row: Dictionary
	for i in 5:
		row = _events.play("ui_accept", str(i))
	_check.expect_eq(row.get("stolen"), "ui_accept:0", "paused UI obeys polyphony")
	_check.expect_eq(_events.stats().active, 5, "paused UI shares voice budget")
	var deadline := Time.get_ticks_msec() + 1000
	while _events.stats().active > 0 and Time.get_ticks_msec() < deadline:
		await process_frame
	var stats := _events.stats()
	_check.expect_eq([stats.active, stats.orphans, stats.pooled], [0, 0, stats.cap],
			"paused UI drains after slot reuse")
	_events.set_paused(false)
	_clock.set_paused(false)


func _stress() -> void:
	var rng := RandomNumberGenerator.new()
	rng.seed = SEED
	var ids := ["ui_accept", "ui_denied", "footstep", "gull", "gate_motion", "coast", "inside"]
	var bounded := true
	for i in 200:
		_events.play(ids[rng.randi_range(0, ids.size() - 1)], str(i))
		var stats := _events.stats()
		bounded = bounded and stats.active <= stats.cap and stats.orphans == 0
	_check.expect(bounded, "200 requests bounded")
	for i in 200:
		for id: String in ["gate_motion", "coast", "inside"]:
			_events.stop(id, str(i))
	await create_timer(1.0).timeout
	var final := _events.stats()
	_check.expect_eq(final.active, 0, "all drained")
	_check.expect_eq(final.orphans, 0, "no orphans")
	_check.expect_eq(final.pooled, final.cap, "pool reused")
	_check.expect(_playing() == null, "no player left playing")
