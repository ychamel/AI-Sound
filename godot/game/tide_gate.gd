## Scene lifecycle and input bindings for The Tide Gate.
extends Node
class_name TideGate

@onready var _world: TideGateWorld = $World
@onready var _hud: TideHud = $Hud

var _engine := TideEngine.new()
var _walk: TideWalk
var _gulls: TideGulls
var _auto: TideAutowalk
var _observer: TideObserver
var _log_path := ""
var _level := 0
var _paused := false
var _call_gull := false
var _failed := false
var _running := false


func _ready() -> void:
	var args := OS.get_cmdline_user_args()
	if args.has("--autowalk"):
		_auto = TideAutowalk.new()
	var bank := TideEngine.bank_path_from_args(args)
	var profile := _option(args, "--profile", "B")
	_log_path = _option(args, "--engine-log", "build/godot/engine.json" if _auto else "")
	if not _log_path.is_empty():
		if _log_path.is_relative_path():
			_log_path = ProjectSettings.globalize_path("res://").get_base_dir().path_join("../" + _log_path).simplify_path()
		_observer = _make_observer(bank)
	add_child(_engine)
	if _engine.open(bank, profile, _observer) != OK:
		_fail("Cannot load %s (profile %s)\n%s\nUse --bank with a complete game export." % [
			bank, profile, _engine.last_error
		])
		return
	_engine.level_applied.connect(_on_level)
	_engine.start()
	_running = true
	_walk = TideWalk.new(_world, _engine)
	_gulls = TideGulls.new(_world, _engine)
	if not _auto:
		Input.mouse_mode = Input.MOUSE_MODE_CAPTURED


func _option(args: PackedStringArray, key: String, fallback: String) -> String:
	var index := args.find(key)
	return args[index + 1] if index >= 0 and index + 1 < args.size() else fallback


func _make_observer(bank: String) -> TideObserver:
	var driver := AudioServer.get_driver_name()
	var interval := AudioServer.get_time_since_last_mix() + AudioServer.get_time_to_next_mix()
	return TideObserver.new({
		"engine": "Godot " + Engine.get_version_info().string,
		"driver": driver,
		"bank_sha256": FileAccess.get_sha256(bank) if FileAccess.file_exists(bank) else "",
		"clock": {
			"source": "AudioStreamPlayer playback position + time since last mix",
			"label": driver + " audio transport",
			"audio_buffer_frames": roundi(interval * 48000),
			"process_interval_frames": roundi(48000.0 / Engine.physics_ticks_per_second)
		}
	})


func _on_level(level: int, _frame: int) -> void:
	_level = level


func _unhandled_input(event: InputEvent) -> void:
	if event is InputEventMouseMotion and _running and not _paused and not _auto:
		_walk.look(event.screen_relative)
	if not event is InputEventKey or not event.pressed or event.echo:
		return
	if _failed and event.keycode == KEY_ESCAPE:
		get_tree().quit(1)
	if not _running:
		return
	if event.keycode == KEY_ESCAPE:
		_paused = not _paused
		_engine.set_paused(_paused)
		_engine.play("ui_accept", "menu")
		_hud.pause_menu(_paused)
		Input.mouse_mode = Input.MOUSE_MODE_VISIBLE if _paused else Input.MOUSE_MODE_CAPTURED
	elif _paused:
		if event.keycode == KEY_Q:
			_engine.play("ui_accept", "menu")
			_finish()
	else:
		match event.keycode:
			KEY_1, KEY_2, KEY_3:
				_engine.request_level(event.keycode - KEY_1)
			KEY_G:
				_call_gull = true
			KEY_SPACE:
				_walk.skip()


func _down(key: Key, arrow: Key) -> int:
	return int(Input.is_physical_key_pressed(key) or Input.is_key_pressed(arrow))


func _physics_process(delta: float) -> void:
	if not _running or _paused:
		return
	var direction := Vector2(
		_down(KEY_D, KEY_RIGHT) - _down(KEY_A, KEY_LEFT),
		_down(KEY_S, KEY_DOWN) - _down(KEY_W, KEY_UP)
	)
	var hold := Input.is_physical_key_pressed(KEY_F)
	if _auto:
		_auto.tick(_walk, delta)
		direction = _auto.direction
		hold = _auto.hold
	_walk.advance(direction, hold, delta)
	_gulls.tick(_walk.camera.position, delta, _call_gull)
	_call_gull = false
	_hud.refresh(_walk, _level, _engine.stats(), _engine.frame())
	if _auto and _auto.finished:
		_finish()


func _fail(reason: String) -> void:
	_failed = true
	printerr(reason)
	_hud.failure(reason)
	if _auto or DisplayServer.get_name() == "headless":
		get_tree().quit(1)


func _finish() -> void:
	_running = false
	if _observer:
		_observer.record("walk", "finish", _engine.frame(), _engine.stats())
	_engine.close()
	if _observer:
		var error := DirAccess.make_dir_recursive_absolute(_log_path.get_base_dir())
		if error == OK:
			error = _observer.write(_log_path)
		if error != OK:
			_fail("Cannot write %s (%s). Choose a writable --engine-log path." % [
				_log_path, error_string(error)
			])
			return
	get_tree().quit()


func _exit_tree() -> void:
	if _running:
		_engine.close()
	Input.mouse_mode = Input.MOUSE_MODE_VISIBLE
