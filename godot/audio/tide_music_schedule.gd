class_name TideMusicSchedule
extends RefCounted
## Quantized level/section scheduling on the transport frame per trace.v1; pure logic.

## Every decision in request order (rows mutate in place when applied or cancelled).
var decisions: Array[Dictionary] = []

func _init(_score: Dictionary, _section: String, _level: int) -> void:
	push_error("TideMusicSchedule not implemented")

## Returns the new Decision row; redundant requests produce no row but cancel a pending one.
func request_level(_level: int, _frame: int) -> Dictionary:
	return {}

func request_section(_section: String, _frame: int) -> Dictionary:
	return {}

## Applies everything due at or before frame; returns the rows applied (in order).
func advance(_frame: int) -> Array[Dictionary]:
	return []

## {frame, section, level, score_frame, pending:Array[Dictionary]} at a transport frame (M spec transport.md).
func state(_frame: int) -> Dictionary:
	return {}

## Rebuilds state at frame by replaying history [{frame, op:"level"|"section"|"cancel", value}].
func seek(_frame: int, _history: Array) -> void:
	pass
