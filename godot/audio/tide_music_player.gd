class_name TideMusicPlayer
extends Node
## Binds a score schedule to synchronized WAV decks on the shared transport.

signal level_applied(level: int, frame: int)
signal section_applied(section: String, frame: int)

const RATE := TideClock.RATE
const MAX_DECKS := 3

## A synchronized stream has one output bus. Group stems by their authored route.
class Deck:
	var section: String
	var players: Dictionary[String, AudioStreamPlayer] = {}


var case_name := "music"
## The facade moves the shared clock itself. Standalone decks can seek independently.
var follow_transport := false
var _bank: TideBank
var _clock: TideClock
var _observer: TideObserver
var _stinger: Callable
var _score: Dictionary
var _parts: Dictionary = {}
var _routes: Dictionary = {}
var _schedule: TideMusicSchedule
var _gains: TideStemGains
var _history: Array[Dictionary] = []
var _decks: Array[Deck] = []
var _offset := 0
var _paused := false
var _next_sample := 0


func setup(bank: TideBank, clock: TideClock, observer: TideObserver = null,
		stinger: Callable = Callable()) -> void:
	_bank = bank
	_clock = clock
	_observer = observer
	_stinger = stinger


func start(score_id: String, section: String, level: int) -> void:
	_score = _bank.score(score_id)
	_parts.clear()
	for part: Dictionary in _score.sections:
		_parts[part.id] = part
	_routes.clear()
	for id: String in _score.stems:
		var bus: String = _score.stems[id].bus
		if not _routes.has(bus):
			_routes[bus] = []
		_routes[bus].append(id)
	_schedule = TideMusicSchedule.new(_score, section, level)
	_gains = TideStemGains.new(_score, {"section": section, "level": level}, _schedule.decisions)
	_history.clear()
	seek(0)


func _frame() -> int:
	return _clock.frame() + _offset


func _process(delta: float) -> void:
	if _schedule == null or _paused:
		return
	var frame := _frame()
	_advance(frame, roundi(delta * RATE))
	if frame >= _next_sample:
		_measure(frame)
		_next_sample += RATE


func request_level(level: int) -> Dictionary:
	return _request("level", level)


func request_section(section: String) -> Dictionary:
	return _request("section", section)


func _request(kind: String, value: Variant) -> Dictionary:
	var frame := _frame()
	_advance(frame)
	# Preserve even no-op requests: retreat to the current value cancels pending work.
	while not _history.is_empty() and _history.back().frame > frame:
		_history.pop_back()
	_history.append({"frame": frame, "op": kind, "value": value})
	var row: Dictionary
	if kind == "level":
		row = _schedule.request_level(value, frame)
	else:
		row = _schedule.request_section(value, frame)
	if row.get("status") == "applied":
		_apply([row], frame, 0)
	return row


func state() -> Dictionary:
	var frame := _frame()
	_advance(frame)
	return _schedule.state(frame)


func stats() -> Dictionary:
	return {"decks": _decks.size(), "stems": _decks.size() * _score.get("stems", {}).size()}


func set_paused(paused: bool) -> void:
	_paused = paused
	for deck in _decks:
		for player: AudioStreamPlayer in deck.players.values():
			player.stream_paused = paused


func seek(frame: int) -> void:
	_offset = 0 if follow_transport else frame - _clock.frame()
	_next_sample = frame + RATE
	_schedule.seek(frame, _history)
	while not _decks.is_empty():
		_drop(0)
	_render(frame, 0)


func snapshot() -> Dictionary:
	var current := state()
	var history: Array[Dictionary] = []
	for action in _history:
		if action.frame <= current.frame:
			history.append(action)
	for pending: Dictionary in current.pending:
		history.append({"op": "cancel", "frame": current.frame, "target": pending.kind})
	return {"frame": current.frame, "history": history}


func restore(saved: Dictionary) -> void:
	var now := _frame()
	for row in _schedule.decisions:
		if row.status == "pending":
			row.status = "cancelled"
			row.resolved_frame = now
	_history = saved.history.duplicate(true)
	seek(now if follow_transport else saved.frame)


func _advance(frame: int, ahead: int = 0) -> void:
	var rows := _schedule.advance(frame)
	if not rows.is_empty() or ahead > 0:
		_apply(rows, frame, ahead)


