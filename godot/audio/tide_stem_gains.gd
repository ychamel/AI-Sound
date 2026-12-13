class_name TideStemGains
extends RefCounted
## Samples linear stem gates and equal-power section voices from live scheduler rows.

var _sections: Dictionary = {}
var _stems: Dictionary
var _initial: Dictionary
var _decisions: Array

func _init(music: Dictionary, initial: Dictionary, decisions: Array) -> void:
	for part: Dictionary in music["sections"]:
		_sections[part["id"]] = part
	_stems = music["stems"]
	_initial = initial
	_decisions = decisions

static func _progress(elapsed: int, duration: int) -> float:
	return 1.0 if elapsed >= duration else float(elapsed) / duration

## Each kind resolves in request order because it has only one pending slot.
func gate_gain(stem_id: String, frame: int) -> float:
	var threshold := int(_stems[stem_id]["min_level"])
	var target := float(int(_initial["level"]) >= threshold)
	var source := target
	var start := 0
	var duration := 0
	for row: Dictionary in _decisions:
		if row["kind"] != "level" or row["status"] != "applied":
			continue
		var at := int(row["resolved_frame"])
		if at > frame:
			break
		source = lerpf(source, target, _progress(at - start, duration))
		target = float(int(row["value"]) >= threshold)
		start = at
		duration = int(row["fade_frames"])
	return lerpf(source, target, _progress(frame - start, duration))

## Walk backward so overlapping fades multiply every earlier voice by the outgoing gain.
func voice_gains(frame: int) -> Array[Dictionary]:
	var voices: Array[Dictionary] = []
	var outgoing := 1.0
	for index in range(_decisions.size() - 1, -1, -1):
		var row: Dictionary = _decisions[index]
		if row["kind"] != "section" or row["status"] != "applied":
			continue
		var elapsed := frame - int(row["resolved_frame"])
		if elapsed < 0:
			continue
		var progress := _progress(elapsed, int(row["fade_frames"]))
		var angle := PI * 0.5 * progress
		_add_voice(voices, row["value"], elapsed, outgoing * sin(angle))
		if progress == 1.0:
			return voices
		outgoing *= cos(angle)
	_add_voice(voices, _initial["section"], frame, outgoing)
	return voices

func _add_voice(voices: Array[Dictionary], section: String, elapsed: int, gain: float) -> void:
	var part: Dictionary = _sections[section]
	var pos := TideMusicSchedule.position(part, elapsed)
	if pos < int(part["end_frame"]):
		voices.push_front({"section": section, "score_frame": pos, "gain": gain})
