class_name TideSelection
extends RefCounted
## Stable take selection and cooldown per trace.v1 (hash of seed|event|emitter|count); pure logic, no engine calls.

func _init(_seed: int) -> void:
	push_error("TideSelection not implemented")

## Applies parameter defaults and validates names and domains. Returns {ok, params, error}.
func merge_params(_event: Dictionary, _params: Dictionary) -> Dictionary:
	return {"ok": false, "params": {}, "error": "not implemented"}

func in_cooldown(_event: Dictionary, _emitter: String, _frame: int) -> bool:
	return false

## Chooses the take for the next accepted play without changing state. Returns {take, count}.
func peek(_event: Dictionary, _emitter: String, _params: Dictionary) -> Dictionary:
	return {}

## Records an accepted play: advances the sequence, remembers the take and frame.
func commit(_event: Dictionary, _emitter: String, _take_id: String, _frame: int) -> void:
	pass
