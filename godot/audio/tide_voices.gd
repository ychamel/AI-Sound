class_name TideVoices
extends RefCounted
## Tracks active voice budgets and deterministic stealing without engine calls.

var _max_voices: int
var _voices: Array[Dictionary] = []
var _next_voice_id: int = 0
var _request_order: int = 0


func _init(max_voices: int) -> void:
	_max_voices = maxi(max_voices, 0)


## Asks for a voice. Returns {accepted, reason, stolen:Array[int], voice_id, active}.
func request(event: Dictionary, bus_priority: int, emitter: String, frame: int, duration_frames: int = -1) -> Dictionary:
	var request_order := _request_order
	_request_order += 1

	var event_id := str(event.get("id", ""))
	var polyphony := int(event.get("polyphony", _max_voices))
	var event_voices: Array[Dictionary] = []
	for voice in _voices:
		if str(voice["event_id"]) == event_id:
			event_voices.append(voice)

	var stolen: Array[int] = []
	var reason := ""
	if polyphony <= 0:
		return _dropped("voice_budget", stolen)
	if event_voices.size() >= polyphony:
		var oldest := event_voices[0]
		for voice in event_voices:
			if _is_older(voice, oldest):
				oldest = voice
		var oldest_id := int(oldest["voice_id"])
		end(oldest_id)
		stolen.append(oldest_id)
		reason = "polyphony"
	elif _voices.size() >= _max_voices:
		var incoming := _rank_entry(event, bus_priority, frame, request_order)
		var weakest := incoming
		var weakest_is_incoming := true
		for voice in _voices:
			if _is_weaker(voice, weakest):
				weakest = voice
				weakest_is_incoming = false
		if weakest_is_incoming:
			return _dropped("voice_budget", stolen)

		var weakest_id := int(weakest["voice_id"])
		end(weakest_id)
		stolen.append(weakest_id)
		reason = "stolen:%d" % weakest_id

	var voice_id := _next_voice_id
	_next_voice_id += 1
	var end_frame := -1
	if duration_frames >= 0:
		end_frame = frame + duration_frames
	_voices.append({
		"voice_id": voice_id,
		"event_id": event_id,
		"event_priority": int(event.get("priority", 0)),
		"bus_priority": bus_priority,
		"emitter": emitter,
		"start_frame": frame,
		"request_order": request_order,
		"end_frame": end_frame,
	})
	return {
		"accepted": true,
		"reason": reason,
		"stolen": stolen,
		"voice_id": voice_id,
		"active": active_count(),
	}


func begin_release(voice_id: int, frame: int, release_frames: int) -> void:
	for voice in _voices:
		if int(voice["voice_id"]) == voice_id:
			voice["end_frame"] = frame + maxi(release_frames, 0)
			return


func end(voice_id: int) -> void:
	for index in _voices.size():
		if int(_voices[index]["voice_id"]) == voice_id:
			_voices.remove_at(index)
			return


## Expires voices whose end frame has passed; returns their ids in request order.
func advance(frame: int) -> Array[int]:
	var ended: Array[int] = []
	var remaining: Array[Dictionary] = []
	for voice in _voices:
		var end_frame := int(voice["end_frame"])
		if end_frame >= 0 and frame >= end_frame:
			ended.append(int(voice["voice_id"]))
		else:
			remaining.append(voice)
	_voices = remaining
	return ended


func active_count() -> int:
	return _voices.size()


func active_ids_for(event_id: String) -> Array[int]:
	var ids: Array[int] = []
	for voice in _voices:
		if str(voice["event_id"]) == event_id:
			ids.append(int(voice["voice_id"]))
	return ids


func _dropped(reason: String, stolen: Array[int]) -> Dictionary:
	return {
		"accepted": false,
		"reason": reason,
		"stolen": stolen,
		"voice_id": -1,
		"active": active_count(),
	}


func _rank_entry(event: Dictionary, bus_priority: int, frame: int, request_order: int) -> Dictionary:
	return {
		"event_priority": int(event.get("priority", 0)),
		"bus_priority": bus_priority,
		"start_frame": frame,
		"request_order": request_order,
	}


func _is_weaker(left: Dictionary, right: Dictionary) -> bool:
	for key in ["event_priority", "bus_priority", "start_frame", "request_order"]:
		var left_value := int(left[key])
		var right_value := int(right[key])
		if left_value != right_value:
			return left_value < right_value
	return false


func _is_older(left: Dictionary, right: Dictionary) -> bool:
	var left_frame := int(left["start_frame"])
	var right_frame := int(right["start_frame"])
	if left_frame != right_frame:
		return left_frame < right_frame
	return int(left["request_order"]) < int(right["request_order"])
