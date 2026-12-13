## Procedural coastal scene for the Tide Gate, with authored surface regions and interaction markers.
extends Node3D
class_name TideGateWorld

const SEA_SHADER: Shader = preload("res://game/world/sea.gdshader")

const PATH_HALF_WIDTH: float = 2.2
const STONE_END_Z: float = -18.0
const BOARDWALK_END_Z: float = -32.0
const ENTRANCE_Z: float = -32.0
const COURTYARD_END_Z: float = -57.0

var _random := RandomNumberGenerator.new()
var _stone_materials: Array[StandardMaterial3D] = []
var _wood_materials: Array[StandardMaterial3D] = []
var _inside_materials: Array[StandardMaterial3D] = []
var _bollard_material: StandardMaterial3D
var _bronze_material: StandardMaterial3D
var _moss_material: StandardMaterial3D
var _salt_material: StandardMaterial3D
var _wet_wood_material: StandardMaterial3D
var _lamp_material: StandardMaterial3D
var _gull_material: StandardMaterial3D


func _ready() -> void:
	_random.seed = 714_110
	_build_materials()
	_build_environment()
	_build_sea()
	_build_causeway()
	_build_gate()
	_build_enclosure()
	_build_bollards_and_rocks()
	_build_gulls()
	_build_markers()
	_build_camera()


## Maps the stone-to-wood boundary at z=-18; the boundary itself remains stone.
## The walkable x spans are 2.3 m either side on the causeway and 4.0 m inside.
func surface_at(pos: Vector3) -> String:
	var lateral_distance := absf(pos.x)
	if pos.z >= STONE_END_Z and pos.z <= 3.0 and lateral_distance <= PATH_HALF_WIDTH + 0.1:
		return "stone"
	if pos.z >= BOARDWALK_END_Z and pos.z < STONE_END_Z and lateral_distance <= PATH_HALF_WIDTH + 0.1:
		return "wet_wood"
	if pos.z >= COURTYARD_END_Z and pos.z < -33.0 and lateral_distance <= 4.0:
		return "inside"
	return ""


func _build_materials() -> void:
	var stone_colors: Array[Color] = [
		Color("#717c79"), Color("#828b83"), Color("#687571"),
		Color("#92968a"), Color("#747e7d"), Color("#858c83")
	]
	var wood_colors: Array[Color] = [
		Color("#203e3c"), Color("#294643"), Color("#183835"), Color("#304c48")
	]
	var inside_colors: Array[Color] = [
		Color("#aa8c69"), Color("#b79b75"), Color("#957958"),
		Color("#c0a47d"), Color("#a58a68"), Color("#b19570")
	]
	for color: Color in stone_colors:
		_stone_materials.append(_material(color, 0.62, 0.04))
	for color: Color in wood_colors:
		_wood_materials.append(_material(color, 0.18, 0.16))
	for color: Color in inside_colors:
		_inside_materials.append(_material(color, 0.72, 0.02))
	_bollard_material = _material(Color("#344b4a"), 0.52, 0.16)
	_bronze_material = _material(Color("#c18d51"), 0.34, 0.52)
	_moss_material = _material(Color("#637d59"), 0.88, 0.0)
	_salt_material = _material(Color("#b1b5a5"), 0.84, 0.0)
	_wet_wood_material = _material(Color("#173b3d"), 0.22, 0.2)
	_lamp_material = _material(Color("#ffd49a"), 0.25, 0.0)
	_lamp_material.emission_enabled = true
	_lamp_material.emission = Color("#ffb75f")
	_lamp_material.emission_energy_multiplier = 1.5
	_gull_material = _material(Color("#ede7d8"), 0.76, 0.0)


