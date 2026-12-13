class_name TideEventPlayer
extends Node
## Plays bank events on a bounded pool, including spatial routing and release tails.

signal voice_finished(event_id: String, emitter: String, status: String)


class Slot extends AudioStreamPlayer:
	var voice_id := -1
	var sequence := 0
	var event: Dictionary
	var emitter: String
	var params: Dictionary
	var take: Dictionary
	var position: Vector3
	var fade_start := -1
	var tail := false
	var pan_bus: StringName
	var panner: AudioEffectPanner

	func apply_pause(paused: bool) -> void:
		var immediate: bool = event.get("family") == "ui" and not event.spatial
		stream_paused = paused and not immediate


var _bank: TideBank
var _mix: TideMix
var _clock: TideClock
var _selection: TideSelection
var _voices: TideVoices
var _cap: int
var _live: Dictionary[int, Slot] = {}
var _free: Array[Slot] = []
var _joined: Dictionary[String, AudioStreamWAV] = {}
var _listener := Vector3.ZERO
var _yaw := 0.0
var _paused := false
var _sequence := 0
var _drops := 0
var _steals := 0


func _init(bank: TideBank, mix: TideMix, clock: TideClock, seed: int) -> void:
	_bank = bank
	_mix = mix
	_clock = clock
	_selection = TideSelection.new(seed)
	_cap = int(bank.mix().max_voices)
	_voices = TideVoices.new(_cap)


func _ready() -> void:
	for i in _cap:
		var slot := Slot.new()
		add_child(slot)
		slot.finished.connect(_finished.bind(slot))
		_free.append(slot)


func play(
	event_id: String, emitter: String, params: Dictionary = {},
	position := Vector3.ZERO, layer := ""
) -> Dictionary:
	var frame := _clock.frame()
	_advance(frame)
	var row := {
		"frame": frame, "event_id": event_id, "emitter": emitter, "layer": layer,
		"params": params.duplicate(), "stolen_voice_ids": []
	}
	var event := _bank.event(event_id)
	if event.is_empty():
		return _drop(row, "unknown_event")
	var merged := _selection.merge_params(event, params)
	if not merged.ok:
		return _drop(row, merged.error)
	row.params = merged.params
	# Even UI uses transport time. Positive cooldowns cannot elapse during pause.
	if _selection.in_cooldown(event, emitter, frame):
		return _drop(row, "cooldown")
	var take: Dictionary = _selection.peek(event, emitter, merged.params).take
	if take.is_empty():
		return _drop(row, "no_take")
	var budget := _voices.request(event, _mix.bus_priority(event.bus), emitter, frame)
	if not budget.accepted:
		return _drop(row, budget.reason)
	_displace(row, budget)
	_selection.commit(event, emitter, take.id, frame)
	_activate(budget.voice_id, event, emitter, merged.params, take, position)
	_mix.trigger(event_id, frame)
	row.merge({
		"status": "played", "take_id": take.id, "cue_id": take.cue_id,
		"asset_id": _bank.cue(take.cue_id).asset_id, "position": [position.x, position.y, position.z],
		"gain_db": take.gain_db, "pitch_st": take.pitch_st
	})
	return row


func _activate(voice_id: int, event: Dictionary, emitter: String, params: Dictionary,
		take: Dictionary, position: Vector3) -> void:
	var slot: Slot = _free.pop_back()
	slot.sequence = _sequence
	slot.voice_id = voice_id
	_live[slot.voice_id] = slot
	slot.event = event
	slot.emitter = emitter
	slot.params = params.duplicate()
	slot.take = take
	slot.position = position
	slot.fade_start = -1
	slot.tail = false
	_route(slot)
	_start(slot, _stream(event, take.cue_id))


func _displace(row: Dictionary, budget: Dictionary) -> void:
	var displaced := PackedStringArray()
	for id: int in budget.stolen:
		var victim := _live[id]
		displaced.append("%s:%s" % [victim.event.id, victim.emitter])
		_recycle(victim, "stolen")
	if not displaced.is_empty():
		_steals += displaced.size()
		row.stolen = ",".join(displaced)
		row.stolen_voice_ids = budget.stolen
		row.reason = budget.reason


