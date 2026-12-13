## Compact live transport readout, contextual controls and pause overlay.
extends CanvasLayer
class_name TideHud

const INK := Color("#091e24eb")
const FOAM := Color("#9ee9dc")
const BRASS := Color("#ffcf88")
const CONTROLS := "WASD / arrows   Move     Mouse   Look     Shift   Slow     F   Gate     G   Gull     1–3   Intensity     Esc   Pause"

var _telemetry: Label
var _hint: Label
var _overlay: ColorRect
var _message: Label


func _ready() -> void:
	_telemetry = _strip(Control.PRESET_CENTER_TOP, FOAM, 14)
	_hint = _strip(Control.PRESET_CENTER_BOTTOM, BRASS, 15)
	_overlay = ColorRect.new()
	_overlay.color = INK
	add_child(_overlay)
	_overlay.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	_message = Label.new()
	_overlay.add_child(_message)
	_message.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	_message.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	_message.vertical_alignment = VERTICAL_ALIGNMENT_CENTER
	_message.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_message.add_theme_color_override("font_color", FOAM)
	_message.add_theme_font_size_override("font_size", 19)
	_overlay.hide()


func _strip(anchor: Control.LayoutPreset, color: Color, size_px: int) -> Label:
	var strip := Label.new()
	add_child(strip)
	strip.set_anchors_and_offsets_preset(anchor)
	strip.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	strip.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	strip.add_theme_color_override("font_color", color)
	strip.add_theme_font_size_override("font_size", size_px)
	var background := StyleBoxFlat.new()
	background.bg_color = INK
	background.set_content_margin_all(8)
	background.content_margin_left = 18
	background.content_margin_right = 18
	strip.add_theme_stylebox_override("normal", background)
	return strip


func refresh(walk: TideWalk, level: int, stats: Dictionary, frame: int) -> void:
	var state := "open" if walk.unlocked else "locked"
	var prompt := CONTROLS
	if walk.unlocked:
		if walk.in_reach():
			prompt = "Gate open     •     Walk through the arch"
	elif walk.progress > 0.0:
		state = "lifting"
		prompt = "Hold F   •   %d%%      Space   Skip" % int(walk.progress * 100)
	elif walk.in_reach():
		prompt = "Hold F to lift the gate"
	_set_strip(_hint, prompt, Control.PRESET_CENTER_BOTTOM)
	var telemetry := "Intensity %d/2     •     Surface %s     •     Gate %s     •     Voices %d/%d     •     Frame %08d" % [
		level, walk.surface.replace("_", " ").capitalize(), state, stats.active, stats.cap, frame
	]
	_set_strip(_telemetry, telemetry, Control.PRESET_CENTER_TOP)


func _set_strip(strip: Label, content: String, anchor: Control.LayoutPreset) -> void:
	strip.text = content
	var width := get_viewport().get_visible_rect().size.x
	var font := strip.get_theme_font("font")
	var size_px := strip.get_theme_font_size("font_size")
	var text_size := font.get_string_size(content, HORIZONTAL_ALIGNMENT_LEFT, -1, size_px)
	strip.size.x = minf(width, ceilf(text_size.x) + strip.get_theme_stylebox("normal").get_minimum_size().x)
	strip.set_offsets_preset(anchor, Control.PRESET_MODE_KEEP_WIDTH)


func pause_menu(paused: bool) -> void:
	_overlay.visible = paused
	_message.text = "THE TIDE GATE    /    Paused\n\nHold F to lift the gate    •    Space to skip the lift\n1 / 2 / 3    Set intensity to 0 / 1 / 2\n\nEsc   Resume       Q   Quit"


func failure(reason: String) -> void:
	_overlay.show()
	_message.text = "THE TIDE GATE\n\n%s\n\nEsc   Quit" % reason
