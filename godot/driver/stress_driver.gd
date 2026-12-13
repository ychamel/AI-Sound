extends SceneTree
## Run isolated vectors and live Dummy cases against one exported game bank.

class Evidence extends TideObserver:
	# Engines are reopened per case. Preserve the longest measured update across them.
	var longest := 0
	var intervals: Array[int] = []
	var last_tick := 0
	var latest: Dictionary

	func sample_interval() -> void:
		var now := Time.get_ticks_usec()
		if last_tick > 0:
			intervals.append(ceili((now - last_tick) * TideClock.RATE / 1e6))
		last_tick = now

	func configure(meta: Dictionary) -> void:
		longest = maxi(longest, int(meta.clock.get("process_interval_frames", 0)))
		latest = meta.duplicate(true)
		super(meta)

	func finalize_intervals() -> void:
		if intervals.is_empty():
			return
		# Keep stalls visible without letting a single hitch widen the timing gate.
		intervals.sort()
		latest.clock.process_interval_frames = intervals[intervals.size() / 2]
		latest.clock.process_interval_statistic = "median live process interval"
		latest.clock.max_process_interval_frames = maxi(longest, intervals.back())
		super.configure(latest)


var observer: Evidence
var failed := false


func _initialize() -> void:
	_run.call_deferred()


func _option(args: PackedStringArray, key: String, fallback: String) -> String:
	var index := args.find(key)
	return args[index + 1] if index >= 0 and index + 1 < args.size() else fallback


func _result(id: String, result: Dictionary) -> void:
	var ok := bool(result.get("ok", false))
	failed = failed or not ok
	result.status = "pass" if ok else "fail"
	observer.record(id, "result", int(result.get("frame", 0)), result)
	print(id, " ", result)


func _run() -> void:
	var args := OS.get_cmdline_user_args()
	var path := TideEngine.bank_path_from_args(args)
	var out := _option(args, "--out", "")
	var id := _option(args, "--case", "all")
	var cases := TideStressVectors.CASES + TideStressLive.CASES + ["clock_wrap"]
	if out.is_empty() or not args.has("--bank") or (id != "all" and not cases.has(id)):
		push_error("Use --bank PATH --out DIR [--case all|%s]" % "|".join(cases))
		quit(1)
		return
	if _option(args, "--audio-driver", "Dummy") != "Dummy" or AudioServer.get_driver_name() != "Dummy":
		push_error("Run headless with --audio-driver Dummy")
		quit(1)
		return
	if not out.is_absolute_path():
		out = ProjectSettings.globalize_path("res://../" + out).simplify_path()
	if DirAccess.make_dir_recursive_absolute(out) != OK:
		push_error("Cannot create output directory " + out)
		quit(1)
		return
	var bank := TideBank.open(path)
	if not bank.ok or bank.scene_trace("replay").is_empty() or bank.score("causeway").is_empty():
		push_error("Export a complete replay game bank at %s: %s" % [path, bank.errors])
		quit(1)
		return
	var wrap := TideStressWrap.new()
	if id in ["clock_wrap", "all"]:
		root.add_child(wrap)
		wrap.start()
	await create_timer(0.12).timeout
	observer = Evidence.new({"engine": "Godot " + Engine.get_version_info().string,
			"driver": wrap.driver_name(), "bank_sha256": bank.sha256,
			"clock": {"source": "looping WAV position + AudioServer.get_time_since_last_mix()",
			"label": wrap.driver_name(), "audio_buffer_frames": wrap.audio_buffer_frames()}})
	for name in cases:
		if id != "all" and id != name:
			continue
		if name == "clock_wrap":
			_result(name, await wrap.finish())
		elif name in TideStressVectors.CASES:
			var vectors := TideStressVectors.new()
			vectors.bank = bank
			vectors.observer = observer
			_result(name, vectors.run(name))
		else:
			var live := TideStressLive.new()
			live.bank = bank
			live.observer = observer
			observer.last_tick = 0
			process_frame.connect(observer.sample_interval)
			_result(name, await live.run(self, name, path))
			process_frame.disconnect(observer.sample_interval)
	observer.finalize_intervals()
	wrap.free()
	await create_timer(0.2).timeout
	var error := observer.write(out.path_join("engine.json"))
	if error != OK:
		push_error("Cannot write engine.json in %s: %s" % [out, error_string(error)])
	print(observer.summary())
	quit(int(failed or error != OK or observer.summary().misses > 0))
