class_name TideSpatial
extends RefCounted
## Distance attenuation and listener-relative panning helpers.

## Listener and emitter positions, reference_m, and max_m are in metres.
static func gain_db(listener: Vector3, emitter: Vector3, reference_m: float, max_m: float) -> float:
	if reference_m <= 0.0 or max_m <= 0.0:
		return 0.0
	var distance_m := listener.distance_to(emitter)
	if distance_m <= reference_m:
		return 0.0
	var clamped_distance_m := minf(distance_m, max_m)
	return 20.0 * log(reference_m / clamped_distance_m) / log(10.0)

## Listener and emitter positions are in metres; yaw is in radians.
static func pan(listener: Vector3, yaw: float, emitter: Vector3) -> float:
	var displacement := emitter - listener
	var distance_m := displacement.length()
	if distance_m == 0.0:
		return 0.0
	var listener_space := displacement.rotated(Vector3.UP, -yaw)
	return clampf(listener_space.x / distance_m, -1.0, 1.0)

## pan is a unitless left-to-right value in the range [-1, 1].
static func pan_gains(pan: float) -> Vector2:
	var angle := (clampf(pan, -1.0, 1.0) + 1.0) * PI / 4.0
	return Vector2(cos(angle), sin(angle))
