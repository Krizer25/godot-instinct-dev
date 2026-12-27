class_name PracticalLightFixture
extends Node3D
## Studio-grade world light fixture (mine cage lamp, lift beacon, yard floodlight).
## Syncs an emissive bulb mesh with the OmniLight3D and enforces smooth distance_fade LODs.

@export var light_color: Color = Color(1.0, 0.80, 0.48) # ~2500K warm industrial tungsten
@export var base_energy: float = 2.4
@export var light_range: float = 11.0
@export var cast_shadows: bool = false
@export var fade_begin: float = 22.0
@export var fade_shadow: float = 14.0
@export var fade_length: float = 8.0
@export var subtle_hum_flicker: bool = true
@export var bulb_mesh: MeshInstance3D

var omni_light: OmniLight3D
var _bulb_mat: StandardMaterial3D
var _time: float = 0.0
var _phase: float = 0.0


func _ready() -> void:
	_phase = fmod(absf(global_position.x * 1.7 + global_position.z * 2.3), TAU)
	_setup_light()
	_setup_bulb_material()


func _process(delta: float) -> void:
	if not subtle_hum_flicker or omni_light == null:
		return
	_time += delta
	var pulse: float = 0.96 + 0.04 * sin(_time * 4.5 + _phase)
	omni_light.light_energy = base_energy * pulse
	if _bulb_mat != null:
		_bulb_mat.emission_energy_multiplier = 2.6 * pulse


func _setup_light() -> void:
	omni_light = get_node_or_null("FixtureLight") as OmniLight3D
	if omni_light == null:
		omni_light = OmniLight3D.new()
		omni_light.name = "FixtureLight"
		add_child(omni_light)

	omni_light.light_color = light_color
	omni_light.light_energy = base_energy
	omni_light.omni_range = light_range
	omni_light.omni_attenuation = 1.65
	omni_light.shadow_enabled = cast_shadows
	if cast_shadows:
		omni_light.shadow_bias = 0.04
		omni_light.shadow_normal_bias = 1.25
		omni_light.shadow_blur = 1.4
	omni_light.light_volumetric_fog_energy = 1.1

	# Distance fade prevents pop-in and keeps shadow/shading costs bounded in large mines.
	omni_light.distance_fade_enabled = true
	omni_light.distance_fade_begin = fade_begin
	omni_light.distance_fade_shadow = fade_shadow
	omni_light.distance_fade_length = fade_length


func _setup_bulb_material() -> void:
	if bulb_mesh == null:
		return
	_bulb_mat = StandardMaterial3D.new()
	_bulb_mat.albedo_color = light_color
	_bulb_mat.emission_enabled = true
	_bulb_mat.emission = light_color
	_bulb_mat.emission_energy_multiplier = 2.6
	_bulb_mat.roughness = 0.25
	bulb_mesh.material_override = _bulb_mat
