class_name TideEngine
extends Node
## Live bank playback facade. Events, duck envelopes and synchronized decks share one clock.

signal level_applied(level: int, frame: int)
signal section_applied(section: String, frame: int)
signal voice_event(info: Dictionary)

var last_error := ""
var case_name := "engine":
	set(value):
		case_name = value
		if _music != null:
			_music.case_name = value

var _bank: TideBank
var _clock: TideClock
var _events: TideEventPlayer
var _music: TideMusicPlayer
var _mix: TideMix
var _observer: TideObserver
var _saved: Dictionary = {}
var _started := false
var _last_tick := 0
var _interval := 0


static func bank_path_from_args(args: PackedStringArray) -> String:
	var index := args.find("--bank")
	if index >= 0 and index + 1 < args.size():
		var path := args[index + 1]
		if path.is_absolute_path():
			return path
		var local := ProjectSettings.globalize_path("res://" + path).simplify_path()
		if FileAccess.file_exists(local):
			return local
		return ProjectSettings.globalize_path("res://../" + path).simplify_path()
	var packaged := OS.get_executable_path().get_base_dir().path_join("bank/bank.json")
	if FileAccess.file_exists(packaged):
		return packaged
	return ProjectSettings.globalize_path("res://../build/exports/game/bank.json").simplify_path()


func open(bank_path: String, profile := "B", observer: TideObserver = null) -> Error:
	_release()
	last_error = ""
	var bank := TideBank.open(bank_path)
	if not bank.ok:
		last_error = "\n".join(bank.errors)
		return ERR_FILE_CORRUPT
	var mix := bank.mix()
	if not mix.has_all(["buses", "profiles", "max_voices"]) or not mix.profiles.has(profile):
		last_error = "%s: export a complete mix with profile %s" % [bank_path, profile]
		return ERR_INVALID_DATA
	var initial := bank.default_music()
	if not initial.is_empty() and bank.score(initial.score_id).is_empty():
		last_error = "%s: export the referenced score %s" % [bank_path, initial.score_id]
		return ERR_INVALID_DATA

	_bank = bank
	_observer = observer
	_mix = TideMix.new()
	_mix.build(mix)
	_mix.apply_profile(profile)
	_clock = TideClock.new()
	add_child(_clock)
	_events = TideEventPlayer.new(bank, _mix, _clock, int(bank.default_scene().get("seed", 0)))
	add_child(_events)
	_events.voice_finished.connect(_voice_finished)
	if not initial.is_empty():
		_music = TideMusicPlayer.new()
		add_child(_music)
		_music.case_name = case_name
		_music.follow_transport = true
		_music.setup(bank, _clock, observer, _stinger)
		_music.level_applied.connect(level_applied.emit)
		_music.section_applied.connect(section_applied.emit)
	_interval = 0
	_configure_observer()
	return OK


func _configure_observer() -> void:
	if _observer == null:
		return
	_observer.configure({
		"engine": "Godot " + Engine.get_version_info().string,
		"driver": _clock.driver_name(),
		"bank_sha256": _bank.sha256,
		"clock": {
			"source": "looping WAV position + AudioServer.get_time_since_last_mix()",
			"label": _clock.driver_name(),
			"audio_buffer_frames": _clock.audio_buffer_frames(),
			"process_interval_frames": _interval,
		}
	})


func start() -> void:
	if _clock == null or _started:
		return
	_clock.start()
	if _music != null:
		var initial := _bank.default_music()
		_music.start(initial.score_id, initial.section, int(initial.level))
	_started = true
	_last_tick = Time.get_ticks_usec()


func _process(_delta: float) -> void:
	if not _started:
		return
	_mix.tick(frame())
	if _observer != null:
		var now := Time.get_ticks_usec()
		var interval := ceili((now - _last_tick) * TideClock.RATE / 1e6)
		_last_tick = now
		if interval > _interval:
			_interval = interval
			_configure_observer()


