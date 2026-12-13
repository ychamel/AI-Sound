class_name TideBank
extends RefCounted
## Loads and validates a portable bank (bank.v1) and decodes its WAV assets into engine streams.

const REQUIRED_TOP_LEVEL_KEYS: Array[String] = [
	"version", "project_id", "target", "use", "sample_rate", "channels", "codec",
	"assets", "sources", "cues", "events", "scores", "mix", "scenes",
]
const EXPECTED_SAMPLE_RATE := 48000
const EXPECTED_CHANNELS := 2
const PCM16_STEREO_FRAME_BYTES := 4

var ok: bool = false
var errors: Array[String] = []
var base_dir: String = ""
var sha256: String = ""

var _data: Dictionary = {}
var _asset_streams: Dictionary = {}
var _cue_streams: Dictionary = {}
var _scene_traces: Dictionary = {}
var _used_asset_ids: Dictionary = {}

static func open(path: String) -> TideBank:
	var bank := TideBank.new()
	bank._load_bank(path)
	return bank

func event(id: String) -> Dictionary:
	return _lookup(_data.get("events", {}), id)

func cue(id: String) -> Dictionary:
	return _lookup(_data.get("cues", {}), id)

func cue_stream(cue_id: String) -> AudioStreamWAV:
	if _cue_streams.has(cue_id):
		return _cue_streams[cue_id] as AudioStreamWAV
	var cue_data := cue(cue_id)
	if cue_data.is_empty():
		return null
	var source := _asset_stream_for(cue_data.get("asset_id", ""))
	if source == null:
		return null
	var stream := source.duplicate() as AudioStreamWAV
	if stream == null:
		return null
	if cue_data.has("loop"):
		var loop: Array = cue_data["loop"]
		if loop.size() != 2:
			return null
		stream.loop_mode = AudioStreamWAV.LOOP_FORWARD
		stream.loop_begin = int(loop[0])
		stream.loop_end = int(loop[1])
	else:
		stream.loop_mode = AudioStreamWAV.LOOP_DISABLED
	_cue_streams[cue_id] = stream
	return stream

func cue_frames(cue_id: String) -> int:
	var cue_data := cue(cue_id)
	if cue_data.is_empty():
		return -1
	var asset_id: Variant = cue_data.get("asset_id", "")
	var asset: Dictionary = _lookup(_data.get("assets", {}), str(asset_id))
	if not _is_number(asset.get("frames")):
		return -1
	return int(asset["frames"])

func score(id: String) -> Dictionary:
	return _lookup(_data.get("scores", {}), id)

func mix() -> Dictionary:
	var value: Variant = _data.get("mix", {})
	return value if value is Dictionary else {}

## Use the targeted scene when available, otherwise the first exported scene.
func default_scene() -> Dictionary:
	var scenes: Dictionary = _data.scenes
	var target := str(_data.target).trim_prefix("scene:")
	if scenes.has(target):
		return scene(target)
	return {} if scenes.is_empty() else scene(scenes.keys().front())

func default_music() -> Dictionary:
	var initial := default_scene()
	if initial.has("music"):
		return initial.music
	var scores: Dictionary = _data.scores
	if scores.is_empty():
		return {}
	var first := score(scores.keys().front())
	if first.get("sections", []).is_empty():
		return {}
	return {"score_id": first.id, "section": first.sections[0].id, "level": 0}

func scene(id: String) -> Dictionary:
	return _lookup(_data.get("scenes", {}), id)

func scene_trace(id: String) -> Dictionary:
	var value: Variant = _scene_traces.get(id, {})
	return value if value is Dictionary else {}

func stem_stream(score_id: String, stem_id: String) -> AudioStreamWAV:
	var score_data := score(score_id)
	var stems_value: Variant = score_data.get("stems", {})
	if not stems_value is Dictionary:
		return null
	var stem: Variant = stems_value.get(stem_id, {})
	if not stem is Dictionary:
		return null
	return _asset_stream_for(stem.get("asset_id", ""))

func _load_bank(path: String) -> void:
	var absolute_path := _absolute_path(path)
	base_dir = absolute_path.get_base_dir()
	if not FileAccess.file_exists(absolute_path):
		_add_error("/bank.json", "cannot read %s; provide a complete bank.v1 JSON file" % absolute_path)
		return
	var file := FileAccess.open(absolute_path, FileAccess.READ)
	if file == null:
		_add_error("/bank.json", "cannot open %s; provide a readable bank.v1 JSON file" % absolute_path)
		return
	var bank_bytes := file.get_buffer(file.get_length())
	file.close()
	sha256 = _hash_bytes(bank_bytes)
	var parser := JSON.new()
	var parse_result := parser.parse(bank_bytes.get_string_from_utf8())
	if parse_result != OK:
		_add_error("/bank.json", "invalid JSON at line %d (%s); regenerate valid UTF-8 JSON" % [
			parser.get_error_line(), parser.get_error_message(),
		])
		return
	var parsed: Variant = parser.data
	if not parsed is Dictionary:
		_add_error("/", "root must be an object; write a bank.v1 JSON object")
		return
	_data = parsed
	_validate_bank()
	ok = errors.is_empty()

