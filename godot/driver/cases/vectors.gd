class_name TideStressVectors
extends RefCounted
## Manual-frame checks. None of these frames are samples of the live transport.

const CASES := [
	"sched_quantize", "sched_supersede_retreat", "sched_late_request", "sched_section_wrap",
	"sel_parity_replay", "voices_polyphony_steal", "voices_global_overflow"
]

var bank: TideBank
var observer: TideObserver
var score: Dictionary
var schedule: TideMusicSchedule
var bar: int


func run(id: String) -> Dictionary:
	score = bank.score("causeway")
	bar = int(score.bars[1])
	schedule = TideMusicSchedule.new(score, "shore", 0)
	var result: Dictionary = call(id)
	for decision in schedule.decisions:
		observer.record(id, "decision", decision.request_frame, decision.merged({"vector": true}))
	result.vector = true
	return result


func sched_quantize() -> Dictionary:
	var early := schedule.request_level(1, bar - 1)
	var before := schedule.state(bar - 1)
	var on := schedule.state(bar)
	var exact := schedule.request_level(2, bar * 2)
	return {"ok": before.level == 0 and on.level == 1 and early.due_frame == bar
			and exact.resolved_frame == bar * 2, "frame": bar * 2}


func sched_supersede_retreat() -> Dictionary:
	var first := schedule.request_level(1, 1)
	var second := schedule.request_level(2, 2)
	schedule.request_level(0, 3)
	var state := schedule.state(bar)
	return {"ok": first.status == "cancelled" and first.resolved_frame == 2
			and second.status == "cancelled" and second.resolved_frame == 3
			and state.pending.is_empty() and state.level == 0, "frame": bar}


func sched_late_request() -> Dictionary:
	var late := schedule.request_level(1, bar + 1)
	schedule.advance(bar * 2 + 1)
	return {"ok": late.due_frame == bar * 2 and late.status == "applied", "frame": bar * 2 + 1}


func sched_section_wrap() -> Dictionary:
	var end := int(score.sections[0].end_frame)
	var level := schedule.request_level(1, end - 1)
	var wrapped := schedule.state(end)
	var section := schedule.request_section("beyond", end + 1)
	var entered := schedule.state(end + bar)
	return {"ok": level.due_frame == end and wrapped.score_frame == 0
			and section.due_frame == end + bar and entered.section == "beyond"
			and entered.level == 1 and entered.score_frame == int(score.sections[1].start_frame),
			"frame": end + bar}


func sel_parity_replay() -> Dictionary:
	var trace := bank.scene_trace("replay")
	var selection := TideSelection.new(int(trace.seed))
	var matches := 0
	for expected: Dictionary in trace.plays:
		var event := bank.event(expected.event_id)
		var at := int(expected.frame)
		var emitter := str(expected.emitter)
		var params := selection.merge_params(event, expected.params)
		var dropped := selection.in_cooldown(event, emitter, at)
		var take_id := ""
		if not dropped:
			var take: Dictionary = selection.peek(event, emitter, params.params).take
			take_id = take.id
			selection.commit(event, emitter, take_id, at)
		if (dropped and expected.get("reason") == "cooldown" and expected.status == "dropped"
				or not dropped and expected.status == "played" and expected.take_id == take_id):
			matches += 1
		observer.record("sel_parity_replay", "selection", at, {"vector": true,
				"event_id": event.id, "emitter": emitter, "take_id": take_id, "dropped": dropped})
	return {"ok": matches > 0 and matches == trace.plays.size(), "matches": matches,
			"plays": trace.plays.size(), "frame": int(trace.frames)}


func voices_polyphony_steal() -> Dictionary:
	var pool := TideVoices.new(3)
	var event := {"id": "a", "polyphony": 2}
	var first := pool.request(event, 1, "one", 0)
	pool.request(event, 1, "two", 1)
	var overflow := pool.request(event, 1, "three", 2)
	return {"ok": overflow.reason == "polyphony" and overflow.stolen == [first.voice_id]
			and overflow.active == 2, "frame": 2, "voices": overflow.active, "cap": 3}


func voices_global_overflow() -> Dictionary:
	var pool := TideVoices.new(2)
	var first := pool.request({"id": "a", "priority": 2}, 1, "one", 0)
	pool.begin_release(first.voice_id, 1, 10)
	pool.request({"id": "b", "priority": 3}, 1, "two", 1)
	var low := pool.request({"id": "c", "priority": 1}, 1, "three", 2)
	var high := pool.request({"id": "d", "priority": 4}, 1, "four", 3)
	return {"ok": not low.accepted and low.reason == "voice_budget"
			and high.stolen == [first.voice_id] and high.active == 2,
			"frame": 3, "voices": high.active, "cap": 2}