func _build_environment() -> void:
	var sky_material := ProceduralSkyMaterial.new()
	sky_material.sky_top_color = Color("#3f6473")
	sky_material.sky_horizon_color = Color("#e3a780")
	sky_material.sky_curve = 0.24
	sky_material.ground_bottom_color = Color("#273d43")
	sky_material.ground_horizon_color = Color("#a87861")
	sky_material.ground_curve = 0.28
	sky_material.energy_multiplier = 0.88
	var sky := Sky.new()
	sky.sky_material = sky_material
	var environment := Environment.new()
	environment.background_mode = Environment.BG_SKY
	environment.sky = sky
	environment.ambient_light_source = Environment.AMBIENT_SOURCE_SKY
	environment.ambient_light_energy = 0.48
	environment.ambient_light_color = Color("#d6b99c")
	environment.reflected_light_source = Environment.REFLECTION_SOURCE_SKY
	environment.tonemap_mode = Environment.TONE_MAPPER_FILMIC
	environment.fog_enabled = true
	environment.fog_light_color = Color("#d6a788")
	environment.fog_density = 0.008
	environment.fog_sky_affect = 0.3
	environment.glow_enabled = true
	environment.glow_intensity = 0.55
	environment.glow_strength = 0.7
	environment.glow_bloom = 0.08
	var world_environment := WorldEnvironment.new()
	world_environment.name = "CoastalAtmosphere"
	world_environment.environment = environment
	add_child(world_environment)

	var sun_light := DirectionalLight3D.new()
	sun_light.name = "LowSunlight"
	sun_light.rotation_degrees = Vector3(-27.0, -34.0, 0.0)
	sun_light.light_color = Color("#ffd0a0")
	sun_light.light_energy = 1.35
	sun_light.shadow_enabled = true
	sun_light.directional_shadow_max_distance = 75.0
	add_child(sun_light)
	_sphere(self, "SunDisc", 1.15, Vector3(10.0, 8.0, -78.0), _emissive_material(Color("#ffbf83"), 1.1), Vector3(1.0, 0.88, 0.28))


func _build_sea() -> void:
	var shader_material := ShaderMaterial.new()
	shader_material.shader = SEA_SHADER
	shader_material.set_shader_parameter("deep_color", Vector3(0.024, 0.224, 0.267))
	shader_material.set_shader_parameter("light_color", Vector3(0.157, 0.459, 0.451))
	shader_material.set_shader_parameter("foam_color", Vector3(0.722, 0.816, 0.741))
	for side: int in range(2):
		var side_sign := -1.0 if side == 0 else 1.0
		var sea_mesh := PlaneMesh.new()
		sea_mesh.size = Vector2(48.0, 160.0)
		sea_mesh.subdivide_width = 96
		sea_mesh.subdivide_depth = 220
		var sea := MeshInstance3D.new()
		sea.name = "SeaWest" if side == 0 else "SeaEast"
		sea.mesh = sea_mesh
		sea.material_override = shader_material
		sea.position = Vector3(side_sign * 27.5, -0.38, -24.0)
		sea.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
		add_child(sea)


