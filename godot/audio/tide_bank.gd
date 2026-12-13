class_name TideBank
extends RefCounted
## Loads and validates a portable bank (bank.v1) and decodes its WAV assets into engine streams.

var ok: bool = false
var errors: Array[String] = []
var base_dir: String = ""
var sha256: String = ""

static func open(_path: String) -> TideBank:
	var bank := TideBank.new()
	bank.errors.append("TideBank not implemented")
	return bank

func event(_id: String) -> Dictionary:
	return {}

func cue(_id: String) -> Dictionary:
	return {}

func cue_stream(_cue_id: String) -> AudioStreamWAV:
	return null

func cue_frames(_cue_id: String) -> int:
	return -1

func score(_id: String) -> Dictionary:
	return {}

func mix() -> Dictionary:
	return {}

func scene(_id: String) -> Dictionary:
	return {}

func scene_trace(_id: String) -> Dictionary:
	return {}

func stem_stream(_score_id: String, _stem_id: String) -> AudioStreamWAV:
	return null
