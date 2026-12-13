## Captures the three authored Tide Gate viewpoints into a requested output directory.
extends SceneTree
class_name TideWorldShoot


func _initialize() -> void:
	call_deferred("_capture_views")


func _capture_views() -> void:
	var window := get_root() as Window
	window.size = Vector2i(1280, 720)
	var scene := load("res://game/tide_gate_world.tscn") as PackedScene
	if scene == null:
		push_error("Could not load res://game/tide_gate_world.tscn")
		quit(1)
		return
	var world := scene.instantiate() as TideGateWorld
	window.add_child(world)
	await process_frame
	await process_frame
	var camera := world.get_node("CaptureCamera") as Camera3D
	var output_directory := _output_directory(OS.get_cmdline_user_args())
	if output_directory.is_empty():
		push_error("Usage: shoot.gd -- --out <dir>")
		quit(2)
		return
	var directory_error := DirAccess.make_dir_recursive_absolute(output_directory)
	if directory_error != OK:
		push_error("Could not create capture directory: %s" % output_directory)
		quit(1)
		return

	var views: Array[Dictionary] = [
		{
			"name": "spawn",
			"position": Vector3(0.0, 2.85, 4.2),
			"target": Vector3(0.0, 0.15, -28.0),
			"fov": 59.0
		},
		{
			"name": "boundary",
			"position": Vector3(0.0, 1.5, -15.0),
			"target": Vector3(0.0, 0.0, -24.0),
			"fov": 54.0
		},
		{
			"name": "gate",
			"position": Vector3(6.8, 4.25, -24.8),
			"target": Vector3(0.0, 2.75, -32.2),
			"fov": 53.0
		},
		{
			"name": "inside",
			"position": Vector3(0.0, 2.15, -35.4),
			"target": Vector3(0.0, 3.15, -55.8),
			"fov": 68.0
		}
	]
	for view: Dictionary in views:
		camera.position = view["position"]
		camera.look_at(view["target"], Vector3.UP)
		camera.fov = view["fov"]
		await process_frame
		await process_frame
		await process_frame
		var image := window.get_texture().get_image()
		var output_path: String = output_directory.path_join("%s.png" % view["name"])
		var save_error := image.save_png(output_path)
		if save_error != OK:
			push_error("Could not save render: %s" % output_path)
			quit(1)
			return
		print("Captured %s" % output_path)
	quit(0)


func _output_directory(arguments: PackedStringArray) -> String:
	for index: int in range(arguments.size()):
		if arguments[index] != "--out":
			continue
		if index + 1 >= arguments.size() or arguments[index + 1].is_empty():
			return ""
		var directory: String = arguments[index + 1]
		if not directory.is_absolute_path():
			var worktree_root := ProjectSettings.globalize_path("res://..")
			directory = worktree_root.path_join(directory)
		return directory.simplify_path()
	return ""
