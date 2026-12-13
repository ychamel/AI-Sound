class_name TideSelection
extends RefCounted
## Selects takes deterministically and tracks cooldowns per event and emitter.

var _seed: int
var _state: Dictionary = {}


func _init(seed: int) -> void:
	_seed = seed


## Applies defaults and rejects unknown or out-of-domain event parameters.
func merge_params(event: Dictionary, params: Dictionary) -> Dictionary:
	var definitions: Dictionary = event.get("parameters", {})
	for parameter_name: Variant in params:
		if not definitions.has(parameter_name):
			return _parameter_error(str(parameter_name), "is unknown")

	var merged: Dictionary = {}
	for parameter_name: Variant in definitions:
		var name := str(parameter_name)
		var definition: Dictionary = definitions[parameter_name]
		if params.has(parameter_name):
			merged[parameter_name] = params[parameter_name]
		elif definition.has("default"):
			merged[parameter_name] = definition["default"]
		else:
			return _parameter_error(name, "has no default")

		var validation_error := _validate_parameter(definition, merged[parameter_name])
		if not validation_error.is_empty():
			return _parameter_error(name, validation_error)

	return {"ok": true, "params": merged, "error": ""}


func _parameter_error(parameter_name: String, reason: String) -> Dictionary:
	return {"ok": false, "params": {}, "error": "parameter '%s' %s" % [parameter_name, reason]}


func _validate_parameter(definition: Dictionary, value: Variant) -> String:
	match str(definition.get("type", "")):
		"enum":
			var values: Variant = definition.get("values", [])
			if typeof(values) != TYPE_ARRAY or value not in values:
				return "is outside its enum domain"
		"boolean":
			if typeof(value) != TYPE_BOOL:
				return "must be a boolean"
		"number":
			if typeof(value) != TYPE_INT and typeof(value) != TYPE_FLOAT:
				return "must be a number"
			var number := float(value)
			if not is_finite(number):
				return "must be a finite number"
			var minimum := float(definition.get("min", -INF))
			var maximum := float(definition.get("max", INF))
			if number < minimum or number > maximum:
				return "is outside [%s, %s]" % [minimum, maximum]
		_:
			return "has unsupported type '%s'" % str(definition.get("type", ""))
	return ""


## Reports whether this event and emitter are still inside their cooldown.
func in_cooldown(event: Dictionary, emitter: String, frame: int) -> bool:
	var state := _emitter_state(str(event.get("id", "")), emitter)
	if not state.has("last_frame"):
		return false
	return frame - int(state["last_frame"]) < int(event.get("cooldown_frames", 0))


## Selects the next eligible take without changing the sequence state.
func peek(event: Dictionary, emitter: String, params: Dictionary) -> Dictionary:
	var event_id := str(event.get("id", ""))
	var state := _emitter_state(event_id, emitter)
	var count := int(state.get("count", 0))
	var eligible: Array[Dictionary] = []
	var takes: Array = event.get("takes", [])
	for take_value: Variant in takes:
		if typeof(take_value) != TYPE_DICTIONARY:
			continue
		var take: Dictionary = take_value
		if _matches_params(take.get("when", {}), params):
			eligible.append(take)
	if eligible.is_empty():
		return {"take": {}, "count": count}

	var selection := str(event.get("selection", "first"))
	if selection == "first":
		return {"take": _effective_take(event, eligible[0], params), "count": count}

	if eligible.size() > 1 and state.has("last_take_id"):
		var previous_id := str(state["last_take_id"])
		var without_previous: Array[Dictionary] = []
		for take in eligible:
			if str(take.get("id", "")) != previous_id:
				without_previous.append(take)
		eligible = without_previous
	if eligible.is_empty():
		return {"take": {}, "count": count}

	var hash_input := "%d|%s|%s|%d" % [_seed, event_id, emitter, count]
	var index := hash_input.sha256_text().left(7).hex_to_int() % eligible.size()
	return {"take": _effective_take(event, eligible[index], params), "count": count}


func _matches_params(when: Variant, params: Dictionary) -> bool:
	if typeof(when) != TYPE_DICTIONARY:
		return false
	var conditions: Dictionary = when
	for parameter_name: Variant in conditions:
		if not params.has(parameter_name) or params[parameter_name] != conditions[parameter_name]:
			return false
	return true


func _effective_take(event: Dictionary, source_take: Dictionary, params: Dictionary) -> Dictionary:
	var take := source_take.duplicate(true)
	var gain_db := float(event.get("gain_db", 0.0)) + float(take.get("gain_db", 0.0))
	var pitch_st := float(take.get("pitch_st", 0.0))
	var parameter_definitions: Dictionary = event.get("parameters", {})
	var modulations: Array = event.get("modulation", [])
	for modulation_value: Variant in modulations:
		if typeof(modulation_value) != TYPE_DICTIONARY:
			continue
		var modulation: Dictionary = modulation_value
		var parameter_name := str(modulation.get("parameter", ""))
		var definition: Dictionary = parameter_definitions.get(parameter_name, {})
		var value := float(params.get(parameter_name, definition.get("default", 0.0)))
		var value_range: Array = modulation.get("range", [])
		if value_range.size() != 2:
			continue
		var minimum := float(definition.get("min", value))
		var maximum := float(definition.get("max", value))
		var fraction := 0.0 if minimum == maximum else (value - minimum) / (maximum - minimum)
		var offset := float(value_range[0]) + fraction * (float(value_range[1]) - float(value_range[0]))
		match str(modulation.get("target", "")):
			"gain_db":
				gain_db += offset
			"pitch_st":
				pitch_st += offset
	take["gain_db"] = gain_db
	take["pitch_st"] = pitch_st
	return take


## Records an accepted play and advances this event/emitter sequence.
func commit(event: Dictionary, emitter: String, take_id: String, frame: int) -> void:
	var event_id := str(event.get("id", ""))
	var event_state: Dictionary = _state.get(event_id, {})
	var state: Dictionary = event_state.get(emitter, {})
	state["count"] = int(state.get("count", 0)) + 1
	state["last_take_id"] = take_id
	state["last_frame"] = frame
	event_state[emitter] = state
	_state[event_id] = event_state


func _emitter_state(event_id: String, emitter: String) -> Dictionary:
	var event_state: Dictionary = _state.get(event_id, {})
	return event_state.get(emitter, {})
