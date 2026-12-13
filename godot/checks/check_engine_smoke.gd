extends SceneTree
## Replay three seconds on the live transport, then exercise seek and scripted interruption.

const BANK := "res://../build/godot_fixture/bank/bank.json"
const END := 3 * TideClock.RATE

var _check := TideCheck.new()
var _engine := TideEngine.new()
var _observer := TideObserver.new({"clock": {}})


func _initialize() -> void:
	_run.call_deferred()


func _run() -> void:
	root.add_child(_engine)
	var path := ProjectSettings.globalize_path(BANK).simplify_path()
	var args := PackedStringArray(["--bank", "build/godot_fixture/bank/bank.json"])
	_check.expect_eq(TideEngine.bank_path_from_args(args), path, "repo-relative bank argument")
	_check.expect(_engine.open(path + ".missing") != OK and _engine.last_error != "", "missing bank")
	var err := _engine.open(path, "B", _observer)
	_check.expect_eq(err, OK, "open fixture " + _engine.last_error)
	if err != OK:
		quit(1)
		return
	var bank := TideBank.open(path)
	var trace := bank.scene_trace("replay")
	_engine.start()
	await _replay(trace)
	await _interrupt()
	_engine.close()
	_check.expect_eq(_engine.get_child_count(), 0, "no engine nodes left")
	_check.expect_eq(AudioServer.bus_count, 1, "original bus layout restored")
	_evidence(bank)
	_engine.free()
	await create_timer(0.1).timeout
	quit(_check.finish("check_engine_smoke"))


func _replay(trace: Dictionary) -> void:
	var next := 0
	var bounded := true
	var deadline := Time.get_ticks_msec() + 6000
	while Time.get_ticks_msec() < deadline:
		var now := _engine.frame()
		while next < trace.actions.size() and int(trace.actions[next].frame) < mini(now + 1, END):
			var action: Dictionary = trace.actions[next]
			var xyz: Array = action.get("position", trace.emitters[action.emitter])
			var row := _engine.play(action.event_id, action.emitter, action.get("params", {}),
					Vector3(xyz[0], xyz[1], xyz[2]), action.layer)
			var expected: Dictionary = trace.plays[next]
			_check.expect_eq([row.status, row.get("take_id")], [expected.status, expected.get("take_id")],
					"play at %d" % int(action.frame))
			next += 1
		var stats := _engine.stats()
		bounded = bounded and stats.active <= stats.cap and stats.orphans == 0
		if now >= END:
			break
		await process_frame
	_check.expect(_engine.frame() >= END, "three seconds of transport")
	_check.expect_eq(next, trace.plays.filter(func(p: Dictionary) -> bool: return p.frame < END).size(),
			"every play in range")
	_check.expect(bounded and _engine.stats().stems == 3, "voice cap and separate stem count")


func _interrupt() -> void:
	_engine.set_paused(true)
	_engine.seek(30000)
	_check.expect_eq(_engine.frame(), 30000, "paused seek jumps to target")
	_engine.set_paused(false)
	var previous := _engine.frame()
	var monotone := true
	for i in 10:
		await process_frame
		var now := _engine.frame()
		monotone = monotone and now >= previous
		previous = now
	_check.expect(monotone and previous > 30000, "monotone progress after seek")
	_engine.begin_sequence()
	_engine.stop("coast", "world")
	var pending := _engine.request_level(1)
	_engine.request_section("beyond")
	_engine.play("gate_motion", "gate")
	_engine.play("inside", "room")
	_engine.play("gate_unlock", "gate")
	var row: Dictionary
	for i in 5:
		row = _engine.play("ui_accept", str(i))
	_check.expect_eq(row.stolen, "ui_accept:0", "trace victim identity")
	_check.expect(not row.has("stolen_voice_ids"), "pool IDs stay internal")
	await create_timer(0.08).timeout
	var bus := AudioServer.get_bus_index("music")
	_check.expect(AudioServer.get_bus_volume_db(bus) < 0, "script duck active")
	_engine.skip_sequence()
	_check.expect_eq(pending.status, "cancelled", "pending decision cancelled")
	var restored := _engine.stats()
	_check.expect_eq([restored.level, restored.section, restored.pending], [0, "shore", []],
			"music restored without pending requests")
	await create_timer(0.3).timeout
	_check.expect_eq(_engine.stats().active, 1, "only original bed remains after release interval")
	_check.expect_eq(AudioServer.get_bus_volume_db(bus), 0.0, "duck restored")


func _evidence(bank: TideBank) -> void:
	var path := bank.base_dir.path_join("../engine_smoke.json")
	_check.expect_eq(_observer.write(path), OK, "write observer evidence")
	var doc: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(path))
	_check.expect(doc.engine.begins_with("Godot ") and doc.driver == "Dummy"
			and doc.bank_sha256 == bank.sha256, "engine and bank metadata")
	_check.expect(doc.clock.audio_buffer_frames > 0 and doc.clock.process_interval_frames > 0,
			"measured intervals")
	_check.expect_eq(int(doc.summary.steals), 1, "observer counts steal")
