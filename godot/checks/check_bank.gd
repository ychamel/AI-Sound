extends SceneTree
## Acceptance check for TideBank: opens the fixture bank, resolves streams and rejects five kinds of broken banks.

const BANK_DIR := "res://../build/godot_fixture/bank"

func _initialize() -> void:
	var c := TideCheck.new()
	var bank := TideBank.open(BANK_DIR + "/bank.json")
	c.expect(bank.ok, "fixture bank opens: %s" % [bank.errors])
	if bank.ok:
		_good(c, bank)
		_broken(c)
	quit(c.finish("check_bank"))

func _good(c: TideCheck, bank: TideBank) -> void:
	c.expect_eq(bank.sha256.length(), 64, "bank sha256 recorded")
	c.expect(not bank.event("footstep").is_empty(), "event footstep resolves")
	c.expect(bank.event("no_such_event").is_empty(), "unknown event is empty")
	var cue_id: String = bank.event("coast")["takes"][0]["cue_id"]
	var stream := bank.cue_stream(cue_id)
	c.expect(stream != null and stream.mix_rate == 48000 and stream.stereo, "cue stream is 48 kHz stereo")
	c.expect_eq(stream.loop_mode, AudioStreamWAV.LOOP_FORWARD, "bed cue loops forward")
	c.expect_eq(stream.loop_end, int(bank.cue(cue_id)["loop"][1]), "loop end from cue.loop frames")
	c.expect(bank.cue_stream(cue_id) == stream, "cue stream is cached")
	var shot: String = bank.event("ui_accept")["takes"][0]["cue_id"]
	c.expect_eq(bank.cue_stream(shot).loop_mode, AudioStreamWAV.LOOP_DISABLED, "one-shot cue has no loop")
	c.expect(bank.cue_frames(shot) > 0, "cue frames from asset")
	c.expect(bank.stem_stream("causeway", "score") != null, "stem stream resolves")
	c.expect(not bank.scene_trace("replay").is_empty(), "scene trace loads")
	c.expect(bank.mix().has("buses"), "mix manifest available")

## Writes a mutated copy of bank.json beside the original so relative audio paths still resolve.
func _mutated(mutate: Callable, name: String) -> TideBank:
	var data: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(BANK_DIR + "/bank.json"))
	mutate.call(data)
	var path := BANK_DIR + "/bank_bad_%s.json" % name
	var file := FileAccess.open(path, FileAccess.WRITE)
	file.store_string(JSON.stringify(data))
	file.close()
	var bank := TideBank.open(path)
	DirAccess.remove_absolute(ProjectSettings.globalize_path(path))
	return bank

func _broken(c: TideCheck) -> void:
	var cases := {
		"version": func(d: Dictionary) -> void: d["version"] = 2,
		"dangling_cue": func(d: Dictionary) -> void: d["cues"][d["cues"].keys()[0]]["asset_id"] = "0".repeat(64),
		"bad_sha": func(d: Dictionary) -> void: d["assets"][d["assets"].keys()[0]]["sha256"] = "f".repeat(64),
		"wrong_frames": func(d: Dictionary) -> void: d["assets"][d["assets"].keys()[0]]["frames"] += 7,
		"missing_wav": func(d: Dictionary) -> void: d["assets"][d["assets"].keys()[0]]["path"] = "audio/missing.wav",
	}
	for name: String in cases:
		var bank := _mutated(cases[name], name)
		c.expect(not bank.ok and bank.errors.size() > 0, "broken bank rejected: %s" % name)
		if bank.errors.size() > 0:
			c.expect(bank.errors[0].begins_with("/") or bank.errors[0].contains("bank"), "error names a path: %s" % bank.errors[0])
