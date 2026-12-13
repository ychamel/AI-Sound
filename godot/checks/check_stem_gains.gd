extends SceneTree
## Verify stem gates, section fades and playback cursors against the shared music vectors.

const VECTORS := "res://../tests/godot/vectors/transition_vectors.json"
const EPSILON := 1e-9

func _initialize() -> void:
	var c := TideCheck.new()
	var vectors: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(VECTORS))
	c.expect(not vectors["gain_cases"].is_empty(), "gain vectors present")
	for test: Dictionary in vectors["gain_cases"]:
		var music: Dictionary = vectors["musics"][test["music"]]
		var gains := TideStemGains.new(music, test["initial"], test["decisions"])
		for probe: Dictionary in test["probes"]:
			var frame := int(probe["frame"])
			var label := "%s %s at %d" % [test["name"], probe["stem"], frame]
			var gate := gains.gate_gain(probe["stem"], frame)
			c.expect_near(gate, probe["expected_gate_gain"], EPSILON, label + " gate")
			if probe.has("expected_voice_gains"):
				_check_voices(c, gains.voice_gains(frame), probe["expected_voice_gains"], label)
	_live_fades(c, vectors["musics"]["bar"])
	quit(c.finish("check_stem_gains"))

func _check_voices(c: TideCheck, actual: Array[Dictionary], expected: Array, label: String) -> void:
	c.expect_eq(actual.size(), expected.size(), label + " voice count")
	for index in mini(actual.size(), expected.size()):
		var got: Dictionary = actual[index]
		var want: Dictionary = expected[index]
		var voice := "%s voice %d" % [label, index]
		c.expect_eq(got["section"], want["section"], voice + " section")
		c.expect_eq(got["score_frame"], int(want["score_frame"]), voice + " position")
		c.expect_near(got["gain"], want["gain"], EPSILON, voice + " gain")

## Two changes inside one fade must attenuate both existing voices.
func _live_fades(c: TideCheck, score: Dictionary) -> void:
	var music := score.duplicate(true)
	for rule: Dictionary in music["transitions"]:
		rule["quantize"] = "now"
		rule["fade_frames"] = 100
	var initial := {"section": "shore", "level": 0}
	var schedule := TideMusicSchedule.new(music, "shore", 0)
	var gains := TideStemGains.new(music, initial, schedule.decisions)
	schedule.request_section("beyond", 0)
	schedule.request_section("shore", 25)
	var voices := gains.voice_gains(50)
	c.expect_eq(voices.size(), 3, "live changes overlap")
	if voices.size() == 3:
		var outgoing := cos(PI / 8.0)
		c.expect_near(voices[0]["gain"], sqrt(0.5) * outgoing, EPSILON, "original voice fades twice")
		c.expect_near(voices[1]["gain"], sqrt(0.5) * outgoing, EPSILON, "first fade continues")
		c.expect_near(voices[2]["gain"], sin(PI / 8.0), EPSILON, "second incoming voice")
	c.expect_eq(gains.voice_gains(125).size(), 1, "outgoing voices expire")
	schedule.seek(0, [])
	c.expect_eq(gains.voice_gains(50).size(), 1, "seek clears live fades")