func _build_causeway() -> void:
	for row: int in range(18):
		var center_z := -0.5 - float(row)
		for column: int in range(2):
			var center_x := -1.06 if column == 0 else 1.06
			var size := Vector3(2.08 + _random.randf_range(-0.05, 0.04), 0.26, 0.96 + _random.randf_range(-0.015, 0.0))
			var tile := _box(self, "CausewayStone_%02d_%d" % [row, column], size, Vector3(center_x, -0.14, center_z), _stone_materials[_random.randi_range(0, _stone_materials.size() - 1)], "stone")
			tile.rotation.y = _random.randf_range(-0.012, 0.012)
			if (row + column) % 3 == 0:
				var mineral_length := _random.randf_range(0.24, 0.62)
				_box(self, "SaltVein_%02d_%d" % [row, column], Vector3(0.025, 0.012, mineral_length), Vector3(center_x + _random.randf_range(-0.68, 0.68), 0.0, center_z + _random.randf_range(-0.32, 0.32)), _salt_material, "stone", _random.randf_range(-0.5, 0.5))

	for segment: int in range(5):
		var center_z := -19.4 - float(segment) * 2.8
		for column: int in range(5):
			var center_x := -1.72 + float(column) * 0.86
			var plank_material := _wood_materials[
				_random.randi_range(0, _wood_materials.size() - 1)
			]
			_box(
				self,
				"WetPlank_%02d_%d" % [segment, column],
				Vector3(0.82, 0.2, 2.74),
				Vector3(center_x, -0.1, center_z),
				plank_material,
				"wet_wood"
			)
			for edge: int in range(2):
				var edge_sign := -1.0 if edge == 0 else 1.0
				for end: int in range(2):
					var end_sign := -1.0 if end == 0 else 1.0
					_sphere(
						self,
						"PlankNail_%02d_%d_%d_%d" % [segment, column, edge, end],
						0.033,
						Vector3(center_x + edge_sign * 0.3, 0.013, center_z + end_sign * 1.18),
						_bronze_material,
						Vector3(1.0, 0.45, 1.0)
					)
	for joint: int in range(1, 5):
		_box(
			self,
			"BoardExpansionJoint%d" % joint,
			Vector3(4.34, 0.025, 0.075),
			Vector3(0.0, 0.003, -18.0 - float(joint) * 2.8),
			_wet_wood_material,
			"wet_wood"
		)

	var boundary := _material(Color("#d3b27c"), 0.38, 0.36)
	_box(self, "SurfaceBoundaryInlay", Vector3(4.5, 0.035, 0.16), Vector3(0.0, 0.013, STONE_END_Z), boundary, "stone")
	for stud: int in range(9):
		_sphere(self, "BoundaryStud%d" % stud, 0.055, Vector3(-2.0 + float(stud) * 0.5, 0.045, STONE_END_Z), boundary, Vector3(1.0, 0.55, 1.0))


func _build_gate() -> void:
	var gate := Node3D.new()
	gate.name = "Gate"
	gate.position = Vector3(0.0, 0.0, ENTRANCE_Z)
	add_child(gate)
	var limestone := _material(Color("#b8a182"), 0.63, 0.04)
	var light_stone := _material(Color("#d0b895"), 0.56, 0.03)
	var shadow_stone := _material(Color("#87765f"), 0.7, 0.02)
	for side: int in range(2):
		var sign_x := -1.0 if side == 0 else 1.0
		var x := sign_x * 2.45
		_box(gate, "PillarFoot%d" % side, Vector3(1.42, 0.58, 1.38), Vector3(x, 0.29, 0.02), shadow_stone)
		_box(gate, "PillarBase%d" % side, Vector3(1.22, 0.4, 1.22), Vector3(x, 0.78, 0.02), light_stone)
		_box(gate, "Pillar%d" % side, Vector3(0.94, 3.32, 0.94), Vector3(x, 2.64, -0.05), limestone)
		_box(gate, "PillarFrontFlute%d" % side, Vector3(0.13, 2.52, 0.08), Vector3(x, 2.62, 0.47), light_stone)
		_box(gate, "PillarCapital%d" % side, Vector3(1.34, 0.46, 1.26), Vector3(x, 4.48, 0.0), light_stone)
		_box(gate, "PillarCrown%d" % side, Vector3(1.2, 0.16, 1.34), Vector3(x, 4.79, 0.0), _bronze_material)
		_box(gate, "PillarRelief%d" % side, Vector3(0.72, 0.38, 0.11), Vector3(x, 1.42, 0.51), shadow_stone)
		_sphere(gate, "PillarGem%d" % side, 0.12, Vector3(x, 1.42, 0.61), _emissive_material(Color("#78c9bb"), 0.65))

	var arch_radius := 2.52
	var spring_y := 4.62
	var arch_rise := 2.2
	var arch_blocks := 15
	var keystone_index := int((arch_blocks - 1) / 2)
	for block_index: int in range(arch_blocks):
		var angle := PI * float(block_index) / float(arch_blocks - 1)
		var x := -arch_radius * cos(angle)
		var y := spring_y + arch_rise * sin(angle)
		var block_material := light_stone if block_index % 3 == 0 else limestone
		var voussoir := _box(
			gate,
			"ArchStone%02d" % block_index,
			Vector3(0.58, 0.72, 1.0),
			Vector3(x, y, 0.0),
			block_material
		)
		voussoir.rotation.z = atan2(arch_rise * cos(angle), arch_radius * sin(angle))
		if block_index == keystone_index:
			_box(gate, "KeystoneFace", Vector3(0.44, 0.78, 0.12), Vector3(0.0, y - 0.02, 0.57), _bronze_material, "", 0.0)

	var door := TideGateDoor.new()
	door.name = "Door"
	door.position = Vector3(0.0, 0.0, 0.48)
	gate.add_child(door)
	_build_gate_sigil(gate)
	_box(gate, "Threshold", Vector3(4.15, 0.16, 1.12), Vector3(0.0, -0.04, -0.12), light_stone, "inside")
	for side: int in range(2):
		var x := -2.12 if side == 0 else 2.12
		_box(gate, "GateFlankBlock%d" % side, Vector3(0.44, 1.05, 0.52), Vector3(x, 5.08, 0.0), limestone)