func _validate_bank() -> void:
	for key: String in REQUIRED_TOP_LEVEL_KEYS:
		if not _data.has(key):
			_add_error("/" + key, "required bank.v1 field is missing; regenerate the complete bank")
	if _data.has("version") and (not _is_number(_data["version"]) or int(_data["version"]) != 1):
		_add_error("/version", "must be 1; export a bank.v1 document")
	_validate_header_value("sample_rate", EXPECTED_SAMPLE_RATE)
	_validate_header_value("channels", EXPECTED_CHANNELS)
	if _data.has("codec") and _data["codec"] != "pcm_s16le":
		_add_error("/codec", "must be pcm_s16le; export stereo 16-bit PCM WAV assets")

	var assets := _table("assets")
	var cues := _table("cues")
	var events := _table("events")
	var scores := _table("scores")
	var scenes := _table("scenes")
	_table("sources")
	_table("mix")
	_validate_cues(cues, assets)
	_validate_events(events, cues)
	_validate_scores(scores, assets)
	_validate_scenes(scenes)
	_validate_assets(assets)

func _validate_header_value(key: String, expected: int) -> void:
	if not _data.has(key):
		return
	var value: Variant = _data[key]
	if not _is_number(value) or int(value) != expected:
		_add_error("/" + key, "must be %d; export a bank with the supported audio format" % expected)

func _validate_cues(cues: Dictionary, assets: Dictionary) -> void:
	for cue_key: Variant in cues:
		var pointer := "/cues/" + _pointer_segment(str(cue_key))
		var cue_value: Variant = cues[cue_key]
		if not cue_value is Dictionary:
			_add_error(pointer, "must be an object; restore the cue record")
			continue
		var cue_data: Dictionary = cue_value
		var asset_id := _reference_id(cue_data, "asset_id", pointer)
		if not asset_id.is_empty():
			_mark_asset_reference(asset_id, pointer + "/asset_id", assets)
		if cue_data.has("loop"):
			var loop: Variant = cue_data["loop"]
			if not loop is Array or loop.size() != 2 or not _is_number(loop[0]) or not _is_number(loop[1]):
				_add_error(
					pointer + "/loop",
					"must be [start_frame, end_frame]; provide a valid half-open loop range",
				)
			elif int(loop[0]) < 0 or int(loop[1]) <= int(loop[0]):
				_add_error(pointer + "/loop", "must be a non-empty half-open frame range; correct the cue loop")
			elif not asset_id.is_empty() and assets.has(asset_id):
				var asset: Variant = assets[asset_id]
				if (
					asset is Dictionary
					and _is_number(asset.get("frames"))
					and int(loop[1]) > int(asset["frames"])
				):
					_add_error(pointer + "/loop", "end_frame exceeds asset.frames; shorten the authored loop")

func _validate_events(events: Dictionary, cues: Dictionary) -> void:
	for event_key: Variant in events:
		var pointer := "/events/" + _pointer_segment(str(event_key))
		var event_value: Variant = events[event_key]
		if not event_value is Dictionary:
			_add_error(pointer, "must be an object; restore the event record")
			continue
		var event_data: Dictionary = event_value
		for field: String in ["start_cue_id", "release_cue_id"]:
			if event_data.has(field):
				_validate_cue_reference(event_data[field], pointer + "/" + field, cues)
		if not event_data.has("takes"):
			_add_error(pointer + "/takes", "required event take list is missing; restore its authored takes")
			continue
		var takes: Variant = event_data["takes"]
		if not takes is Array:
			_add_error(pointer + "/takes", "must be an array; restore the authored take list")
			continue
		for index: int in takes.size():
			var take_pointer := "%s/takes/%d" % [pointer, index]
			var take: Variant = takes[index]
			if not take is Dictionary:
				_add_error(take_pointer, "must be an object; restore the event take")
				continue
			if not take.has("cue_id"):
				_add_error(
					take_pointer + "/cue_id",
					"required cue reference is missing; set an existing cue id",
				)
			else:
				_validate_cue_reference(take["cue_id"], take_pointer + "/cue_id", cues)

func _validate_cue_reference(value: Variant, pointer: String, cues: Dictionary) -> void:
	if not value is String or value.is_empty():
		_add_error(pointer, "must name an existing cue; set a valid cue id")
	elif not cues.has(value):
		_add_error(pointer, "references missing cue %s; restore the cue or correct this id" % value)

