class_name TideMusicSchedule
extends RefCounted
## Quantized level and section changes on a transport clock independent of score loops.

## Every decision in request order, updated in place on resolution.
var decisions: Array[Dictionary] = []

var _music: Dictionary
var _sections: Dictionary = {}
var _initial_section: String
var _initial_level: int
var _section: String
var _level: int
var _entered := 0
var _spent := -1
var _pending: Array[Dictionary] = []

func _init(score: Dictionary, section: String, level: int) -> void:
	_music = score
	for part: Dictionary in score["sections"]:
		_sections[part["id"]] = part
	_initial_section = section
	_initial_level = level
	_section = section
	_level = level

## Uncapped for non-looping sections so scheduling and playback can detect exhaustion.
static func position(part: Dictionary, elapsed: int) -> int:
	var start := int(part["start_frame"])
	if part["loop"]:
		elapsed %= int(part["end_frame"]) - start
	return start + elapsed

func request_level(level: int, frame: int) -> Dictionary:
	advance(frame)
	if level < 0 or level > 2:
		push_error("INVALID_INPUT: level %d must be in 0..2" % level)
		return {}
	return _request("level", level, _level, frame, _music["level_quantize"], _music)

func request_section(section: String, frame: int) -> Dictionary:
	advance(frame)
	if not _sections.has(section):
		push_error("BAD_REFERENCE: unknown section %s" % section)
		return {}
	for rule: Dictionary in _music["transitions"]:
		if rule["from"] == _section and rule["to"] == section:
			return _request("section", section, _section, frame, rule["quantize"], rule)
	return _request("section", section, _section, frame, "bar", _music)

func _request(kind: String, value: Variant, current: Variant, frame: int,
		quantize: String, rule: Dictionary) -> Dictionary:
	for prior: Dictionary in _pending:
		if prior["kind"] == kind and prior["value"] == value:
			return {}
	_cancel(kind, frame)
	if value == current:
		return {}
	var row := {
		"kind": kind, "value": value, "request_frame": frame,
		"status": "pending", "fade_frames": int(rule["fade_frames"])
	}
	if rule.has("stinger_event_id"):
		row["stinger_event_id"] = rule["stinger_event_id"]
	_set_due(row, frame, quantize)
	decisions.append(row)
	_pending.append(row)
	advance(frame)
	return row

func _cancel(kind: String, frame: int) -> void:
	for row: Dictionary in _pending:
		if row["kind"] == kind:
			row["status"] = "cancelled"
			row["resolved_frame"] = frame
			_pending.erase(row)
			return

func _set_due(row: Dictionary, frame: int, quantize: String) -> void:
	if quantize == "now":
		row["due_frame"] = frame
		return
	var part: Dictionary = _sections[_section]
	var pos := position(part, frame - _entered)
	var first := pos + int(_spent == frame)
	var end := int(part["end_frame"])
	if first > end:
		row.erase("due_frame")
		return
	var grid: Array = _music["beats" if quantize == "beat" else "bars"]
	var index := grid.bsearch(first)
	var boundary := mini(int(grid[index]), end) if index < grid.size() else end
	row["due_frame"] = frame + boundary - pos

## Resolve the earliest deadline repeatedly. Strict comparison keeps ties in request order.
func advance(frame: int) -> Array[Dictionary]:
	var applied: Array[Dictionary] = []
	while not _pending.is_empty():
		var next: Dictionary = {}
		for row: Dictionary in _pending:
			if not row.has("due_frame") or row["due_frame"] > frame:
				continue
			if next.is_empty() or row["due_frame"] < next["due_frame"]:
				next = row
		if next.is_empty():
			break
		_pending.erase(next)
		_spent = next["due_frame"]
		next["resolved_frame"] = _spent
		next["status"] = "applied"
		applied.append(next)
		if next["kind"] == "level":
			_level = next["value"]
		else:
			_section = next["value"]
			_entered = _spent
			# Only a level can remain. A tied deadline already belongs to this batch.
			for level: Dictionary in _pending:
				if level.get("due_frame") != _spent:
					_set_due(level, _spent, _music["level_quantize"])
	return applied

func state(frame: int) -> Dictionary:
	advance(frame)
	var part: Dictionary = _sections[_section]
	var pos := position(part, frame - _entered)
	return {
		"frame": frame, "section": _section, "level": _level,
		"score_frame": mini(pos, int(part["end_frame"])), "pending": _pending.duplicate(true)
	}

## Replay requests up to and including the seek frame, preserving ties.
func seek(frame: int, history: Array) -> void:
	decisions.clear()
	_pending.clear()
	_section = _initial_section
	_level = _initial_level
	_entered = 0
	_spent = -1
	for action: Dictionary in history:
		var at := int(action["frame"])
		if at > frame:
			break
		match action["op"]:
			"level":
				request_level(int(action["value"]), at)
			"section":
				request_section(action["value"], at)
			"cancel":
				advance(at)
				_cancel(action.get("target", action.get("value")), at)
	advance(frame)
