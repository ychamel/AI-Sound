extends SceneTree
## Exercises live Dummy playback, bus routing, duck timing and engine evidence.

const BANK := "res://../build/godot_fixture/bank/bank.json"
const OUTPUT := "res://../build/godot_fixture/engine.json"
const RATE := TideClock.RATE

var _check := TideCheck.new()
var _clock := TideClock.new()
var _mix := TideMix.new()


func _initialize() -> void:
	_run.call_deferred()


func _run() -> void:
	var bank_path := ProjectSettings.globalize_path(BANK).simplify_path()
	var bank: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(bank_path))
	var original_count := AudioServer.bus_count
	var original_gain := AudioServer.get_bus_volume_db(0)
	_mix.build(bank.mix)
	_check_tree(bank.mix.buses)
	root.add_child(_clock)
	_clock.start()
	_check.expect_eq(_clock.driver_name(), "Dummy", "Dummy playback")
	_check.expect_eq(AudioServer.get_mix_rate(), float(RATE), "mix rate")
	# Allow the driver's first buffer to establish the mix interval.
	await create_timer(0.12).timeout
	var buffer := _clock.audio_buffer_frames()
	_check.expect(buffer > 0, "measured audio buffer")
	var timing := await _measure(bank.mix.profiles.B[0], buffer)
	await _pause(buffer)
	_observe(bank_path, timing, buffer)
	_mix.teardown()
	_check.expect_eq(AudioServer.bus_count, original_count, "restore layout")
	_check.expect_eq(AudioServer.get_bus_volume_db(0), original_gain, "restore gain")
	_clock.queue_free()
	# Let the mixer consume the stop command before the SceneTree exits.
	await create_timer(2.0 * buffer / RATE).timeout
	quit(_check.finish("check_bindings"))


func _check_tree(buses: Dictionary) -> void:
	_check.expect_eq(AudioServer.bus_count, buses.size(), "bus count")
	for id: String in buses:
		var index := 0 if id == "master" else AudioServer.get_bus_index(id)
		_check.expect(index >= 0, id + " exists")
		if index < 0:
			continue
		var bus: Dictionary = buses[id]
		_check.expect_eq(_mix.bus_priority(id), int(bus.priority), id + " priority")
		_check.expect_eq(AudioServer.get_bus_volume_db(index), float(bus.gain_db), id + " gain")
		if index > 0:
			var parent := "Master" if bus.parent == "master" else String(bus.parent)
			_check.expect_eq(String(AudioServer.get_bus_send(index)), parent, id + " send")


func _measure(rule: Dictionary, buffer: int) -> Dictionary:
	var bus := AudioServer.get_bus_index(rule.bus)
	var start := _clock.frame()
	var due := start + int(rule.attack_frames)
	_mix.trigger(rule.trigger, start)
	var reached := -1
	var reached_us := 0
	var last := start
	var began := Time.get_ticks_usec()
	var previous := began
	var worst_us := 0
	var worst_delta := 0
	var ticks := 0
	var monotone := true
	while previous - began < 1000000:
		await process_frame
		var now := Time.get_ticks_usec()
		var current := _clock.frame()
		monotone = monotone and current >= last
		worst_us = maxi(worst_us, now - previous)
		var wall_frames := roundi((now - previous) * RATE / 1e6)
		worst_delta = maxi(worst_delta, absi(current - last - wall_frames))
		previous = now
		last = current
		ticks += 1
		_mix.tick(current)
		if reached < 0 and AudioServer.get_bus_volume_db(bus) == -5.0:
			reached = current
			reached_us = now
	var interval := ceili(worst_us * RATE / 1e6)
	var drift := last - start - roundi((previous - began) * RATE / 1e6)
	print(
		(
			"process mean_us=%d max_us=%d buffer=%d max_delta_error=%d drift=%d duck_late=%d"
			% [
				roundi(float(previous - began) / ticks),
				worst_us,
				buffer,
				worst_delta,
				drift,
				reached - due
			]
		)
	)
	_check.expect(monotone, "monotone across WAV wrap")
	_check.expect(absi(drift) < buffer, "one second of playback within a buffer")
	_check.expect(reached >= due and reached - due <= interval, "music -5 dB within one tick")
	_mix.trigger(rule.trigger, last)
	_mix.trigger(rule.trigger, last + 1)
	_mix.tick(last + int(rule.attack_frames))
	_check.expect_eq(AudioServer.get_bus_volume_db(bus), -5.0, "overlap uses deepest duck")
	_mix.apply_profile("A")
	_mix.trigger(rule.trigger, last)
	_mix.tick(last + int(rule.attack_frames))
	_check.expect_eq(AudioServer.get_bus_volume_db(bus), 0.0, "profile A clears and bypasses ducks")
	return {
		"start": start, "due": due, "reached": reached, "wall_us": reached_us, "interval": interval
	}


