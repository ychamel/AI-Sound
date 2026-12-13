## Supplies movement and interact input to the same walk used by the keyboard.
extends RefCounted
class_name TideAutowalk

enum Stage { APPROACH, RETREAT, RETURN, ATTEMPT, RELEASE, OPEN, CROSS, FINISH }

var direction := Vector2.UP
var hold := false
var finished := false
var _stage := Stage.APPROACH
var _elapsed := 0.0


func tick(walk: TideWalk, delta: float) -> void:
	_elapsed += delta
	var z := walk.camera.position.z
	match _stage:
		Stage.APPROACH:
			if z <= -26.0:
				direction = Vector2.DOWN
				_stage = Stage.RETREAT
		Stage.RETREAT:
			if z >= -20.0:
				direction = Vector2.UP
				_stage = Stage.RETURN
		Stage.RETURN:
			if walk.in_reach():
				direction = Vector2.ZERO
				hold = true
				_stage = Stage.ATTEMPT
		Stage.ATTEMPT:
			if walk.progress >= 0.25:
				hold = false
				_elapsed = 0.0
				_stage = Stage.RELEASE
		Stage.RELEASE:
			if _elapsed >= 0.75:
				hold = true
				_stage = Stage.OPEN
		Stage.OPEN:
			if walk.unlocked:
				hold = false
				direction = Vector2.UP
				_stage = Stage.CROSS
		Stage.CROSS:
			if z <= -49.0:
				direction = Vector2.ZERO
				_elapsed = 0.0
				_stage = Stage.FINISH
		Stage.FINISH:
			finished = _elapsed >= 0.5
