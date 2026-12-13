class_name TideStressLive
extends RefCounted
## Independent scenes driven by sampled transport frames, with wall-time stall guards.

const CASES := [
	"scene_replay_live", "rapid_unlock_spam", "rapid_surface_toggle", "quick_retreat",
	"pause_resume", "zone_reversal", "sustain_interrupt", "moving_emitter", "seek_skip_restore"
]

var engine := TideEngine.new()
var bank: TideBank
var observer: TideObserver
var timed_out := false
var deadline: int


func run(tree: SceneTree, id: String, path: String) -> Dictionary:
	tree.root.add_child(engine)
	engine.case_name = id
	if engine.open(path, "B", observer) != OK:
		var error := engine.last_error
		engine.free()
		return {"ok": false, "frame": 0, "error": error}
	await tree.process_frame
	engine.start()
	deadline = Time.get_ticks_msec() + 35000
	var result: Dictionary = await call(id)
	# A loop still owned by the pool is a leak too. Drain releases before teardown.
	var drain := Time.get_ticks_msec() + 6000
	while engine.stats().active > 0 and Time.get_ticks_msec() < drain:
		await tree.process_frame
	var stats := engine.stats()
	result.merge({"frame": engine.frame(), "orphans": stats.orphans, "voices": stats.active,
			"cap": stats.cap, "stems": stats.stems, "timed_out": timed_out})
	await engine.close()
	result.ok = result.ok and not timed_out and stats.orphans == 0 and stats.active == 0 \
			and engine.get_child_count() == 0
	engine.free()
	return result


func _until(target: int) -> void:
	while engine.frame() < target:
		if Time.get_ticks_msec() >= deadline:
			timed_out = true
			return
		await engine.get_tree().process_frame


func _play(action: Dictionary, trace: Dictionary) -> Dictionary:
	var xyz: Array = action.get("position", trace.emitters.get(action.emitter, [0, 0, 0]))
	return engine.play(action.event_id, action.emitter, action.get("params", {}),
			Vector3(xyz[0], xyz[1], xyz[2]), action.layer)


func scene_replay_live() -> Dictionary:
	var trace := bank.scene_trace("replay")
	var decisions: Array[Dictionary] = []
	var plays := 0
	var matches := 0
	var beds: Array[Dictionary] = []
	var valid := true
	for action: Dictionary in trace.actions:
		await _until(int(action.frame))
		match action.op:
			"play":
				var row := _play(action, trace)
				if bank.event(action.event_id).behavior == "bed":
					beds.append(action)
				if plays < trace.plays.size():
					var expected: Dictionary = trace.plays[plays]
					if row.event_id == expected.event_id and row.emitter == expected.emitter \
							and row.status == expected.status and row.get("take_id") == expected.get("take_id") \
							and row.get("asset_id") == expected.get("asset_id") and row.get("reason") == expected.get("reason"):
						matches += 1
				plays += 1
			"level":
				decisions.append(engine.request_level(int(action.level)))
			"section":
				decisions.append(engine.request_section(action.section))
			"stop":
				engine.stop(action.event_id, action.emitter)
			"marker":
				pass
			_:
				valid = false
	await _until(int(trace.frames))
	var state := engine.stats()
	for bed in beds:
		engine.stop(bed.event_id, bed.emitter)
	var parity: bool = decisions.size() == trace.decisions.size() and decisions.size() > 0
	for i in mini(decisions.size(), trace.decisions.size()):
		var actual := decisions[i]
		var expected: Dictionary = trace.decisions[i]
		parity = parity and actual.get("kind") == expected.kind and actual.get("value") == expected.value \
				and actual.get("status") == expected.status and actual.get("due_frame") == expected.due_frame
		observer.record(engine.case_name, "parity", engine.frame(), {"actual": actual, "expected": expected})
	return {"ok": valid and parity and matches == plays and plays == trace.plays.size()
			and state.level == 0 and state.pending.is_empty(), "matches": matches, "plays": plays,
			"decisions": decisions.size(), "end_frame": state.frame}


func rapid_unlock_spam() -> Dictionary:
	var accepted := 0
	for i in 32:
		if engine.play("gate_unlock", "gate").status == "played":
			accepted += 1
	var stats := engine.stats()
	return {"ok": accepted > 0 and stats.drops + stats.steals > 0 and stats.active <= stats.cap,
			"accepted": accepted, "drops": stats.drops, "steals": stats.steals}


func rapid_surface_toggle() -> Dictionary:
	var interval := int(bank.event("footstep").cooldown_frames) + TideClock.RATE / 20
	var played := 0
	for i in 12:
		var surface := "stone" if i % 4 < 2 else "wet_wood"
		var row := engine.play("footstep", "player", {"surface": surface})
		if row.status == "played":
			played += 1
		await _until(int(row.frame) + interval)
	return {"ok": played == 12, "played": played}