func _build_gate_sigil(gate: Node3D) -> void:
	var sigil := Node3D.new()
	sigil.name = "Sigil"
	sigil.position = Vector3(0.0, 2.58, 0.82)
	gate.add_child(sigil)
	var glow_material := _emissive_material(Color("#73ddcf"), 2.6)
	var torus := TorusMesh.new()
	torus.inner_radius = 0.39
	torus.outer_radius = 0.48
	torus.rings = 12
	torus.ring_segments = 40
	var outer_ring := MeshInstance3D.new()
	outer_ring.name = "OuterRing"
	outer_ring.mesh = torus
	outer_ring.material_override = glow_material
	outer_ring.rotation_degrees.x = 90.0
	sigil.add_child(outer_ring)
	var inner_ring := MeshInstance3D.new()
	inner_ring.name = "InnerRing"
	inner_ring.mesh = torus
	inner_ring.material_override = _emissive_material(Color("#d5d49b"), 1.3)
	inner_ring.scale = Vector3(0.64, 0.64, 0.64)
	inner_ring.rotation_degrees.x = 90.0
	sigil.add_child(inner_ring)
	_sphere(sigil, "CenterStone", 0.17, Vector3(0.0, 0.0, 0.17), _emissive_material(Color("#b2fff0"), 3.4))
	_box(sigil, "TopRay", Vector3(0.07, 0.3, 0.07), Vector3(0.0, 0.66, 0.0), glow_material)
	_box(sigil, "LeftRay", Vector3(0.3, 0.07, 0.07), Vector3(-0.66, 0.0, 0.0), glow_material)
	_box(sigil, "RightRay", Vector3(0.3, 0.07, 0.07), Vector3(0.66, 0.0, 0.0), glow_material)
	var sigil_light := OmniLight3D.new()
	sigil_light.name = "SigilGlow"
	sigil_light.position = Vector3(0.0, 0.0, 0.35)
	sigil_light.light_color = Color("#70d8ca")
	sigil_light.light_energy = 0.8
	sigil_light.omni_range = 3.5
	sigil.add_child(sigil_light)


