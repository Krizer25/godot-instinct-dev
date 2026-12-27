class_name CoopPingCallout
extends Node3D
## Host-validated 3D world-space pings for co-op: mark ore veins, rare pockets and lift shortcuts. No voice needed.
## Wiring: add one instance under the mining scene root, with the SAME node name on host and clients (Godot
## routes RPCs by node path). Local input calls request_ping(world_pos, kind). Clients send s_request_ping to the
## host, which validates it and broadcasts c_spawn_ping (call_local, so the host shows the marker too).
## Marker slots are created once in _ready and reused; the oldest slot is evicted when full.
## Security: ping RPC handlers are validated the same way any game-state RPC must be. Authority is checked,
## the sender is taken from get_remote_sender_id() (never from the payload), kind is range-checked, the position
## must be finite and inside cave bounds, and per-sender cooldown and cap are enforced.
## Expects: a multiplayer peer (or none, for single-player, which uses the direct call path). Cave bounds are
## exported here, set them to the mine's AABB. Shared lantern glow and diegetic cues live in other systems.
## Public: request_ping(world_pos, kind), clear_all() (reset_run hook).

const PING_KIND_ORE: int = 0
const PING_KIND_RARE: int = 1
const PING_KIND_LIFT: int = 2
const PING_KIND_COUNT: int = 3
const MSEC_PER_SECOND: int = 1000
const FADE_WINDOW_S: float = 2.5
const PULSE_RATE: float = 6.0
const PULSE_DEPTH: float = 0.08
const NEVER_PINGED_MSEC: int = -1000000

@export_group("Validation")
@export var cave_min: Vector3 = Vector3(-600.0, -600.0, -600.0)
@export var cave_max: Vector3 = Vector3(600.0, 600.0, 600.0)
@export var ping_cooldown_s: float = 1.5
@export var max_pings_per_peer: int = 4

@export_group("Markers")
@export var ping_lifetime_s: float = 25.0
@export var marker_capacity: int = 16
@export var marker_radius_m: float = 0.22
@export var kind_colors: Array[Color] = [
	Color(0.95, 0.68, 0.22),
	Color(0.55, 0.90, 1.00),
	Color(0.60, 1.00, 0.55),
]

var _next_ping_id: int = 0
var _last_ping_msec: Dictionary = {}
var _sphere: SphereMesh
var _kind_materials: Array[StandardMaterial3D] = []
var _markers: Array[MeshInstance3D] = []
var _marker_ids: PackedInt64Array = PackedInt64Array()
var _marker_senders: PackedInt64Array = PackedInt64Array()
var _marker_life: PackedFloat32Array = PackedFloat32Array()
var _marker_cursor: int = 0


func _ready() -> void:
	_sphere = SphereMesh.new()
	_sphere.radius = marker_radius_m
	_sphere.height = marker_radius_m * 2.0
	for kind in range(PING_KIND_COUNT):
		var col: Color = Color.WHITE
		if kind < kind_colors.size():
			col = kind_colors[kind]
		var mat: StandardMaterial3D = StandardMaterial3D.new()
		mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
		mat.albedo_color = col
		mat.emission_enabled = true
		mat.emission = col
		mat.emission_energy_multiplier = 1.6
		_kind_materials.append(mat)

	var capacity: int = maxi(marker_capacity, 0)
	_marker_ids.resize(capacity)
	_marker_senders.resize(capacity)
	_marker_life.resize(capacity)
	for _slot in range(capacity):
		var marker: MeshInstance3D = MeshInstance3D.new()
		marker.mesh = _sphere
		marker.visible = false
		add_child(marker)
		_markers.append(marker)


func _process(delta: float) -> void:
	for slot in range(_markers.size()):
		var life: float = _marker_life[slot]
		if life <= 0.0:
			continue
		life -= delta
		var marker: MeshInstance3D = _markers[slot]
		if life <= 0.0:
			_marker_life[slot] = 0.0
			marker.visible = false
			continue
		_marker_life[slot] = life
		var fade: float = clampf(life / FADE_WINDOW_S, 0.0, 1.0)
		var pulse: float = 1.0 + PULSE_DEPTH * sin(life * PULSE_RATE)
		marker.scale = Vector3.ONE * (fade * pulse)


func request_ping(world_pos: Vector3, kind: int) -> void:
	if multiplayer.is_server():
		s_request_ping(world_pos, kind)
	else:
		s_request_ping.rpc_id(1, world_pos, kind)


@rpc("any_peer", "reliable")
func s_request_ping(world_pos: Vector3, kind: int) -> void:
	if not multiplayer.is_server():
		return
	var sender_id: int = multiplayer.get_remote_sender_id()
	if sender_id == 0:
		sender_id = multiplayer.get_unique_id()

	if kind < 0 or kind >= PING_KIND_COUNT:
		return
	if not is_finite(world_pos.x) or not is_finite(world_pos.y) or not is_finite(world_pos.z):
		return
	if world_pos.x < cave_min.x or world_pos.y < cave_min.y or world_pos.z < cave_min.z:
		return
	if world_pos.x > cave_max.x or world_pos.y > cave_max.y or world_pos.z > cave_max.z:
		return

	var now: int = Time.get_ticks_msec()
	var last: int = int(_last_ping_msec.get(sender_id, NEVER_PINGED_MSEC))
	if now - last < int(ping_cooldown_s * MSEC_PER_SECOND):
		return
	if _active_count(sender_id) >= max_pings_per_peer:
		return

	_last_ping_msec[sender_id] = now
	_next_ping_id += 1
	c_spawn_ping.rpc(_next_ping_id, sender_id, world_pos, kind)


@rpc("authority", "call_local", "reliable")
func c_spawn_ping(ping_id: int, sender_id: int, world_pos: Vector3, kind: int) -> void:
	if kind < 0 or kind >= PING_KIND_COUNT:
		return
	if _markers.is_empty():
		return
	if _slot_for_id(ping_id) != -1:
		return

	var slot: int = _marker_cursor
	_marker_cursor = (slot + 1) % _markers.size()
	_marker_ids[slot] = ping_id
	_marker_senders[slot] = sender_id
	_marker_life[slot] = ping_lifetime_s

	var marker: MeshInstance3D = _markers[slot]
	marker.material_override = _kind_materials[kind]
	marker.global_position = world_pos
	marker.scale = Vector3.ONE
	marker.visible = true


func clear_all() -> void:
	_last_ping_msec.clear()
	_marker_cursor = 0
	for slot in range(_markers.size()):
		_marker_life[slot] = 0.0
		_marker_ids[slot] = 0
		_marker_senders[slot] = 0
		_markers[slot].visible = false
	if multiplayer.is_server():
		_next_ping_id = 0


func _slot_for_id(ping_id: int) -> int:
	for slot in range(_marker_ids.size()):
		if _marker_life[slot] > 0.0 and _marker_ids[slot] == ping_id:
			return slot
	return -1


func _active_count(sender_id: int) -> int:
	var count: int = 0
	for slot in range(_marker_senders.size()):
		if _marker_life[slot] > 0.0 and _marker_senders[slot] == sender_id:
			count += 1
	return count
