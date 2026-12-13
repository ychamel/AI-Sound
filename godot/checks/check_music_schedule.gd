extends SceneTree
## Acceptance check for TideMusicSchedule: bar quantization vectors, supersede/cancel, loop wrap, sections, seek and trace parity.

const FIXTURE_BANK := "res://../build/godot_fixture/bank/bank.json"
const BAR := 120000

func _initialize() -> void:
	var c := TideCheck.new()
	var score := _score()
	_levels(c, score)
	_sections(c, score)
	_seek(c, score)
	_vectors(c)
	_parity(c)
	quit(c.finish("check_music_schedule"))

## 96 BPM 4/4: shore = 8 looping bars, beyond = 4 bars; transitions quantize to the bar.
func _score() -> Dictionary:
	var bars: Array = []
	var beats: Array = []
	for i in 13:
		bars.append(i * BAR)
	for i in 49:
		beats.append(i * 30000)
	return {"id": "causeway", "frames": 12 * BAR, "bars": bars, "beats": beats, "level_quantize": "bar", "fade_frames": 12000,
		"sections": [{"id": "shore", "start_frame": 0, "end_frame": 8 * BAR, "loop": true}, {"id": "beyond", "start_frame": 8 * BAR, "end_frame": 12 * BAR, "loop": false}],
		"transitions": [{"from": "shore", "to": "beyond", "quantize": "bar", "fade_frames": 24000}, {"from": "beyond", "to": "shore", "quantize": "bar", "fade_frames": 24000}]}

func _levels(c: TideCheck, score: Dictionary) -> void:
	var s := TideMusicSchedule.new(score, "shore", 0)
	var d := s.request_level(1, 330240)
	c.expect_eq([d["status"], int(d["due_frame"]), int(d["request_frame"])], ["pending", 360000, 330240], "level request waits for next bar")
	c.expect_eq(s.advance(359999).size(), 0, "nothing applied before the boundary")
	var applied := s.advance(360000)
	c.expect_eq(applied.size(), 1, "applied at the boundary")
	c.expect_eq(int(applied[0]["resolved_frame"]), 360000, "resolved frame equals due frame")
	c.expect_eq(s.state(360000)["level"], 1, "level is 1 after boundary")
	var exact := TideMusicSchedule.new(score, "shore", 0).request_level(1, 360000)
	c.expect_eq([exact["status"], int(exact["resolved_frame"])], ["applied", 360000], "exact boundary applies immediately")
	var late := TideMusicSchedule.new(score, "shore", 0).request_level(1, 360001)
	c.expect_eq(int(late["due_frame"]), 480000, "late request targets next bar, never backdates")
	var retreat := TideMusicSchedule.new(score, "shore", 0)
	retreat.request_level(1, 330240)
	retreat.request_level(0, 345000)
	c.expect_eq(retreat.decisions.size(), 1, "redundant request adds no row")
	var row: Dictionary = retreat.decisions[0]
	c.expect_eq([row["status"], int(row["resolved_frame"]), int(row["due_frame"])], ["cancelled", 345000, 360000], "retreat cancels, keeps original due frame")
	c.expect_eq(retreat.advance(400000).size(), 0, "cancelled request never applies")
	var sup := TideMusicSchedule.new(score, "shore", 0)
	sup.request_level(1, 10)
	sup.request_level(2, 20)
	c.expect_eq([sup.decisions[0]["status"], sup.decisions[1]["status"]], ["cancelled", "pending"], "new target supersedes pending")

func _sections(c: TideCheck, score: Dictionary) -> void:
	var s := TideMusicSchedule.new(score, "shore", 1)
	c.expect_eq(int(s.state(8 * BAR - 1)["score_frame"]), 8 * BAR - 1, "offset advances with transport")
	c.expect_eq(int(s.state(8 * BAR + 10)["score_frame"]), 10, "looping section wraps to its start")
	var d := s.request_section("beyond", 500000)
	c.expect_eq(int(d["due_frame"]), 600000, "section change quantized per transition")
	s.request_level(2, 500000)
	s.advance(600000)
	var st := s.state(600000)
	c.expect_eq([st["section"], int(st["score_frame"])], ["beyond", 8 * BAR], "section entry starts at destination start")
	c.expect_eq(st["level"], 2, "same-frame section change keeps the level")
	var next := s.request_level(0, 600010)
	c.expect_eq(int(next["due_frame"]), 720000, "boundaries recomputed inside the new section")

