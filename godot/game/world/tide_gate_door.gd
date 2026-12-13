## Sliding two-leaf door that raises as a single, authored gate element.
extends Node3D
class_name TideGateDoor

const LEAF_COLOR := Color("#244a4b")
const EDGE_COLOR := Color("#b9854d")

@export var open_height: float = 4.8

var _closed_height: float


func _ready() -> void:
	_closed_height = position.y
	_build_leaves()


func open(t: float) -> void:
	position.y = _closed_height + open_height * clampf(t, 0.0, 1.0)


func _build_leaves() -> void:
	var panel_material := _material(LEAF_COLOR, 0.38, 0.2)
	var edge_material := _material(EDGE_COLOR, 0.3, 0.45)
	for side: int in 2:
		var side_sign := -1.0 if side == 0 else 1.0
		var leaf := Node3D.new()
		leaf.name = "LeftLeaf" if side == 0 else "RightLeaf"
		leaf.position = Vector3(side_sign * 0.88, 2.16, 0.0)
		add_child(leaf)
		_add_box(leaf, "Panel", Vector3(1.72, 4.24, 0.24), Vector3.ZERO, panel_material)
		_add_box(leaf, "TopRail", Vector3(1.78, 0.14, 0.32), Vector3(0.0, 1.92, 0.0), edge_material)
		_add_box(leaf, "BottomRail", Vector3(1.78, 0.14, 0.32), Vector3(0.0, -1.92, 0.0), edge_material)
		for stile: int in 4:
			var x := -0.67 + float(stile) * 0.44
			_add_box(leaf, "Rib%d" % stile, Vector3(0.075, 3.45, 0.09), Vector3(x, 0.0, 0.16), edge_material)
		for bolt: int in 3:
			var y := -1.36 + float(bolt) * 1.36
			_add_sphere(leaf, "Stud%d" % bolt, 0.07, Vector3(side_sign * 0.66, y, 0.19), edge_material)


func _add_box(parent: Node3D, node_name: String, size: Vector3, local_position: Vector3, material: Material) -> MeshInstance3D:
	var box := BoxMesh.new()
	box.size = size
	var instance := MeshInstance3D.new()
	instance.name = node_name
	instance.mesh = box
	instance.material_override = material
	instance.position = local_position
	parent.add_child(instance)
	return instance


func _add_sphere(parent: Node3D, node_name: String, radius: float, local_position: Vector3, material: Material) -> MeshInstance3D:
	var sphere := SphereMesh.new()
	sphere.radius = radius
	sphere.height = radius * 2.0
	sphere.radial_segments = 12
	sphere.rings = 6
	var instance := MeshInstance3D.new()
	instance.name = node_name
	instance.mesh = sphere
	instance.material_override = material
	instance.position = local_position
	parent.add_child(instance)
	return instance


func _material(color: Color, roughness: float, metallic: float) -> StandardMaterial3D:
	var material := StandardMaterial3D.new()
	material.albedo_color = color
	material.roughness = roughness
	material.metallic = metallic
	return material
