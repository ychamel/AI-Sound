class_name TideObserver
extends RefCounted
## Writes sampled engine evidence and aggregates non-vector observations.

var _meta: Dictionary
var _rows: Array[Dictionary] = []
var _invalid := false


func _init(meta: Dictionary) -> void:
	configure(meta)


func configure(meta: Dictionary) -> void:
	_meta = meta.duplicate(true)
	if not _meta.has("clock"):
		_meta.clock = {}
	var clock: Dictionary = _meta.clock
	clock.output_latency = AudioServer.get_output_latency()
	var buffer := int(clock.get("audio_buffer_frames", _meta.get("audio_buffer_frames", 0)))
	var process := int(
		clock.get("process_interval_frames", _meta.get("process_interval_frames", 0))
	)
	clock.audio_buffer_frames = buffer
	clock.process_interval_frames = process
	clock.tolerance_frames = (
		buffer + process
		if buffer and process
		else int(_meta.get("tolerance_frames", clock.get("tolerance_frames", buffer + process)))
	)


func record(case_name: String, op: String, frame: int, extra: Dictionary = {}) -> void:
	var row := extra.duplicate(true)
	row.merge(
		{
			"case": case_name,
			"op": op,
			"frame": frame,
			"wall_us": extra.get("wall_us", Time.get_ticks_usec())
		},
		true
	)
	var applied := op in ["level_applied", "section_applied", "transition"]
	if (
		not row.get("vector", false)
		and (applied or (row.has("due_frame") and row.get("measured", false)))
	):
		if row.get("measured") != true or not row.has("observed_frame") or not row.has("due_frame"):
			_invalid = true
			push_error("Missing transition measurement for %s/%s" % [case_name, op])
			return
		row.error_frames = int(row.observed_frame) - int(row.due_frame)
	_rows.append(row)


func summary() -> Dictionary:
	var counts := {}
	var errors: Array[int] = []
	var total := 0
	var peak := 0
	var misses := 0
	var drops := 0
	var steals := 0
	var tolerance := int(_meta.clock.tolerance_frames)
	for row in _rows:
		if row.get("vector", false):
			continue
		counts[row.case] = int(counts.get(row.case, 0)) + 1
		peak = maxi(peak, int(row.get("voices", 0)))
		if row.get("status") == "dropped":
			drops += 1
		var stolen: Variant = row.get("stolen", [])
		steals += int(not stolen.is_empty()) if stolen is String else stolen.size()
		if row.get("measured", false) and row.has("due_frame"):
			var error := absi(int(row.error_frames))
			errors.append(error)
			total += error
			if error > tolerance:
				misses += 1
	errors.sort()
	return {
		"counts": counts,
		"transitions": errors.size(),
		"worst_error_frames": errors.back() if errors else 0,
		"mean_error_frames": float(total) / errors.size() if errors else 0.0,
		"p95_error_frames": errors[ceili(errors.size() * 0.95) - 1] if errors else 0,
		"peak_voices": peak,
		"drops": drops,
		"steals": steals,
		"misses": misses,
		"tolerance_frames": tolerance,
	}


func write(path: String) -> Error:
	if _invalid:
		return ERR_INVALID_DATA
	var file := FileAccess.open(path, FileAccess.WRITE)
	if file == null:
		return FileAccess.get_open_error()
	var document := {
		"version": 1,
		"engine": _meta.engine,
		"driver": _meta.driver,
		"sample_rate": TideClock.RATE,
		"bank_sha256": _meta.bank_sha256,
		"clock": _meta.clock,
		"observations": _rows,
		"summary": summary(),
	}
	file.store_string(JSON.stringify(document, "\t"))
	file.flush()
	return file.get_error()
