class_name TideClock
extends Node
## Samples transport time from a looping silent WAV and the current mixer phase.

const RATE := 48000
const LOOP_FRAMES := 60 * RATE

var _player: AudioStreamPlayer
var _last_position := 0.0
var _loops := 0
var _offset := 0
var _frame := 0
var _paused := false


func start() -> void:
	if _player == null:
		_player = AudioStreamPlayer.new()
		add_child(_player)
		var wav := AudioStreamWAV.new()
		wav.format = AudioStreamWAV.FORMAT_16_BITS
		wav.mix_rate = RATE
		wav.loop_mode = AudioStreamWAV.LOOP_FORWARD
		wav.loop_end = LOOP_FRAMES
		var silence := PackedByteArray()
		silence.resize(wav.loop_end * 2)
		wav.data = silence
		_player.stream = wav
	_player.stop()
	_player.stream_paused = false
	_paused = false
	_frame = 0
	_loops = 0
	_last_position = 0.0
	_offset = 0
	_player.play()


func _process(_delta: float) -> void:
	# WAV playback reports zero loop count even after wrapping. Sample every tick.
	frame()


func _sample() -> int:
	var position := _player.get_playback_position()
	if position < _last_position:
		_loops += 1
	_last_position = position
	return _loops * LOOP_FRAMES + int((position + AudioServer.get_time_since_last_mix()) * RATE)


func frame() -> int:
	if _player != null and not _paused and _player.playing:
		_frame = maxi(_frame, _sample() + _offset)
	return _frame


func seek(target: int) -> void:
	_frame = maxi(0, target)
	if _player != null:
		_offset = _frame - _sample()


func set_paused(paused: bool) -> void:
	if _player == null or paused == _paused:
		return
	if paused:
		frame()
	else:
		# Discard both the mixer's pause fade and the change in fractional mix phase.
		_offset = _frame - _sample()
	_player.stream_paused = paused
	_paused = paused


func audio_buffer_frames() -> int:
	var interval := AudioServer.get_time_since_last_mix() + AudioServer.get_time_to_next_mix()
	return roundi(interval * RATE)


func driver_name() -> String:
	return AudioServer.get_driver_name()
