extends SceneTree
## Text report probe: describe a running scene as JSON, so a box with no GPU can still verify it.
##
## A screenshot gate needs pixels, and a machine without a framebuffer has none. The
## layout, the node paths, the camera and the light count are all readable without one.
## This probe prints that as one JSON object; scripts/godot_text_verify.py turns it into
## pass/fail assertions. Nothing here renders, so it runs under --headless.
##
## Usage:
##   godot --headless --path <project> -s res://.instinct_text_probe.gd \
##       -- --scene=res://scenes/main.tscn --out=/tmp/text_report.json
##
## --scene defaults to application/run/main_scene. --out defaults to stdout with a
## "REPORT " prefix, which is what the verifier reads when it runs the probe itself.

var _scene_path: String = ""
var _out_path: String = ""
var _frames: int = 0
var _root_node: Node = null


func _initialize() -> void:
	for arg in OS.get_cmdline_user_args():
		if arg.begins_with("--scene="):
			_scene_path = arg.trim_prefix("--scene=")
		elif arg.begins_with("--out="):
			_out_path = arg.trim_prefix("--out=")
	if _scene_path.is_empty():
		_scene_path = str(ProjectSettings.get_setting("application/run/main_scene", ""))
	var packed: PackedScene = load(_scene_path)
	if packed == null:
		_write({"scene": _scene_path, "error": "scene did not load", "nodes": []})
		quit(1)
		return
	_root_node = packed.instantiate()
	get_root().add_child(_root_node)


func _process(_delta: float) -> bool:
	if _root_node == null:
		return true
	_frames += 1
	if _frames < 3:
		# Two frames for layout and container sizing; the third reads the settled tree.
		return false
	_write(_collect())
	return true


func _collect() -> Dictionary:
	var nodes: Array = []
	var cameras: Array = []
	var lights_3d: int = 0
	var meshes: int = 0
	var has_world_environment: bool = false
	var player: Dictionary = {}
	var ground: Dictionary = {}
	var viewport_size: Vector2 = get_root().size
	_walk(_root_node, nodes, cameras, viewport_size)
	for node in _all_nodes(_root_node):
		if node is Light3D:
			lights_3d += 1
		elif node is MeshInstance3D:
			meshes += 1
		elif node is WorldEnvironment:
			has_world_environment = true
		if player.is_empty() and node is CharacterBody3D:
			player = {"path": str(node.get_path()), "position": _vec(node.global_position)}
			if node is Node3D and node.is_in_group("player"):
				player["in_group_player"] = true
		if ground.is_empty() and node is Node3D:
			var lower: String = str(node.name).to_lower()
			if lower.contains("ground") or lower.contains("floor") or lower.contains("terrain"):
				ground = {"path": str(node.get_path()), "y": (node as Node3D).global_position.y}
	var current_camera: Dictionary = {}
	for camera in cameras:
		if camera.get("current", false):
			current_camera = camera
			break
	if not current_camera.is_empty() and not player.is_empty():
		player["in_frustum"] = _in_frustum(current_camera["path"], player["position"])
	return {
		"scene": _scene_path,
		"engine": Engine.get_version_info().get("string", "unknown"),
		"viewport": [_vec(viewport_size)[0], _vec(viewport_size)[1]],
		"has_world_environment": has_world_environment,
		"nodes": nodes,
		"cameras": cameras,
		"current_camera": current_camera.get("path", ""),
		"lights_3d": lights_3d,
		"meshes_3d": meshes,
		"player": player,
		"ground": ground,
	}


func _all_nodes(root: Node) -> Array:
	var out: Array = [root]
	for child in root.get_children():
		out.append_array(_all_nodes(child))
	return out


func _walk(node: Node, nodes: Array, cameras: Array, viewport_size: Vector2) -> void:
	var entry: Dictionary = {
		"path": str(node.get_path()),
		"class": node.get_class(),
		"name": str(node.name),
	}
	if node is CanvasItem:
		entry["visible"] = (node as CanvasItem).is_visible_in_tree()
	if node is Control:
		var control: Control = node
		var rect: Rect2 = control.get_global_rect()
		entry["rect"] = [rect.position.x, rect.position.y, rect.size.x, rect.size.y]
		entry["mouse_filter"] = control.mouse_filter
		entry["in_viewport"] = rect.intersects(Rect2(Vector2.ZERO, viewport_size))
		if control is Label:
			entry["text"] = (control as Label).text
		elif control is Button:
			entry["text"] = (control as Button).text
		elif control is LineEdit:
			entry["text"] = (control as LineEdit).text
	if node is Camera3D:
		var camera: Camera3D = node
		cameras.append({
			"path": str(node.get_path()),
			"position": _vec(camera.global_position),
			"fov": camera.fov,
			"current": camera.current,
		})
	nodes.append(entry)
	for child in node.get_children():
		_walk(child, nodes, cameras, viewport_size)


func _in_frustum(camera_path: String, position: Array) -> bool:
	var camera := get_root().get_node_or_null(camera_path) as Camera3D
	if camera == null:
		return false
	return camera.is_position_in_frustum(Vector3(position[0], position[1], position[2]))


func _vec(value) -> Array:
	return [value.x, value.y, value.z] if value is Vector3 else [value.x, value.y]


func _write(report: Dictionary) -> void:
	var text: String = JSON.stringify(report, "  ")
	if _out_path.is_empty():
		print("REPORT " + JSON.stringify(report))
		return
	var file: FileAccess = FileAccess.open(_out_path, FileAccess.WRITE)
	if file == null:
		print("REPORT " + JSON.stringify(report))
		return
	file.store_string(text)
	file.close()
