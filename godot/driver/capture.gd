## Saves the live game viewport, including its HUD, once per walk milestone.
extends Node
class_name TideCapture

var _directory: String
var _headless := false
var _seen: Dictionary[String, bool] = {}


func _init(directory: String) -> void:
	_directory = directory
	if directory.is_relative_path():
		_directory = ProjectSettings.globalize_path("res://../" + directory).simplify_path()


func _ready() -> void:
	_headless = DisplayServer.get_name() == "headless"
	if _headless:
		print("Headless display: skipping PNG saves, tracking capture milestones only.")
		return
	var error := DirAccess.make_dir_recursive_absolute(_directory)
	if error != OK:
		_fail(_directory, error)


func sample(walk: TideWalk, stats: Dictionary) -> void:
	if not _seen.has("shore"):
		_capture("shore")
	elif not _seen.has("approach") and _level_requested(stats):
		_capture("approach")
	elif walk.unlocked and not _seen.has("unlock"):
		_capture("unlock")
	elif walk.inside and stats.get("section") == "beyond" and not _seen.has("inside"):
		_capture("inside")


func _level_requested(stats: Dictionary) -> bool:
	# The first approach can end before the next quantization boundary.
	if stats.get("level") == 1:
		return true
	for decision: Dictionary in stats.get("pending", []):
		if decision.kind == "level" and decision.value == 1:
			return true
	return false


func _capture(moment: String) -> void:
	# Several physics ticks can precede a single rendered frame.
	_seen[moment] = true
	if _headless:
		print("Capture milestone: ", moment)
		return
	await RenderingServer.frame_post_draw
	var path := _directory.path_join(moment + ".png")
	var image := get_viewport().get_texture().get_image()
	if image == null or image.is_empty():
		_fail(path, ERR_CANT_ACQUIRE_RESOURCE)
		return
	var error := image.save_png(path)
	if error != OK:
		_fail(path, error)


func _fail(path: String, error: Error) -> void:
	push_error("Cannot capture %s (%s). Check the display and output permissions." % [
		path, error_string(error)
	])
	get_tree().quit(1)
