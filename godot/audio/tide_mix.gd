class_name TideMix
extends RefCounted
## Owns the bank bus layout and evaluates the active profile's duck envelopes.

var _original: AudioBusLayout
var _buses: Dictionary
var _profiles: Dictionary
var _indices: Dictionary[String, int] = {}
var _rules: Array
var _active: Array[Dictionary] = []


func build(mix: Dictionary) -> void:
	teardown()
	_original = AudioServer.generate_bus_layout()
	AudioServer.set_bus_layout(AudioBusLayout.new())
	_buses = mix.buses
	_profiles = mix.profiles
	_indices["master"] = 0
	for id: String in _buses:
		_add_bus(id)
	apply_profile("B")


func _add_bus(id: String) -> int:
	if not _indices.has(id):
		# Godot sends only to lower indices, regardless of manifest key order.
		var parent := _add_bus(_buses[id].parent)
		var index := AudioServer.bus_count
		AudioServer.add_bus()
		AudioServer.set_bus_name(index, id)
		AudioServer.set_bus_send(index, AudioServer.get_bus_name(parent))
		_indices[id] = index
	return _indices[id]


func bus_priority(id: String) -> int:
	return int(_buses[id].priority)


func apply_profile(profile: String) -> void:
	_active.clear()
	_rules = _profiles[profile]
	tick(0)


func trigger(event_id: String, frame: int) -> void:
	for rule: Dictionary in _rules:
		if rule.trigger == event_id:
			var length := int(rule.attack_frames) + int(rule.hold_frames) + int(rule.release_frames)
			_active.append({"rule": rule, "start": frame, "end": frame + length})


func duck_db(bus: String, frame: int) -> float:
	var depth := 0.0
	for envelope in _active:
		var rule: Dictionary = envelope.rule
		if rule.bus == bus:
			var value := TideDuck.db_at(
				rule.depth_db,
				int(rule.attack_frames),
				int(rule.hold_frames),
				int(rule.release_frames),
				frame - int(envelope.start)
			)
			depth = minf(depth, value)
	return depth


func tick(frame: int) -> void:
	for i in range(_active.size() - 1, -1, -1):
		if frame >= _active[i].end:
			_active.remove_at(i)
	for id in _indices:
		var gain := float(_buses[id].gain_db) + duck_db(id, frame)
		AudioServer.set_bus_volume_db(_indices[id], gain)


func snapshot(frame: int) -> Array[Dictionary]:
	var saved := _active.duplicate()
	for i in saved.size():
		saved[i] = saved[i].duplicate()
		saved[i].start -= frame
		saved[i].end -= frame
	return saved


func restore(saved: Array[Dictionary], frame: int) -> void:
	_active.clear()
	for item in saved:
		var envelope := item.duplicate()
		envelope.start += frame
		envelope.end += frame
		_active.append(envelope)
	tick(frame)


func teardown() -> void:
	if _original != null:
		AudioServer.set_bus_layout(_original)
		_original = null
	_indices.clear()
	_active.clear()