func _build_enclosure() -> void:
	var warm_stone := _material(Color("#c5a77e"), 0.74, 0.02)
	var rib_stone := _material(Color("#957753"), 0.63, 0.04)
	var wall_shadow := _material(Color("#735f4d"), 0.83, 0.0)
	for row: int in range(24):
		var center_z := -33.4 - float(row)
		for column: int in range(8):
			var center_x := -3.5 + float(column)
			if row % 2 == 1:
				if column >= 7:
					continue
				center_x = -3.0 + float(column)
			_box(self, "SanctuaryFloor_%02d_%02d" % [row, column], Vector3(0.96, 0.25, 0.96), Vector3(center_x, -0.135, center_z), _inside_materials[_random.randi_range(0, _inside_materials.size() - 1)], "inside")
		if row % 2 == 1:
			_box(self, "SanctuaryFloorEdgeLeft_%02d" % row, Vector3(0.46, 0.25, 0.96), Vector3(-3.75, -0.135, center_z), _inside_materials[_random.randi_range(0, _inside_materials.size() - 1)], "inside")
			_box(self, "SanctuaryFloorEdgeRight_%02d" % row, Vector3(0.46, 0.25, 0.96), Vector3(3.75, -0.135, center_z), _inside_materials[_random.randi_range(0, _inside_materials.size() - 1)], "inside")

	var wall_center_z := -45.0
	for side: int in range(2):
		var sign_x := -1.0 if side == 0 else 1.0
		_box(self, "SanctuaryWall%d" % side, Vector3(0.7, 3.82, 24.0), Vector3(sign_x * 4.17, 1.78, wall_center_z), warm_stone, "inside")
		for pillar: int in range(4):
			var z := -36.8 - float(pillar) * 5.7
			var x := sign_x * 3.82
			_box(self, "EngagedColumn_%d_%d" % [side, pillar], Vector3(0.38, 4.02, 0.62), Vector3(x, 1.89, z), rib_stone, "inside")
			_box(self, "ColumnCapital_%d_%d" % [side, pillar], Vector3(0.58, 0.24, 0.82), Vector3(x, 3.92, z), warm_stone, "inside")

	var arch_segments := 28
	var half_width := 4.5
	var spring_y := 3.62
	var rise := 2.28
	var start_x := -half_width
	var start_y := spring_y
	for segment: int in range(arch_segments):
		var end_x := -half_width + 2.0 * half_width * float(segment + 1) / float(arch_segments)
		var end_y := spring_y + rise * sqrt(maxf(0.0, 1.0 - pow(end_x / half_width, 2.0)))
		var segment_length := Vector2(end_x - start_x, end_y - start_y).length() + 0.04
		var panel := _box(self, "VaultPanel%02d" % segment, Vector3(segment_length, 0.22, 24.6), Vector3((start_x + end_x) * 0.5, (start_y + end_y) * 0.5, -45.0), warm_stone if segment % 4 != 0 else rib_stone, "inside")
		panel.rotation.z = atan2(end_y - start_y, end_x - start_x)
		start_x = end_x
		start_y = end_y

	for rib_index: int in range(5):
		var rib_z := -34.6 - float(rib_index) * 5.0
		for block_index: int in range(13):
			var angle := PI * float(block_index) / 12.0
			var x := -4.5 * cos(angle)
			var y := spring_y + rise * sin(angle)
			var stone := _box(self, "VaultRib_%d_%02d" % [rib_index, block_index], Vector3(0.78, 0.3, 0.52), Vector3(x, y, rib_z), rib_stone if block_index % 3 == 0 else warm_stone, "inside")
			stone.rotation.z = angle

	_box(self, "SanctuaryEndWall", Vector3(9.0, 6.1, 0.7), Vector3(0.0, 2.8, -57.15), warm_stone, "inside")
	_box(self, "EndNiche", Vector3(2.15, 3.25, 0.24), Vector3(0.0, 2.4, -56.76), wall_shadow, "inside")
	var altar_ring := TorusMesh.new()
	altar_ring.inner_radius = 0.62
	altar_ring.outer_radius = 0.75
	altar_ring.rings = 12
	altar_ring.ring_segments = 36
	var sun_mark := MeshInstance3D.new()
	sun_mark.name = "SanctuarySunMark"
	sun_mark.mesh = altar_ring
	sun_mark.material_override = _emissive_material(Color("#e6ad67"), 1.35)
	sun_mark.position = Vector3(0.0, 2.85, -56.56)
	sun_mark.rotation_degrees.x = 90.0
	add_child(sun_mark)
	_sphere(self, "SanctuaryHeart", 0.3, Vector3(0.0, 2.85, -56.51), _emissive_material(Color("#ffc17b"), 2.0))

	for lamp_index: int in range(6):
		var side := -1.0 if lamp_index % 2 == 0 else 1.0
		var row := lamp_index / 2
		var z := -37.2 - float(row) * 6.8
		var x := side * 3.72
		_box(self, "SconceBracket%d" % lamp_index, Vector3(0.34, 0.18, 0.42), Vector3(x, 3.02, z), rib_stone, "inside")
		_sphere(self, "SconceLamp%d" % lamp_index, 0.18, Vector3(x - side * 0.18, 3.13, z), _lamp_material)
		var point_light := OmniLight3D.new()
		point_light.name = "SanctuaryLight%d" % lamp_index
		point_light.position = Vector3(x - side * 0.32, 3.1, z)
		point_light.light_color = Color("#ffbd75")
		point_light.light_energy = 1.55
		point_light.omni_range = 7.5
		add_child(point_light)