func _seek(c: TideCheck, score: Dictionary) -> void:
	var live := TideMusicSchedule.new(score, "shore", 0)
	live.request_level(1, 330240)
	live.advance(400000)
	var rebuilt := TideMusicSchedule.new(score, "shore", 0)
	rebuilt.seek(400000, [{"frame": 330240, "op": "level", "value": 1}])
	c.expect_eq(rebuilt.state(400000), live.state(400000), "seek reproduces live state")

func _parity(c: TideCheck) -> void:
	var bank := TideBank.open(FIXTURE_BANK)
	c.expect(bank.ok, "fixture bank opens: %s" % [bank.errors])
	if not bank.ok:
		return
	var trace := bank.scene_trace("replay")
	var s := TideMusicSchedule.new(bank.score(trace["music"]["score_id"]), trace["music"]["section"], int(trace["music"]["level"]))
	for a: Dictionary in trace["actions"]:
		if a["op"] == "level":
			s.request_level(int(a["level"]), int(a["frame"]))
		elif a["op"] == "section":
			s.request_section(a["section"], int(a["frame"]))
	s.advance(int(trace["frames"]))
	c.expect_eq(s.decisions.size(), trace["decisions"].size(), "decision count matches trace")
	for i in mini(s.decisions.size(), trace["decisions"].size()):
		var got: Dictionary = s.decisions[i]
		var want: Dictionary = trace["decisions"][i]
		c.expect_eq(got, _integer_fields(want), "trace decision %d" % i)

## JSON decodes all numbers as floats. Decision and state fields are integral.
func _integer_fields(row: Dictionary) -> Dictionary:
	var result := row.duplicate()
	for key: String in row:
		if typeof(row[key]) == TYPE_FLOAT:
			result[key] = int(row[key])
	return result

func _transport_frame(wall: int, pauses: Array) -> int:
	var frame := wall
	for pause: Dictionary in pauses:
		frame -= clampi(wall - int(pause["at_wall"]), 0, int(pause["frames"]))
	return frame

func _vectors(c: TideCheck) -> void:
	var path := "res://../tests/godot/vectors/transition_vectors.json"
	var vectors: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(path))
	c.expect(not vectors["schedule_cases"].is_empty(), "schedule vectors present")
	for test: Dictionary in vectors["schedule_cases"]:
		var initial: Dictionary = test["initial"]
		var music: Dictionary = vectors["musics"][test["music"]]
		var schedule := TideMusicSchedule.new(music, initial["section"], int(initial["level"]))
		var label: String = test["name"]
		var pauses: Array = test.get("pause", [])
		var history: Array = test["requests"].duplicate(true)
		for request: Dictionary in history:
			request["frame"] = _transport_frame(int(request["frame"]), pauses)
		for pause: Dictionary in pauses:
			var wall := int(pause["at_wall"])
			var frozen := _transport_frame(wall, pauses)
			schedule.seek(frozen, history)
			var before := schedule.state(frozen)
			var resumed := _transport_frame(wall + int(pause["frames"]), pauses)
			c.expect_eq(schedule.state(resumed), before, label + " frozen state")
		for probe: Dictionary in test["expected_state_at"]:
			var frame := int(probe["frame"])
			schedule.seek(frame, history)
			var actual := schedule.state(frame)
			actual.erase("pending")
			c.expect_eq(actual, _integer_fields(probe), "%s at %d" % [label, frame])
		schedule.seek(int(test["frames"]) - 1, history)
		var expected: Array[Dictionary] = []
		for row: Dictionary in test["expected_decisions"]:
			expected.append(_integer_fields(row))
		c.expect_eq(schedule.decisions, expected, label + " decisions")