func frame() -> int:
	return _clock.frame() if _clock != null else 0


func play(event_id: String, emitter: String, params: Dictionary = {},
		position := Vector3.ZERO, layer := "") -> Dictionary:
	var row := _events.play(event_id, emitter, params, position, layer)
	row.erase("stolen_voice_ids")
	if _observer != null:
		var counts := _events.stats()
		var extra := row.merged({"voices": counts.active, "cap": counts.cap, "take_id": ""})
		_observer.record(case_name, "play", row.frame, extra)
	voice_event.emit(row)
	return row


func _voice_finished(event_id: String, emitter: String, status: String) -> void:
	voice_event.emit({"event_id": event_id, "emitter": emitter, "status": status, "frame": frame()})


func _stinger(event_id: String) -> void:
	play(event_id, "music")


func update(event_id: String, emitter: String, params: Dictionary) -> void:
	_events.update(event_id, emitter, params)


func stop(event_id: String, emitter: String) -> void:
	_events.stop(event_id, emitter)


func move_emitter(emitter: String, position: Vector3) -> void:
	_events.move_emitter(emitter, position)


func set_listener(position: Vector3, yaw: float) -> void:
	_events.set_listener(position, yaw)


func request_level(level: int) -> Dictionary:
	return _decision(_music.request_level(level)) if _started and _music != null else {}


func request_section(section: String) -> Dictionary:
	return _decision(_music.request_section(section)) if _started and _music != null else {}


func _decision(row: Dictionary) -> Dictionary:
	if _observer != null and not row.is_empty():
		_observer.record(case_name, "request_" + row.kind, row.request_frame, row)
	return row


func set_paused(p: bool) -> void:
	_clock.set_paused(p)
	_events.set_paused(p)
	if _music != null:
		_music.set_paused(p)


func stats() -> Dictionary:
	if _music == null or not _started:
		return _events.stats().merged({"stems": 0, "decks": 0})
	# Advancing the schedule can start a stinger, so sample voice counts afterwards.
	var state := _music.state()
	return _events.stats().merged(_music.stats()).merged(state)


func seek(target: int) -> void:
	target = maxi(0, target)
	_clock.seek(target)
	if _music != null:
		_music.seek(target)
	_mix.tick(target)


func begin_sequence() -> void:
	_saved = {"beds": _events.begin_sequence(), "ducks": _mix.snapshot(frame())}
	if _music != null:
		_saved.music = _music.snapshot()


func skip_sequence() -> void:
	if _saved.is_empty():
		return
	_events.cancel_sequence(_saved.beds)
	if _music != null:
		_music.restore(_saved.music)
	_mix.restore(_saved.ducks, frame())
	_saved.clear()


## Releases nodes, buses and bank references synchronously. Before quitting,
## await close() so AudioServer can consume stops and retire playback references
## on process frames for up to two mixer intervals.
func close() -> void:
	var pending: Array[WeakRef] = []
	for owner_node: Node in [_clock, _music, _events]:
		if owner_node == null:
			continue
		for player: AudioStreamPlayer in owner_node.get_children():
			if player.has_stream_playback():
				pending.append(weakref(player.get_stream_playback()))
	var buffer_frames := _clock.audio_buffer_frames() if _clock != null else 0
	_release()
	var deadline := Time.get_ticks_usec() + ceili(2.0 * buffer_frames * 1e6 / TideClock.RATE)
	while is_inside_tree() and Time.get_ticks_usec() < deadline:
		if not pending.any(func(ref: WeakRef) -> bool: return ref.get_ref() != null):
			break
		await get_tree().process_frame


func _release() -> void:
	_started = false
	_saved.clear()
	if _music != null:
		_music.free()
	if _events != null:
		_events.free()
	if _clock != null:
		_clock.free()
	if _mix != null:
		_mix.teardown()
		_mix = null
	_bank = null
	_observer = null


func _exit_tree() -> void:
	if _mix != null:
		_mix.teardown()