func _build_bollards_and_rocks() -> void:
	for row: int in range(6):
		var z := 1.0 - float(row) * 6.0
		for side: int in range(2):
			var x := -2.75 if side == 0 else 2.75
			_cylinder(self, "Bollard_%d_%d" % [row, side], 0.23, 0.83, Vector3(x, 0.415, z), _bollard_material, 0.16)
			_cylinder(self, "BollardBase_%d_%d" % [row, side], 0.31, 0.16, Vector3(x, 0.08, z), _bronze_material)
			_cylinder(self, "BollardBand_%d_%d" % [row, side], 0.25, 0.095, Vector3(x, 0.61, z), _bronze_material)
			_sphere(self, "BollardCap_%d_%d" % [row, side], 0.19, Vector3(x, 0.87, z), _bollard_material)
			_sphere(self, "BollardLamp_%d_%d" % [row, side], 0.075, Vector3(x, 0.91, z), _lamp_material)

	for index: int in range(18):
		var side := -1.0 if index % 2 == 0 else 1.0
		var z := 3.0 - float(index) * 2.1
		var x := side * _random.randf_range(3.2, 5.2)
		var scale := Vector3(_random.randf_range(0.65, 1.45), _random.randf_range(0.42, 0.9), _random.randf_range(0.6, 1.35))
		var rock := _sphere(self, "TideRock%d" % index, 0.6, Vector3(x, -0.08, z), _material(Color("#465d5d") if index % 2 == 0 else Color("#536563"), 0.86, 0.01), scale)
		rock.rotation = Vector3(_random.randf_range(-0.15, 0.15), _random.randf_range(-0.7, 0.7), _random.randf_range(-0.1, 0.1))
		if index % 2 == 0:
			_sphere(self, "MossPatch%d" % index, 0.28, Vector3(x - 0.06, 0.22, z + 0.04), _moss_material, Vector3(1.55, 0.28, 0.8))


func _build_gulls() -> void:
	var perches: Array[Vector3] = [
		Vector3(-2.75, 0.98, -5.0),
		Vector3(2.75, 0.98, -17.0),
		Vector3(-2.75, 0.98, -29.0)
	]
	for index: int in range(perches.size()):
		var perch := Marker3D.new()
		perch.name = "GullPerch%d" % (index + 1)
		perch.position = perches[index]
		add_child(perch)
		_sphere(perch, "GullBody", 0.16, Vector3(0.0, 0.12, 0.0), _gull_material, Vector3(1.45, 0.72, 0.72))
		_sphere(perch, "GullHead", 0.1, Vector3(0.14, 0.23, -0.015), _gull_material)
		var dark_wing := _material(Color("#536b68"), 0.78, 0.0)
		var left_wing := _box(perch, "GullLeftWing", Vector3(0.34, 0.055, 0.14), Vector3(-0.13, 0.18, -0.005), dark_wing)
		left_wing.rotation.z = -0.18
		var right_wing := _box(perch, "GullRightWing", Vector3(0.34, 0.055, 0.14), Vector3(0.13, 0.18, -0.005), dark_wing)
		right_wing.rotation.z = 0.18
		_cylinder(perch, "GullBeak", 0.045, 0.11, Vector3(0.25, 0.2, 0.0), _bronze_material, 0.0).rotation.z = -PI * 0.5