func _validate_scores(scores: Dictionary, assets: Dictionary) -> void:
	for score_key: Variant in scores:
		var pointer := "/scores/" + _pointer_segment(str(score_key))
		var score_value: Variant = scores[score_key]
		if not score_value is Dictionary:
			_add_error(pointer, "must be an object; restore the score record")
			continue
		var stems_value: Variant = score_value.get("stems", {})
		if not stems_value is Dictionary:
			_add_error(pointer + "/stems", "must be an object; restore the score stem map")
			continue
		for stem_key: Variant in stems_value:
			var stem_pointer := "%s/stems/%s" % [pointer, _pointer_segment(str(stem_key))]
			var stem: Variant = stems_value[stem_key]
			if not stem is Dictionary:
				_add_error(stem_pointer, "must be an object; restore the score stem record")
				continue
			var asset_id := _reference_id(stem, "asset_id", stem_pointer)
			if not asset_id.is_empty():
				_mark_asset_reference(asset_id, stem_pointer + "/asset_id", assets)

func _validate_scenes(scenes: Dictionary) -> void:
	for scene_key: Variant in scenes:
		var pointer := "/scenes/" + _pointer_segment(str(scene_key))
		var scene_value: Variant = scenes[scene_key]
		if not scene_value is Dictionary:
			_add_error(pointer, "must be an object; restore the scene record")
			continue
		var scene_data: Dictionary = scene_value
		var trace_value: Variant = scene_data.get("trace", "")
		if not trace_value is String or trace_value.is_empty():
			_add_error(pointer + "/trace", "must name a scene trace file; export the trace beside the bank")
			continue
		var trace_path := _relative_path(str(trace_value))
		if not FileAccess.file_exists(trace_path):
			_add_error(
				pointer + "/trace",
				"file %s is missing; restore the exported scene trace" % trace_value,
			)
			continue
		var trace_file := FileAccess.open(trace_path, FileAccess.READ)
		if trace_file == null:
			_add_error(pointer + "/trace", "cannot read %s; provide a readable scene trace" % trace_value)
			continue
		var trace_bytes := trace_file.get_buffer(trace_file.get_length())
		trace_file.close()
		if scene_data.has("trace_sha256"):
			var expected_hash: Variant = scene_data["trace_sha256"]
			if not expected_hash is String or _hash_bytes(trace_bytes) != expected_hash:
				_add_error(pointer + "/trace_sha256", "does not match trace; regenerate the scene trace hash")
		var parser := JSON.new()
		var parse_result := parser.parse(trace_bytes.get_string_from_utf8())
		if parse_result != OK:
			_add_error(
				pointer + "/trace",
				"contains invalid JSON at line %d; regenerate the scene trace" % parser.get_error_line(),
			)
			continue
		if not parser.data is Dictionary:
			_add_error(pointer + "/trace", "must contain a JSON object; regenerate the scene trace")
			continue
		_scene_traces[str(scene_key)] = parser.data

