extends SceneTree
## Acceptance check for TideVoices: cap, steal ranking (GOD-006), polyphony, expiry, release and a random no-leak run.

func _initialize() -> void:
	var c := TideCheck.new()
	_global_cap(c)
	_polyphony(c)
	_lifetimes(c)
	_fuzz(c)
	quit(c.finish("check_voices"))

func _ev(id: String, priority: int, polyphony: int = 8) -> Dictionary:
	return {"id": id, "priority": priority, "polyphony": polyphony}

func _global_cap(c: TideCheck) -> void:
	var v := TideVoices.new(3)
	var ids: Array[int] = []
	for i in 3:
		ids.append(v.request(_ev("e%d" % i, 10), 5, "p", i)["voice_id"])
	var r := v.request(_ev("e3", 10), 5, "p", 3)
	c.expect(r["accepted"], "equal rank: newer request accepted")
	c.expect_eq(r["stolen"], [ids[0]], "equal rank: oldest voice stolen")
	c.expect_eq(v.active_count(), 3, "cap holds after steal")
	var w := TideVoices.new(2)
	w.request(_ev("hi1", 50), 5, "p", 0)
	w.request(_ev("hi2", 50), 5, "p", 1)
	var weak := w.request(_ev("lo", 5), 5, "p", 2)
	c.expect(not weak["accepted"] and weak["reason"] == "voice_budget", "weakest incoming is dropped")
	c.expect_eq(w.active_count(), 2, "drop leaves active unchanged")
	var b := TideVoices.new(1)
	b.request(_ev("a", 10), 5, "p", 0)
	c.expect(not b.request(_ev("b", 10), 3, "p", 1)["accepted"], "lower bus priority loses tie")
	var s := b.request(_ev("c", 10), 8, "p", 2)
	c.expect(s["accepted"] and s["stolen"].size() == 1, "higher bus priority steals")

func _polyphony(c: TideCheck) -> void:
	var v := TideVoices.new(16)
	var first: int = v.request(_ev("step", 10, 2), 5, "p", 0)["voice_id"]
	v.request(_ev("step", 10, 2), 5, "p", 10)
	var r := v.request(_ev("step", 10, 2), 5, "p", 20)
	c.expect(r["accepted"] and r["stolen"] == [first], "polyphony overflow steals the oldest of that event")
	c.expect_eq(v.active_ids_for("step").size(), 2, "event holds polyphony voices")

func _lifetimes(c: TideCheck) -> void:
	var v := TideVoices.new(4)
	var id: int = v.request(_ev("shot", 10), 5, "p", 0, 1000)["voice_id"]
	c.expect_eq(v.advance(999).size(), 0, "voice alive before its end frame")
	c.expect_eq(v.advance(1000), [id], "voice expires at start+duration")
	c.expect_eq(v.active_count(), 0, "expired voice no longer counted")
	var bed: int = v.request(_ev("bed", 10), 5, "p", 0)["voice_id"]
	v.begin_release(bed, 100, 500)
	c.expect_eq(v.advance(599).size(), 0, "releasing voice still counted")
	c.expect_eq(v.active_count(), 1, "release counts toward the cap")
	c.expect_eq(v.advance(600), [bed], "voice ends when release ends")
	var manual: int = v.request(_ev("m", 10), 5, "p", 0)["voice_id"]
	v.end(manual)
	c.expect_eq(v.active_count(), 0, "end() frees the voice")

func _fuzz(c: TideCheck) -> void:
	var rng := RandomNumberGenerator.new()
	rng.seed = 99
	var v := TideVoices.new(6)
	var live: Dictionary = {}
	var frame := 0
	var cap_ok := true
	for i in 1000:
		frame += rng.randi_range(0, 300)
		for ended in v.advance(frame):
			live.erase(ended)
		var event := _ev("e%d" % rng.randi_range(0, 4), rng.randi_range(0, 255), rng.randi_range(1, 3))
		var r := v.request(event, rng.randi_range(0, 9), "p%d" % rng.randi_range(0, 2), frame, rng.randi_range(100, 5000))
		for s: int in r["stolen"]:
			live.erase(s)
		if r["accepted"]:
			live[r["voice_id"]] = true
		cap_ok = cap_ok and v.active_count() <= 6
	c.expect(cap_ok, "fuzz: active never exceeds cap")
	c.expect_eq(v.active_count(), live.size(), "fuzz: active count equals live ids (no leak)")