func _build_markers() -> void:
	var spawn := Marker3D.new()
	spawn.name = "Spawn"
	spawn.position = Vector3(0.0, 0.1, 2.0)
	add_child(spawn)
	var boundary := Marker3D.new()
	boundary.name = "SurfaceBoundary"
	boundary.position = Vector3(0.0, 0.0, STONE_END_Z)
	add_child(boundary)
	_add_trigger("GateApproach", Vector3(0.0, 0.0, -26.0), 3.0)
	_add_trigger("GateInteract", Vector3(0.0, 0.0, -30.2), 1.85)
	_add_trigger("Inside", Vector3(0.0, 0.0, -37.0), 3.5)


func _add_trigger(node_name: String, position: Vector3, radius: float) -> void:
	var area := Area3D.new()
	area.name = node_name
	area.position = position
	area.collision_layer = 0
	area.collision_mask = 1
	var shape := SphereShape3D.new()
	shape.radius = radius
	var collision := CollisionShape3D.new()
	collision.name = "CollisionShape3D"
	collision.shape = shape
	area.add_child(collision)
	add_child(area)


func _build_camera() -> void:
	var camera := Camera3D.new()
	camera.name = "CaptureCamera"
	camera.fov = 59.0
	camera.near = 0.08
	camera.far = 180.0
	camera.position = Vector3(0.0, 2.85, 4.2)
	add_child(camera)
	camera.look_at(Vector3(0.0, 0.15, -28.0), Vector3.UP)
	camera.current = true


func _box(parent: Node3D, node_name: String, size: Vector3, position: Vector3, material: Material, group: String = "", rotation_z: float = 0.0) -> MeshInstance3D:
	var box_mesh := BoxMesh.new()
	box_mesh.size = size
	var instance := MeshInstance3D.new()
	instance.name = node_name
	instance.mesh = box_mesh
	instance.material_override = material
	instance.position = position
	instance.rotation.z = rotation_z
	if not group.is_empty():
		instance.add_to_group(group)
	parent.add_child(instance)
	return instance


func _sphere(parent: Node3D, node_name: String, radius: float, position: Vector3, material: Material, scale: Vector3 = Vector3.ONE) -> MeshInstance3D:
	var sphere_mesh := SphereMesh.new()
	sphere_mesh.radius = radius
	sphere_mesh.height = radius * 2.0
	sphere_mesh.radial_segments = 16
	sphere_mesh.rings = 8
	var instance := MeshInstance3D.new()
	instance.name = node_name
	instance.mesh = sphere_mesh
	instance.material_override = material
	instance.position = position
	instance.scale = scale
	parent.add_child(instance)
	return instance


func _cylinder(parent: Node3D, node_name: String, radius: float, height: float, position: Vector3, material: Material, top_radius: float = -1.0) -> MeshInstance3D:
	var cylinder_mesh := CylinderMesh.new()
	cylinder_mesh.bottom_radius = radius
	cylinder_mesh.top_radius = radius if top_radius < 0.0 else top_radius
	cylinder_mesh.height = height
	cylinder_mesh.radial_segments = 16
	var instance := MeshInstance3D.new()
	instance.name = node_name
	instance.mesh = cylinder_mesh
	instance.material_override = material
	instance.position = position
	parent.add_child(instance)
	return instance


func _material(color: Color, roughness: float, metallic: float) -> StandardMaterial3D:
	var material := StandardMaterial3D.new()
	material.albedo_color = color
	material.roughness = roughness
	material.metallic = metallic
	return material


func _emissive_material(color: Color, energy: float) -> StandardMaterial3D:
	var material := StandardMaterial3D.new()
	material.albedo_color = color
	material.emission_enabled = true
	material.emission = color
	material.emission_energy_multiplier = energy
	material.roughness = 0.28
	return material