func _pause(buffer: int) -> void:
	_clock.set_paused(true)
	var frozen := _clock.frame()
	var began := Time.get_ticks_usec()
	var still := true
	while Time.get_ticks_usec() - began < 300000:
		await process_frame
		still = still and _clock.frame() == frozen
	_check.expect(still, "frozen for 300 ms")
	_clock.set_paused(false)
	began = Time.get_ticks_usec()
	await create_timer(0.2).timeout
	var elapsed := roundi((Time.get_ticks_usec() - began) * RATE / 1e6)
	_check.expect_near(_clock.frame() - frozen, elapsed, buffer, "resume without pause drift")


func _observe(path: String, timing: Dictionary, buffer: int) -> void:
	var meta := {
		"engine": Engine.get_version_info().string,
		"driver": _clock.driver_name(),
		"bank_sha256": FileAccess.get_sha256(path),
		"clock":
		{
			"source": "silent transport stream position + AudioServer.get_time_since_last_mix()",
			"label": "Dummy",
			"audio_buffer_frames": buffer,
			"process_interval_frames": timing.interval,
		}
	}
	var observer := TideObserver.new(meta)
	(
		observer
		. record(
			"duck",
			"transition",
			timing.reached,
			{
				"wall_us": timing.wall_us,
				"request_frame": timing.start,
				"due_frame": timing.due,
				"observed_frame": timing.reached,
				"measured": true,
			}
		)
	)
	observer.record("scheduler", "level_applied", 0, {"vector": true, "voices": 99})
	var output := ProjectSettings.globalize_path(OUTPUT).simplify_path()
	_check.expect_eq(observer.write(output), OK, "write engine.json")
	var doc: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(output))
	_check.expect_eq(int(doc.summary.peak_voices), 0, "exclude vectors")
	_check.expect_eq(int(doc.summary.worst_error_frames), timing.reached - timing.due, "error")
	_check.expect_eq(int(doc.summary.tolerance_frames), buffer + timing.interval, "tolerance")
	_check.expect_eq(int(doc.summary.misses), 0, "no misses")

	_check.expect_eq(int(doc.observations[0].wall_us), timing.wall_us, "sample time preserved")
	_check.expect_eq(float(doc.clock.output_latency), AudioServer.get_output_latency(), "latency")
	_check_summary(meta, buffer + timing.interval)


func _check_summary(meta: Dictionary, tolerance: int) -> void:
	var observer := TideObserver.new(meta)
	var now := _clock.frame()
	for error: int in [0, -tolerance, tolerance + 1]:
		(
			observer
			. record(
				"music",
				"level_applied",
				now,
				{
					"request_frame": 0,
					"due_frame": now - error,
					"observed_frame": now,
					"measured": true,
				}
			)
		)
	observer.record("events", "play", now, {"voices": 3, "stolen": [1, 2]})
	observer.record("events", "play", now, {"status": "dropped"})
	var summary := observer.summary()
	_check.expect_eq(summary.counts.music, 3, "include exact boundary")
	_check.expect_eq(summary.misses, 1, "strict tolerance")
	_check.expect_eq(summary.p95_error_frames, tolerance + 1, "p95")
	_check.expect_near(
		summary.mean_error_frames, (2 * tolerance + 1) / 3.0, 0.001, "mean absolute error"
	)
	_check.expect_eq(summary.peak_voices, 3, "voice peak")
	_check.expect_eq(summary.drops, 1, "drops")
	_check.expect_eq(summary.steals, 2, "steals")
