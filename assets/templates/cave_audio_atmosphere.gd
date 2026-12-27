class_name CaveAudioAtmosphere
extends Node
## Bus-routed cave acoustics for Godot 4.3.
## - CaveReverb bus: AudioEffectReverb whose room size, damping, wet and dry follow chamber size and depth.
## - CaveDrone bus: three looping depth-band drone players, crossfaded by depth, behind a low-pass filter.
## - Occlusion: one physics ray from the active camera to drone_anchor. Blocked lowers the drone low-pass.
##
## Wiring: add as a child of the scene root (or an autoload). Assign drone_bands with 3 looping streams
## (shallow layers 1-4, mid 5-8, deep 9-11). Null entries are skipped without error. Loop the stream
## resources themselves (import as looping). Route cave-facing SFX to the reverb bus, for example
## AudioPool3D.bus_name = &"CaveReverb" set before that pool enters the tree. Defining the buses in
## default_bus_layout.tres is cleaner; the runtime path below only adds what is missing and is idempotent.
## Call set_chamber(size_m, depth_layer) on chamber or layer change, never per frame.
## Expects: a current Camera3D (get_viewport().get_camera_3d()) and occluder_mask set to the rock layer.
## Missing camera or anchor means "not occluded" (open filter), never an error.
## Public: set_chamber(size_m, depth_layer), set_emitter_occlusion(player, blocked), reset_audio_state().

const BUS_REVERB: StringName = &"CaveReverb"
const BUS_DRONE: StringName = &"CaveDrone"
const DRONE_FLOOR_DB: float = -60.0
const DRONE_BAND_COUNT: int = 3
const BAND_MID_FIRST_LAYER: int = 5
const BAND_DEEP_FIRST_LAYER: int = 9
const MIN_CHAMBER_M: float = 2.0
const MAX_CHAMBER_M: float = 80.0
const MIN_LAYER: int = 1
const MAX_LAYER: int = 11
const SETTLE_EPS: float = 0.001
const VOLUME_EPS_DB: float = 0.05
const CUTOFF_EPS_HZ: float = 1.0

@export_group("Reverb")
@export var room_small: float = 0.12
@export var room_large: float = 0.92
@export var damping_shallow: float = 0.35
@export var damping_deep: float = 0.80
@export var wet_shallow: float = 0.16
@export var wet_deep: float = 0.30
@export var dry_shallow: float = 1.0
@export var dry_deep: float = 0.82
@export var default_chamber_m: float = 12.0
@export var smoothing_rate: float = 2.5

@export_group("Drone Bands")
@export var drone_bands: Array[AudioStream] = []
@export var drone_active_db: float = -12.0
@export var drone_fade_rate: float = 1.5

@export_group("Occlusion")
@export var drone_anchor: NodePath
@export var occluder_mask: int = 1
@export var open_cutoff_hz: float = 16000.0
@export var muffled_cutoff_hz: float = 900.0
@export var occlusion_rate: float = 4.0
@export var emitter_open_cutoff_hz: float = 5000.0
@export var emitter_muffled_cutoff_hz: float = 1200.0

var _reverb_bus: int = -1
var _drone_bus: int = -1
var _reverb: AudioEffectReverb
var _lowpass: AudioEffectLowPassFilter
var _anchor: Node3D
var _ray: PhysicsRayQueryParameters3D

var _target_room: float = 0.0
var _target_damping: float = 0.0
var _target_wet: float = 0.0
var _target_dry: float = 1.0
var _cur_room: float = 0.0
var _cur_damping: float = 0.0
var _cur_wet: float = 0.0
var _cur_dry: float = 1.0
var _reverb_settled: bool = true

var _drone_players: Array[AudioStreamPlayer] = []
var _active_band: int = 0
var _cur_cutoff: float = 16000.0


