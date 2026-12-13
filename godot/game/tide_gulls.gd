## Each gull calls and flies a short arc from its perch as the listener passes.
extends RefCounted
class_name TideGulls

const FLIGHT_SECONDS := 4.0

var _engine: TideEngine
var _birds: Array[Node3D] = []
var _origins: Array[Vector3] = []
var _elapsed: Array[float] = []
var _near: Array[bool] = []


func _init(world: TideGateWorld, engine: TideEngine) -> void:
	_engine = engine
	for bird: Node in world.find_children("GullPerch*", "Marker3D", false, false):
		_birds.append(bird)
		_origins.append(bird.position)
		_elapsed.append(FLIGHT_SECONDS)
		_near.append(false)


func tick(listener: Vector3, delta: float, call_nearest: bool) -> void:
	var nearest := 0
	for i in _birds.size():
		if listener.distance_to(_birds[i].position) < listener.distance_to(_birds[nearest].position):
			nearest = i
	for i in _birds.size():
		var bird := _birds[i]
		var origin := _origins[i]
		var nearby := listener.distance_to(origin) < 5.0
		if (nearby and not _near[i]) or (call_nearest and i == nearest):
			_engine.play("gull", bird.name, {}, bird.position)
			if _elapsed[i] >= FLIGHT_SECONDS:
				_elapsed[i] = 0.0
		_near[i] = nearby
		_elapsed[i] = minf(_elapsed[i] + delta, FLIGHT_SECONDS)
		var phase := TAU * _elapsed[i] / FLIGHT_SECONDS
		var lift := 1.0 - cos(phase)
		bird.position = origin + Vector3(-origin.x * lift, 1.8 * lift, -3.0 * sin(phase))
		bird.rotation.y = -signf(origin.x) * phase
		_engine.move_emitter(bird.name, bird.position)