func _validate_assets(assets: Dictionary) -> void:
	for asset_key: Variant in _used_asset_ids:
		var asset_id := str(asset_key)
		if not assets.has(asset_id):
			continue
		var pointer := "/assets/" + _pointer_segment(asset_id)
		var asset_value: Variant = assets[asset_id]
		if not asset_value is Dictionary:
			_add_error(pointer, "must be an object; restore the referenced asset metadata")
			continue
		var asset: Dictionary = asset_value
		var valid := true
		var declared_hash: Variant = asset.get("sha256", "")
		if not declared_hash is String or declared_hash != asset_id:
			_add_error(
				pointer + "/sha256",
				"must match the asset key; export the asset with its content hash",
			)
			valid = false
		var path_value: Variant = asset.get("path", "")
		if not path_value is String or path_value.is_empty():
			_add_error(pointer + "/path", "must name the WAV file; restore the relative audio asset path")
			continue
		var asset_path := _relative_path(str(path_value))
		if not FileAccess.file_exists(asset_path):
			_add_error(pointer + "/path", "file %s is missing; restore the WAV asset" % path_value)
			continue
		var asset_file := FileAccess.open(asset_path, FileAccess.READ)
		if asset_file == null:
			_add_error(pointer + "/path", "cannot read %s; provide a readable WAV asset" % path_value)
			continue
		var wav_bytes := asset_file.get_buffer(asset_file.get_length())
		asset_file.close()
		if _hash_bytes(wav_bytes) != asset_id:
			_add_error(
				pointer + "/path",
				"content hash does not match asset key %s; restore the matching WAV" % asset_id,
			)
			valid = false
		var stream := AudioStreamWAV.load_from_buffer(wav_bytes)
		if stream == null:
			_add_error(pointer + "/path", "WAV cannot be decoded; provide a valid PCM WAV asset")
			continue
		if stream.mix_rate != EXPECTED_SAMPLE_RATE:
			_add_error(
				pointer + "/path",
				"WAV mix rate is %d; convert the asset to 48000 Hz" % stream.mix_rate,
			)
			valid = false
		if not stream.stereo:
			_add_error(pointer + "/path", "WAV is not stereo; convert the asset to stereo")
			valid = false
		if stream.format != AudioStreamWAV.FORMAT_16_BITS:
			_add_error(pointer + "/path", "WAV is not 16-bit PCM; convert the asset to PCM16")
			valid = false
		if asset.has("sample_rate") and (
			not _is_number(asset["sample_rate"]) or int(asset["sample_rate"]) != EXPECTED_SAMPLE_RATE
		):
			_add_error(
				pointer + "/sample_rate",
				"must match the decoded 48000 Hz WAV; correct the asset metadata",
			)
			valid = false
		if asset.has("channels") and (
			not _is_number(asset["channels"]) or int(asset["channels"]) != EXPECTED_CHANNELS
		):
			_add_error(
				pointer + "/channels",
				"must match the decoded stereo WAV; correct the asset metadata",
			)
			valid = false
		if asset.has("codec") and asset["codec"] != "pcm_s16le":
			_add_error(pointer + "/codec", "must be pcm_s16le; correct the asset metadata")
			valid = false
		var frames_value: Variant = asset.get("frames")
		var decoded_frames := int(stream.data.size() / PCM16_STEREO_FRAME_BYTES)
		if not _is_number(frames_value) or int(frames_value) != decoded_frames:
			_add_error(
				pointer + "/frames",
				"must equal the decoded WAV frame count (%d); correct the asset metadata" % decoded_frames,
			)
			valid = false
		if valid:
			_asset_streams[asset_id] = stream

func _mark_asset_reference(asset_id: String, pointer: String, assets: Dictionary) -> void:
	if not assets.has(asset_id):
		_add_error(
			pointer,
			"references missing asset %s; restore the asset or correct this id" % asset_id,
		)
		return
	_used_asset_ids[asset_id] = true

func _reference_id(record: Dictionary, field: String, pointer: String) -> String:
	if not record.has(field):
		_add_error(pointer + "/" + field, "required asset reference is missing; set an existing asset id")
		return ""
	var value: Variant = record[field]
	if not value is String or value.is_empty():
		_add_error(pointer + "/" + field, "must name an existing asset; set a valid asset id")
		return ""
	return value

func _table(name: String) -> Dictionary:
	if not _data.has(name):
		return {}
	var value: Variant = _data[name]
	if not value is Dictionary:
		_add_error("/" + name, "must be an object; restore the bank table")
		return {}
	return value

func _lookup(table_value: Variant, key: String) -> Dictionary:
	if not table_value is Dictionary:
		return {}
	var value: Variant = table_value.get(key, {})
	return value if value is Dictionary else {}

func _asset_stream_for(asset_id: Variant) -> AudioStreamWAV:
	var stream: Variant = _asset_streams.get(str(asset_id))
	return stream as AudioStreamWAV if stream is AudioStreamWAV else null

func _relative_path(path: String) -> String:
	if path.is_absolute_path() or path.begins_with("res://") or path.begins_with("user://"):
		return _absolute_path(path)
	return base_dir.path_join(path)

func _absolute_path(path: String) -> String:
	if path.begins_with("res://") or path.begins_with("user://"):
		return ProjectSettings.globalize_path(path)
	if path.is_absolute_path():
		return path
	var current_directory := DirAccess.open(".")
	var working_directory_path := ProjectSettings.globalize_path("res://" + path)
	if current_directory != null:
		working_directory_path = current_directory.get_current_dir().path_join(path)
	if FileAccess.file_exists(working_directory_path):
		return working_directory_path
	var project_path := ProjectSettings.globalize_path("res://" + path)
	return project_path if FileAccess.file_exists(project_path) else working_directory_path

func _hash_bytes(bytes: PackedByteArray) -> String:
	var context := HashingContext.new()
	context.start(HashingContext.HASH_SHA256)
	context.update(bytes)
	return context.finish().hex_encode()

func _is_number(value: Variant) -> bool:
	return typeof(value) == TYPE_INT or typeof(value) == TYPE_FLOAT

func _pointer_segment(value: String) -> String:
	return value.replace("~", "~0").replace("/", "~1")

func _add_error(pointer: String, remedy: String) -> void:
	errors.append("%s: %s" % [pointer, remedy])
