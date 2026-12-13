## First-person movement, interaction and acoustic zones along the causeway.
extends RefCounted
class_name TideWalk

const WALK_MPS := 3.2
const STRIDE_M := 0.84
const HOLD_SECONDS := 1.8
const LOOK_SCALE := 0.0025

var camera: Camera3D
var unlocked := false
var inside := false
var progress := 0.0
var surface := "stone"
var _world: TideGateWorld
var _door: TideGateDoor
var _engine: TideEngine
var _stride := 0.0
var _approaching := false
var _held := false
var _approach_z: float
var _interact: Area3D
var _radius: float
var _inside_z: float


func _init(world: TideGateWorld, engine: TideEngine) -> void:
	_world = world
	_engine = engine
	_door = world.get_node("Gate/Door")
	_interact = world.get_node("GateInteract")
	_radius = _trigger_radius(_interact)
	_approach_z = _trigger_start(world.get_node("GateApproach"))
	_inside_z = _trigger_start(world.get_node("Inside"))
	camera = world.get_node("CaptureCamera")
	var spawn: Marker3D = world.get_node("Spawn")
	camera.position = spawn.position + Vector3.UP * 1.55
	camera.rotation = Vector3(-0.075, 0, 0)
	_engine.set_listener(camera.position, camera.rotation.y)
	_engine.play("coast", "zone", {}, Vector3.ZERO, "ambience")


func _trigger_radius(area: Area3D) -> float:
	var shape: SphereShape3D = area.get_node("CollisionShape3D").shape
	return shape.radius


func _trigger_start(area: Area3D) -> float:
	return area.position.z + _trigger_radius(area)


func look(motion: Vector2) -> void:
	camera.rotation.y -= motion.x * LOOK_SCALE
	camera.rotation.x = clampf(camera.rotation.x - motion.y * LOOK_SCALE, -1.35, 1.35)


func in_reach() -> bool:
	var offset := camera.position - _interact.position
	return Vector2(offset.x, offset.z).length() <= _radius


func advance(direction: Vector2, hold: bool, delta: float) -> void:
	var movement := Vector3(direction.x, 0, direction.y).rotated(Vector3.UP, camera.rotation.y)
	var previous := camera.position
	var target := previous + movement.limit_length() * WALK_MPS * delta
	var gate := TideGateWorld.ENTRANCE_Z
	var limit := TideGateWorld.COURTYARD_END_Z + 1.0 if unlocked else gate + 1.5
	target.z = clampf(target.z, limit, 2.0)
	# Keep the player clear of the pillars, including on the way back out.
	var width := 3.35 if target.z < gate else TideGateWorld.PATH_HALF_WIDTH - 0.35
	if absf(target.z - gate) < 1.5:
		width = 1.45
	target.x = clampf(target.x, -width, width)
	camera.position = target
	_engine.set_listener(target, camera.rotation.y)
	_steps(previous.distance_to(target), delta)
	_zones(target.z)
	_interact_gate(hold, delta)


func _steps(distance: float, delta: float) -> void:
	# The limestone threshold and interior have the same bank material as stone.
	surface = "wet_wood" if _world.surface_at(camera.position) == "wet_wood" else "stone"
	_stride += distance
	while _stride >= STRIDE_M:
		_stride -= STRIDE_M
		var speed := minf(distance / (delta * WALK_MPS), 1.0)
		var params := {"surface": surface, "speed": speed, "weight": 0.35 + speed * 0.45}
		_engine.play("footstep", "player", params, camera.position, "steps")


func _zones(z: float) -> void:
	var near_gate := z <= _approach_z
	if near_gate != _approaching:
		_approaching = near_gate
		_engine.request_level(1 if near_gate else 0)
	# Keep the previous zone through the arch to avoid chatter on the boundary.
	if (not inside and z <= _inside_z) or (inside and z >= TideGateWorld.ENTRANCE_Z):
		inside = not inside
		_engine.stop("coast" if inside else "inside", "zone")
		_engine.play("inside" if inside else "coast", "zone", {}, Vector3.ZERO, "ambience")
		_engine.request_section("beyond" if inside else "shore")
		_engine.request_level(2 if inside else 1)


func _interact_gate(hold: bool, delta: float) -> void:
	var pressed := hold and not _held
	_held = hold
	if pressed and (unlocked or not in_reach()):
		_engine.play("ui_denied", "menu")
		return
	if unlocked:
		return
	if not hold or not in_reach():
		if progress > 0.0:
			_engine.stop("gate_motion", "gate")
			_engine.play("ui_denied", "menu")
			progress = 0.0
			_door.open(progress)
		return
	if progress == 0.0:
		_engine.begin_sequence()
		_engine.play("gate_motion", "gate", {"speed": 0.0}, _door.global_position, "gate")
	progress = minf(1.0, progress + delta / HOLD_SECONDS)
	_engine.update("gate_motion", "gate", {"speed": progress})
	_door.open(progress * progress)
	if progress >= 1.0:
		_engine.stop("gate_motion", "gate")
		_unlock()


func skip() -> void:
	if progress > 0.0 and not unlocked:
		_engine.skip_sequence()
		_unlock()


func _unlock() -> void:
	unlocked = true
	progress = 1.0
	_door.open(progress)
	_engine.play("gate_unlock", "gate", {}, _door.global_position, "gate")