func _ready() -> void:
	_reverb_bus = _ensure_bus(BUS_REVERB)
	_drone_bus = _ensure_bus(BUS_DRONE)
	_reverb = _find_or_add_reverb(_reverb_bus)
	_lowpass = _find_or_add_lowpass(_drone_bus)
	if not drone_anchor.is_empty():
		_anchor = get_node_or_null(drone_anchor) as Node3D
	_ray = PhysicsRayQueryParameters3D.create(Vector3.ZERO, Vector3.ZERO, occluder_mask)
	_build_drone_players()
	_cur_cutoff = open_cutoff_hz
	if _lowpass != null:
		_lowpass.cutoff_hz = open_cutoff_hz
	set_chamber(default_chamber_m, MIN_LAYER)
	_snap_reverb()


func _process(delta: float) -> void:
	_update_reverb(delta)
	_update_drone_fade(delta)


func _physics_process(delta: float) -> void:
	if _lowpass == null or _ray == null:
		return
	var blocked: bool = false
	var cam: Camera3D = get_viewport().get_camera_3d()
	if cam != null and _anchor != null:
		blocked = _is_blocked(cam.global_position, _anchor.global_position)
	var goal: float = muffled_cutoff_hz if blocked else open_cutoff_hz
	var k: float = 1.0 - exp(-occlusion_rate * delta)
	_cur_cutoff = lerpf(_cur_cutoff, goal, k)
	if absf(_lowpass.cutoff_hz - _cur_cutoff) > CUTOFF_EPS_HZ:
		_lowpass.cutoff_hz = _cur_cutoff


func set_chamber(size_m: float, depth_layer: int) -> void:
	var size_clamped: float = clampf(size_m, MIN_CHAMBER_M, MAX_CHAMBER_M)
	var layer: int = clampi(depth_layer, MIN_LAYER, MAX_LAYER)
	var size_t: float = sqrt((size_clamped - MIN_CHAMBER_M) / (MAX_CHAMBER_M - MIN_CHAMBER_M))
	var depth_t: float = float(layer - MIN_LAYER) / float(MAX_LAYER - MIN_LAYER)
	_target_room = lerpf(room_small, room_large, size_t)
	_target_damping = lerpf(damping_shallow, damping_deep, depth_t)
	_target_wet = clampf(lerpf(wet_shallow, wet_deep, depth_t) + 0.06 * size_t, 0.0, 1.0)
	_target_dry = lerpf(dry_shallow, dry_deep, depth_t)
	_active_band = _band_for_layer(layer)
	_reverb_settled = false


func set_emitter_occlusion(player: AudioStreamPlayer3D, blocked: bool) -> void:
	if player == null:
		return
	player.attenuation_filter_cutoff_hz = emitter_muffled_cutoff_hz if blocked else emitter_open_cutoff_hz


func reset_audio_state() -> void:
	if _drone_bus != -1:
		AudioServer.set_bus_volume_db(_drone_bus, 0.0)
	if _lowpass != null:
		_lowpass.cutoff_hz = open_cutoff_hz
	_cur_cutoff = open_cutoff_hz
	for player in _drone_players:
		player.volume_db = DRONE_FLOOR_DB
	set_chamber(default_chamber_m, MIN_LAYER)
	_snap_reverb()


func _ensure_bus(bus_name: StringName) -> int:
	var idx: int = AudioServer.get_bus_index(bus_name)
	if idx != -1:
		return idx
	AudioServer.add_bus()
	idx = AudioServer.get_bus_count() - 1
	AudioServer.set_bus_name(idx, bus_name)
	AudioServer.set_bus_send(idx, &"Master")
	return idx


func _find_or_add_reverb(bus_idx: int) -> AudioEffectReverb:
	for i in range(AudioServer.get_bus_effect_count(bus_idx)):
		var fx: AudioEffect = AudioServer.get_bus_effect(bus_idx, i)
		if fx is AudioEffectReverb:
			return fx as AudioEffectReverb
	AudioServer.add_bus_effect(bus_idx, AudioEffectReverb.new())
	var last: int = AudioServer.get_bus_effect_count(bus_idx) - 1
	return AudioServer.get_bus_effect(bus_idx, last) as AudioEffectReverb