func _drop(row: Dictionary, reason: String) -> Dictionary:
	_drops += 1
	row.status = "dropped"
	row.reason = reason
	return row


func _once(cue_id: String) -> AudioStreamWAV:
	var wav := _bank.cue_stream(cue_id)
	if wav.loop_mode != AudioStreamWAV.LOOP_DISABLED:
		wav = wav.duplicate() as AudioStreamWAV
		wav.loop_mode = AudioStreamWAV.LOOP_DISABLED
	return wav


## Build and cache joined sustains here. TideBank's shared cue streams remain untouched.
func _stream(event: Dictionary, cue_id: String) -> AudioStreamWAV:
	if event.behavior == "one_shot":
		return _once(cue_id)
	var body := _bank.cue_stream(cue_id)
	if event.behavior != "sustain" or not event.has("start_cue_id"):
		return body
	# Playlist advances at WAV length even for looping tracks. A single PCM
	# stream plays the intro exactly once and wraps at the shifted cue bounds.
	var key := "%s:%s" % [event.start_cue_id, cue_id]
	if not _joined.has(key):
		var intro := _bank.cue_stream(event.start_cue_id)
		var wav := body.duplicate() as AudioStreamWAV
		var offset := _bank.cue_frames(event.start_cue_id)
		wav.data = intro.data + body.data
		wav.loop_begin = offset + body.loop_begin
		wav.loop_end = offset + body.loop_end
		_joined[key] = wav
	return _joined[key]


func _start(slot: Slot, stream: AudioStreamWAV) -> void:
	slot.stream = stream
	_apply_take(slot)
	slot.play()
	slot.apply_pause(_paused)


func _apply_take(slot: Slot) -> void:
	slot.pitch_scale = pow(2.0, float(slot.take.pitch_st) / 12.0)
	_gain(slot, _clock.frame())


func _route(slot: Slot) -> void:
	var target: StringName = "Master" if slot.event.bus == "master" else slot.event.bus
	if not slot.event.spatial:
		slot.bus = target
		return
	if slot.panner == null:
		var index := AudioServer.bus_count
		AudioServer.add_bus()
		AudioServer.set_bus_name(index, "TidePan%d" % slot.get_instance_id())
		slot.pan_bus = AudioServer.get_bus_name(index)
		var mono := AudioEffectStereoEnhance.new()
		mono.pan_pullout = 0.0
		AudioServer.add_bus_effect(index, mono)
		slot.panner = AudioEffectPanner.new()
		AudioServer.add_bus_effect(index, slot.panner)
	AudioServer.set_bus_send(AudioServer.get_bus_index(slot.pan_bus), target)
	slot.bus = slot.pan_bus


func _gain(slot: Slot, frame: int) -> void:
	var gain := float(slot.take.gain_db)
	if slot.event.spatial:
		var spatial: Dictionary = _bank.mix().spatial
		gain += TideSpatial.gain_db(_listener, slot.position, spatial.reference_m, spatial.max_m)
		var pair := TideSpatial.pan_gains(TideSpatial.pan(_listener, _yaw, slot.position))
		# Godot's linear panner multiplies mono by (1-pan, 1+pan).
		slot.panner.pan = (pair.y - pair.x) / (pair.x + pair.y)
		var index := AudioServer.get_bus_index(slot.pan_bus)
		AudioServer.set_bus_volume_db(index, linear_to_db((pair.x + pair.y) * 0.5))
	if slot.fade_start >= 0:
		var elapsed := frame - slot.fade_start
		gain += linear_to_db(maxf(0.0, 1.0 - elapsed / float(slot.event.release_frames)))
	slot.volume_db = gain


func update(event_id: String, emitter: String, params: Dictionary) -> void:
	for id in _voices.active_ids_for(event_id):
		var slot := _live[id]
		if slot.emitter != emitter or slot.tail:
			continue
		var merged := _selection.merge_params(slot.event, slot.params.merged(params, true))
		if not merged.ok:
			continue
		# Reuse selection's modulation with the original take pinned, even
		# when the updated parameters would select a different take today.
		for source: Dictionary in slot.event.takes:
			if source.id == slot.take.id:
				var pinned := slot.event.duplicate()
				pinned.takes = [source.merged({"when": {}}, true)]
				slot.params = merged.params
				slot.take = _selection.peek(pinned, emitter, slot.params).take
				_apply_take(slot)
				break


