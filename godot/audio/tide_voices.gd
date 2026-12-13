class_name TideVoices
extends RefCounted
## Voice budget bookkeeping: per-event polyphony, global cap, steal/reject ranking (GOD-006); pure logic.

func _init(_max_voices: int) -> void:
	push_error("TideVoices not implemented")

## Asks for a voice. Returns {accepted, reason, stolen:Array[int], voice_id, active}.
func request(_event: Dictionary, _bus_priority: int, _emitter: String, _frame: int, _duration_frames: int = -1) -> Dictionary:
	return {"accepted": false, "reason": "not implemented", "stolen": [], "voice_id": -1, "active": 0}

func begin_release(_voice_id: int, _frame: int, _release_frames: int) -> void:
	pass

func end(_voice_id: int) -> void:
	pass

## Expires voices whose end frame has passed; returns their ids.
func advance(_frame: int) -> Array[int]:
	return []

func active_count() -> int:
	return -1

func active_ids_for(_event_id: String) -> Array[int]:
	return []
