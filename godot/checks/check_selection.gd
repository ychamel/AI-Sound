extends SceneTree
## Acceptance check for TideSelection: hand-computed hash vectors, cooldown, independence and trace parity.

const FIXTURE_BANK := "res://../build/godot_fixture/bank/bank.json"

func _initialize() -> void:
	var c := TideCheck.new()
	_vectors(c)
	_parity(c)
	quit(c.finish("check_selection"))

func _event(selection: String, cooldown: int) -> Dictionary:
	return {"id": "e3", "selection": selection, "cooldown_frames": cooldown, "parameters": {},
		"takes": [{"id": "a", "cue_id": "ca"}, {"id": "b", "cue_id": "cb"}, {"id": "c", "cue_id": "cc"}]}

func _play_ids(sel: TideSelection, event: Dictionary, emitter: String, count: int) -> Array:
	var ids: Array = []
	for i in count:
		var take: String = sel.peek(event, emitter, {})["take"]["id"]
		sel.commit(event, emitter, take, i * 1000)
		ids.append(take)
	return ids

func _vectors(c: TideCheck) -> void:
	# Expected ids come from sha256("12345|e3|player|<count>") mod remaining takes, computed independently in Python.
	var event := _event("no_repeat", 0)
	var sel := TideSelection.new(12345)
	c.expect_eq(_play_ids(sel, event, "player", 6), ["b", "c", "b", "c", "b", "c"], "no_repeat sequence seed 12345")
	var first_sel := TideSelection.new(12345)
	c.expect_eq(_play_ids(first_sel, _event("first", 0), "player", 3), ["a", "a", "a"], "first picks first eligible")
	var peek_sel := TideSelection.new(12345)
	var p1: Dictionary = peek_sel.peek(event, "player", {})
	var p2: Dictionary = peek_sel.peek(event, "player", {})
	c.expect_eq(p1["take"]["id"], p2["take"]["id"], "peek does not advance")
	var other := TideSelection.new(12345)
	_play_ids(other, event, "gull", 4)
	c.expect_eq(_play_ids(other, event, "player", 2), ["b", "c"], "emitters have independent sequences")
	var cool := TideSelection.new(1)
	var ev_cool := _event("first", 100)
	cool.commit(ev_cool, "player", "a", 1000)
	c.expect(cool.in_cooldown(ev_cool, "player", 1099), "inside cooldown at last+99")
	c.expect(not cool.in_cooldown(ev_cool, "player", 1100), "allowed at exactly last+cooldown")
	c.expect(not cool.in_cooldown(ev_cool, "gull", 1001), "cooldown is per emitter")
	var footstep := {"id": "footstep", "selection": "first", "cooldown_frames": 0,
		"parameters": {"surface": {"type": "enum", "values": ["stone", "wet_wood"], "default": "stone"},
			"speed": {"type": "number", "min": 0, "max": 1, "default": 0.5}},
		"takes": [{"id": "s1", "cue_id": "x", "when": {"surface": "stone"}}, {"id": "w1", "cue_id": "y", "when": {"surface": "wet_wood"}}]}
	var ps := TideSelection.new(1)
	var merged: Dictionary = ps.merge_params(footstep, {"surface": "wet_wood"})
	c.expect(merged["ok"] and merged["params"]["speed"] == 0.5, "merge applies defaults")
	c.expect_eq(ps.peek(footstep, "player", merged["params"])["take"]["id"], "w1", "when filter selects wet_wood take")
	c.expect(not ps.merge_params(footstep, {"surface": "sand"})["ok"], "rejects out-of-domain enum")
	c.expect(not ps.merge_params(footstep, {"bogus": 1})["ok"], "rejects unknown parameter")
	var flagged := {"id": "flagged", "selection": "first", "cooldown_frames": 0,
		"parameters": {"wet": {"type": "boolean", "default": true}, "legacy": {"type": "bool", "default": true}},
		"takes": [{"id": "t", "cue_id": "x"}]}
	var flag_merged: Dictionary = ps.merge_params(flagged, {"wet": false})
	c.expect(not flag_merged["ok"], "unknown parameter type 'bool' is still rejected")
	flagged["parameters"].erase("legacy")
	var flag_default: Dictionary = ps.merge_params(flagged, {})
	c.expect(flag_default["ok"] and flag_default["params"]["wet"] == true, "boolean default is applied")
	flag_merged = ps.merge_params(flagged, {"wet": false})
	c.expect(flag_merged["ok"] and flag_merged["params"]["wet"] == false, "explicit boolean is accepted")
	c.expect(not ps.merge_params(flagged, {"wet": "yes"})["ok"], "non-boolean value is rejected")

func _parity(c: TideCheck) -> void:
	var bank := TideBank.open(FIXTURE_BANK)
	c.expect(bank.ok, "fixture bank opens: %s" % [bank.errors])
	if not bank.ok:
		return
	var trace := bank.scene_trace("replay")
	var sel := TideSelection.new(int(trace["seed"]))
	var checked := 0
	for play: Dictionary in trace["plays"]:
		var event := bank.event(play["event_id"])
		var merged: Dictionary = sel.merge_params(event, play["params"])
		if sel.in_cooldown(event, play["emitter"], int(play["frame"])):
			c.expect_eq(play["status"], "dropped", "cooldown drop matches trace at frame %d" % int(play["frame"]))
			continue
		var take: String = sel.peek(event, play["emitter"], merged["params"])["take"]["id"]
		if play["status"] == "played":
			c.expect_eq(take, play["take_id"], "take parity %s@%d" % [play["event_id"], int(play["frame"])])
			sel.commit(event, play["emitter"], take, int(play["frame"]))
			checked += 1
	c.expect(checked > 5, "parity covered more than 5 played rows")