func move_emitter(emitter: String, position: Vector3) -> void:
	for slot: Slot in _live.values():
		if slot.emitter == emitter and slot.event.spatial:
			slot.position = position
			_gain(slot, _clock.frame())


func set_listener(position: Vector3, yaw: float) -> void:
	_listener = position
	_yaw = yaw
	for slot: Slot in _live.values():
		if slot.event.spatial:
			_gain(slot, _clock.frame())


func stop(event_id: String, emitter: String) -> void:
	var frame := _clock.frame()
	for id in _voices.active_ids_for(event_id):
		var slot := _live[id]
		if slot.emitter == emitter and slot.fade_start < 0 and not slot.tail:
			slot.fade_start = frame
			_voices.begin_release(id, frame, int(slot.event.release_frames))
	_advance(frame)


func _process(_delta: float) -> void:
	_advance(_clock.frame())


func _advance(frame: int) -> void:
	for id in _voices.advance(frame):
		var slot := _live[id]
		var event := slot.event
		if event.behavior != "sustain" or not event.has("release_cue_id"):
			_recycle(slot)
			continue
		# The expired fade has just vacated both its event and global slot.
		var tail := _voices.request(event, _mix.bus_priority(event.bus), slot.emitter, frame)
		_live.erase(id)
		slot.voice_id = tail.voice_id
		_live[slot.voice_id] = slot
		slot.tail = true
		slot.fade_start = -1
		_start(slot, _once(event.release_cue_id))
	for slot: Slot in _live.values():
		if slot.fade_start >= 0:
			_gain(slot, frame)


## Mixer completion also retires UI voices while the transport frame is frozen.
func _finished(slot: Slot) -> void:
	if slot.voice_id >= 0 and not slot.playing:
		_voices.end(slot.voice_id)
		_recycle(slot)


func _recycle(slot: Slot, status := "ended") -> void:
	_live.erase(slot.voice_id)
	slot.voice_id = -1
	slot.stop()
	slot.stream = null
	_free.append(slot)
	voice_finished.emit(slot.event.id, slot.emitter, status)


## A release tail retains its slot's generation even though it gets a new voice ID.
func begin_sequence() -> Dictionary:
	_sequence += 1
	var beds := {}
	for slot: Slot in _live.values():
		if slot.event.behavior == "bed" and slot.fade_start < 0:
			beds[slot.voice_id] = {
				"event": slot.event, "emitter": slot.emitter, "params": slot.params,
				"take": slot.take, "position": slot.position
			}
	return beds


func cancel_sequence(beds: Dictionary) -> void:
	for slot: Slot in _live.values():
		if slot.sequence == _sequence or (beds.has(slot.voice_id) and slot.fade_start >= 0):
			_voices.end(slot.voice_id)
			_recycle(slot)
	# Restart only displaced or stopped beds, preserving their original take and selection count.
	for id: int in beds:
		var bed: Dictionary = beds[id]
		if _live.has(id):
			var slot := _live[id]
			slot.position = bed.position
			slot.params = bed.params
			slot.take = bed.take
			_apply_take(slot)
			continue
		var priority := _mix.bus_priority(bed.event.bus)
		var budget := _voices.request(bed.event, priority, bed.emitter, _clock.frame())
		if budget.accepted:
			_displace({}, budget)
			_activate(budget.voice_id, bed.event, bed.emitter, bed.params, bed.take, bed.position)


func set_paused(paused: bool) -> void:
	_paused = paused
	for slot: Slot in _live.values():
		slot.apply_pause(paused)


func stop_all() -> void:
	for slot: Slot in _live.values():
		_voices.end(slot.voice_id)
		_recycle(slot)


func stats() -> Dictionary:
	var orphans := 0
	for slot: Slot in _free:
		if slot.playing:
			orphans += 1
	return {
		"active": _voices.active_count(), "cap": _cap, "pooled": _free.size(),
		"drops": _drops, "steals": _steals, "orphans": orphans
	}


func _exit_tree() -> void:
	stop_all()
	for slot: Slot in _free:
		if slot.panner != null:
			var index := AudioServer.get_bus_index(slot.pan_bus)
			if index > 0:
				AudioServer.remove_bus(index)