func _apply(rows: Array[Dictionary], frame: int, ahead: int) -> void:
	for row in rows:
		if row.kind == "section":
			# Keep a distinct voice even on a rapid return to an outgoing section.
			var deck := Deck.new()
			deck.section = row.value
			_decks.append(deck)
	_render(frame, ahead)
	for row in rows:
		var observed := _frame()
		if _observer != null:
			var extra := row.duplicate()
			extra.merge({"measured": true, "observed_frame": observed})
			_observer.record(case_name, row.kind + "_applied", observed, extra)
		if row.kind == "level":
			level_applied.emit(row.value, observed)
		else:
			if _stinger.is_valid() and row.get("stinger_event_id", "") != "":
				_stinger.call(row.stinger_event_id)
			section_applied.emit(row.value, observed)


func _render(frame: int, ahead: int) -> void:
	var voices := _gains.voice_gains(frame)
	# Normally two decks, with room for a third if a transition interrupts a fade.
	if voices.size() > MAX_DECKS:
		voices = voices.slice(-MAX_DECKS)
	var gates := {}
	for id: String in _score.stems:
		gates[id] = _gains.gate_gain(id, frame + ahead)
	# Match newest first so expired voices, including non-looping ones, fall away.
	var index := _decks.size() - 1
	for i in range(voices.size() - 1, -1, -1):
		var voice := voices[i]
		while index >= 0 and _decks[index].section != voice.section:
			_drop(index)
			index -= 1
		if index < 0:
			var deck := Deck.new()
			deck.section = voice.section
			_decks.push_front(deck)
			index = 0
		_update_deck(_decks[index], voice, gates)
		index -= 1
	while index >= 0:
		_drop(index)
		index -= 1


func _update_deck(deck: Deck, voice: Dictionary, gates: Dictionary) -> void:
	var starting := deck.players.is_empty()
	for bus: String in _routes:
		if starting:
			deck.players[bus] = _player(bus, _parts[deck.section])
		var player := deck.players[bus]
		var sync := player.stream as AudioStreamSynchronized
		var stems: Array = _routes[bus]
		for i in stems.size():
			var id: String = stems[i]
			var gain := float(gates[id]) * float(voice.gain)
			sync.set_sync_stream_volume(i, linear_to_db(gain) + float(_score.stems[id].gain_db))
		if starting:
			player.play(float(voice.score_frame) / RATE)
			player.stream_paused = _paused


func _player(bus: String, part: Dictionary) -> AudioStreamPlayer:
	var sync := AudioStreamSynchronized.new()
	var stems: Array = _routes[bus]
	sync.stream_count = stems.size()
	for i in stems.size():
		# Share immutable full-length WAVs. Copy only when changing playback bounds.
		var wav := _bank.stem_stream(_score.id, stems[i])
		if part.loop:
			wav = wav.duplicate() as AudioStreamWAV
			wav.loop_begin = int(part.start_frame)
			wav.loop_end = int(part.end_frame)
			wav.loop_mode = AudioStreamWAV.LOOP_FORWARD
		elif int(part.end_frame) < int(_score.frames):
			# A non-looping WAV ignores loop_end. Never read into the next section.
			wav = wav.duplicate() as AudioStreamWAV
			wav.data = wav.data.slice(0, int(part.end_frame) * 4)
		sync.set_sync_stream(i, wav)
	var player := AudioStreamPlayer.new()
	add_child(player)
	player.bus = bus
	player.stream = sync
	return player


func _drop(index: int) -> void:
	for player: AudioStreamPlayer in _decks[index].players.values():
		player.stop()
		remove_child(player)
		player.queue_free()
	_decks.remove_at(index)


func _measure(frame: int) -> void:
	if _observer == null or _decks.is_empty():
		return
	var deck := _decks.back() as Deck
	var part: Dictionary = _parts[deck.section]
	var player: AudioStreamPlayer = deck.players.values().front()
	var seconds := player.get_playback_position() + AudioServer.get_time_since_last_mix()
	var observed := roundi(seconds * RATE)
	var predicted := int(_gains.voice_gains(frame).back().score_frame)
	var drift := observed - predicted
	if part.loop:
		# Compare offsets across the seam using the shortest signed distance.
		var length := int(part.end_frame) - int(part.start_frame)
		drift -= roundi(float(drift) / length) * length
	_observer.record(case_name, "drift", frame, {
		"section": deck.section, "observed_score_frame": observed,
		"score_frame": predicted, "drift_frames": drift
	})
