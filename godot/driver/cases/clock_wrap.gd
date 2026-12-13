class_name TideStressWrap
extends TideClock
## Keep an independent real transport running alongside the other scenes.

var samples := 0
var regressions := 0
var before := 0
var after := 0
var previous := 0
var position := 0.0


func _process(delta: float) -> void:
	super(delta)
	var player := get_child(0) as AudioStreamPlayer
	var cursor := player.get_playback_position()
	var current := frame()
	if current < previous:
		regressions += 1
	if cursor < position:
		before = previous
		after = current
	position = cursor
	previous = current
	samples += 1


func finish() -> Dictionary:
	var deadline := Time.get_ticks_msec() + 75000
	while (before == 0 or previous <= LOOP_FRAMES + audio_buffer_frames()) and Time.get_ticks_msec() < deadline:
		await get_tree().process_frame
	return {"ok": regressions == 0 and before > 0 and before <= after
			and previous > LOOP_FRAMES and previous > after,
			"frame": previous, "samples": samples, "regressions": regressions,
			"before_wrap": before, "after_wrap": after, "loop_frames": LOOP_FRAMES}