func _find_or_add_lowpass(bus_idx: int) -> AudioEffectLowPassFilter:
	for i in range(AudioServer.get_bus_effect_count(bus_idx)):
		var fx: AudioEffect = AudioServer.get_bus_effect(bus_idx, i)
		if fx is AudioEffectLowPassFilter:
			return fx as AudioEffectLowPassFilter
	AudioServer.add_bus_effect(bus_idx, AudioEffectLowPassFilter.new())
	var last: int = AudioServer.get_bus_effect_count(bus_idx) - 1
	return AudioServer.get_bus_effect(bus_idx, last) as AudioEffectLowPassFilter


func _build_drone_players() -> void:
	for band in range(DRONE_BAND_COUNT):
		var player: AudioStreamPlayer = AudioStreamPlayer.new()
		player.name = "Drone%d" % band
		player.bus = BUS_DRONE
		player.volume_db = DRONE_FLOOR_DB
		add_child(player)
		var stream: AudioStream = null
		if band < drone_bands.size():
			stream = drone_bands[band]
		if stream != null:
			player.stream = stream
			player.play()
		_drone_players.append(player)


func _band_for_layer(layer: int) -> int:
	if layer >= BAND_DEEP_FIRST_LAYER:
		return 2
	if layer >= BAND_MID_FIRST_LAYER:
		return 1
	return 0


func _update_reverb(delta: float) -> void:
	if _reverb == null or _reverb_settled:
		return
	var k: float = 1.0 - exp(-smoothing_rate * delta)
	_cur_room = lerpf(_cur_room, _target_room, k)
	_cur_damping = lerpf(_cur_damping, _target_damping, k)
	_cur_wet = lerpf(_cur_wet, _target_wet, k)
	_cur_dry = lerpf(_cur_dry, _target_dry, k)
	var gap: float = maxf(
		maxf(absf(_cur_room - _target_room), absf(_cur_damping - _target_damping)),
		maxf(absf(_cur_wet - _target_wet), absf(_cur_dry - _target_dry)))
	if gap < SETTLE_EPS:
		_snap_reverb()
		return
	_apply_reverb()


func _snap_reverb() -> void:
	_cur_room = _target_room
	_cur_damping = _target_damping
	_cur_wet = _target_wet
	_cur_dry = _target_dry
	_apply_reverb()
	_reverb_settled = true


func _apply_reverb() -> void:
	if _reverb == null:
		return
	_reverb.room_size = _cur_room
	_reverb.damping = _cur_damping
	_reverb.wet = _cur_wet
	_reverb.dry = _cur_dry


func _update_drone_fade(delta: float) -> void:
	var k: float = 1.0 - exp(-drone_fade_rate * delta)
	for band in range(_drone_players.size()):
		var player: AudioStreamPlayer = _drone_players[band]
		if player.stream == null:
			continue
		var target_db: float = drone_active_db if band == _active_band else DRONE_FLOOR_DB
		var diff: float = target_db - player.volume_db
		if absf(diff) < VOLUME_EPS_DB:
			if diff != 0.0:
				player.volume_db = target_db
			continue
		player.volume_db = player.volume_db + diff * k


func _is_blocked(from_pos: Vector3, to_pos: Vector3) -> bool:
	if from_pos.distance_squared_to(to_pos) < 0.0001:
		return false
	var space: PhysicsDirectSpaceState3D = get_viewport().get_world_3d().direct_space_state
	if space == null:
		return false
	_ray.from = from_pos
	_ray.to = to_pos
	_ray.collision_mask = occluder_mask
	var hit: Dictionary = space.intersect_ray(_ray)
	return not hit.is_empty()