func quick_retreat() -> Dictionary:
	var trace := bank.scene_trace("replay_retreat")
	var request := 330240
	var cancel := 345000
	var due := 360000
	if not trace.is_empty():
		var decision: Dictionary = trace.decisions[0]
		request = int(decision.request_frame)
		cancel = int(decision.resolved_frame)
		due = int(decision.due_frame)
	engine.seek(request - TideClock.RATE / 4)
	await _until(request)
	var pending := engine.request_level(1)
	await _until(cancel)
	engine.request_level(0)
	await _until(due + TideClock.RATE / 10)
	var state := engine.stats()
	return {"ok": pending.get("status") == "cancelled" and pending.due_frame == due
			and state.level == 0 and state.pending.is_empty(), "decision": pending}


func pause_resume() -> Dictionary:
	await _until(6000)
	var pending := engine.request_level(1)
	engine.set_paused(true)
	var frozen := engine.frame()
	var wall := Time.get_ticks_usec()
	await engine.get_tree().create_timer(0.35).timeout
	var elapsed := Time.get_ticks_usec() - wall
	var stable: bool = engine.frame() == frozen and engine.stats().pending.size() == 1
	engine.set_paused(false)
	var jump := engine.frame() - frozen
	await _until(pending.due_frame + 1000)
	return {"ok": stable and elapsed >= 300000 and absi(jump) < 480
			and engine.stats().level == 1 and pending.status == "applied",
			"paused_us": elapsed, "frozen_frame": frozen, "resume_jump": jump}


func zone_reversal() -> Dictionary:
	await _until(6000)
	var outbound := engine.request_section("beyond")
	await _until(12000)
	engine.request_section("shore")
	var crossing := engine.request_section("beyond")
	await _until(crossing.due_frame + 6000)
	var beyond: bool = engine.stats().section == "beyond"
	var back := engine.request_section("shore")
	await _until(back.due_frame + 6000)
	var state := engine.stats()
	return {"ok": outbound.status == "cancelled" and beyond and state.section == "shore"
			and state.pending.is_empty(), "section": state.section, "decks": state.decks}


func sustain_interrupt() -> Dictionary:
	var row := engine.play("gate_motion", "gate")
	await _until(6000)
	engine.update("gate_motion", "gate", {"speed": 1.0})
	engine.stop("gate_motion", "gate")
	var releasing := int(engine.stats().active)
	var next := engine.play("gate_motion", "gate")
	await _until(engine.frame() + 12000)
	engine.stop("gate_motion", "gate")
	return {"ok": row.status == "played" and next.status == "played" and releasing > 0,
			"releasing": releasing}


func _pan() -> float:
	for index in AudioServer.bus_count:
		if AudioServer.get_bus_name(index).begins_with("TidePan"):
			var effect := AudioServer.get_bus_effect(index, 1) as AudioEffectPanner
			return effect.pan
	return 0.0


func moving_emitter() -> Dictionary:
	engine.set_listener(Vector3.ZERO, 0.0)
	var row := engine.play("gull", "bird", {}, Vector3.LEFT)
	var left := _pan()
	await engine.get_tree().process_frame
	engine.move_emitter("bird", Vector3.RIGHT)
	return {"ok": row.status == "played" and left < 0 and _pan() > 0,
			"left_pan": left, "right_pan": _pan(), "position": [1, 0, 0]}


func seek_skip_restore() -> Dictionary:
	await _until(6000)
	engine.request_level(1)
	await _until(18000)
	engine.set_paused(true)
	var live := engine.stats()
	engine.seek(0)
	engine.seek(live.frame)
	var sought := engine.stats()
	var equal: bool = live.pending.size() == 1 and live.pending == sought.pending \
			and live.level == sought.level and live.section == sought.section and live.score_frame == sought.score_frame
	engine.request_level(0)
	engine.set_paused(false)
	engine.play("coast", "world")
	var bus := AudioServer.get_bus_index("music")
	var volume := AudioServer.get_bus_volume_db(bus)
	engine.begin_sequence()
	engine.stop("coast", "world")
	var level := engine.request_level(2)
	var section := engine.request_section("beyond")
	engine.play("inside", "room")
	engine.play("gate_motion", "gate")
	engine.play("gate_unlock", "gate")
	await _until(engine.frame() + 6000)
	var ducked := AudioServer.get_bus_volume_db(bus) < volume
	engine.skip_sequence()
	var restored := engine.stats()
	var reset := is_equal_approx(AudioServer.get_bus_volume_db(bus), volume)
	engine.stop("coast", "world")
	return {"ok": equal and level.status == "cancelled" and section.status == "cancelled"
			and restored.pending.is_empty() and restored.level == live.level and restored.section == live.section
			and ducked and reset and restored.active == 1, "seek_equal": equal, "ducked": ducked,
			"volume_restored": reset, "restored_voices": restored.active}
