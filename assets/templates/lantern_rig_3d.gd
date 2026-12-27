class_name LanternRig3D
extends Node3D
## Studio-grade 3D player lantern rig for Godot 4.3+ Forward+:
## - Shadowed SpotLight3D with procedural frosted-lens light_projector cookie (no sterile hard circle)
## - Soft non-shadow OmniLight3D proximity fill for hands, pickaxe, and immediate footing
## - Kelvin-inspired color temperature curve (2800K warm -> 2100K amber -> 1600K ember)
## - Volumetric fog beam energy + smooth distance_fade LOD for a project-defined co-op crew

@export_group("Beam (SpotLight3D)")
@export var max_spot_energy: float = 3.6
@export var max_spot_range: float = 20.0
@export var min_spot_range: float = 6.0
@export var spot_angle_deg: float = 48.0
@export var volumetric_beam_energy: float = 1.35
@export var use_lens_projector: bool = true

@export_group("Proximity Fill (OmniLight3D)")
@export var max_fill_energy: float = 0.68
@export var max_fill_range: float = 4.4

@export_group("Kelvin Color Curve")
@export var full_color: Color = Color(1.0, 0.87, 0.68)      # ~2800K warm carbide/oil lantern
@export var low_color: Color = Color(1.0, 0.58, 0.22)       # ~2000K low wick amber
@export var critical_color: Color = Color(1.0, 0.28, 0.08)  # ~1500K dying ember

@export_group("Low-Fuel Flicker & Co-op LOD")
@export var low_fuel_threshold: float = 0.22
@export var critical_threshold: float = 0.08
@export var is_local_player: bool = true

var spot_light: SpotLight3D
var fill_light: OmniLight3D

var _fuel_ratio: float = 1.0
var _time: float = 0.0
var _is_remote_shadow_allowed: bool = true

static var _cached_projector: ImageTexture


func _ready() -> void:
	_ensure_lights()
	_apply_lighting(1.0)


func _process(delta: float) -> void:
	_time += delta
	var flicker: float = _compute_flicker()
	_apply_lighting(flicker)


func set_fuel_ratio(ratio: float) -> void:
	_fuel_ratio = clampf(ratio, 0.0, 1.0)


func set_shadow_budget_enabled(allowed: bool) -> void:
	## Toggle shadow casting dynamically on distant teammates (>18m) to meet the project's selected frame-rate target.
	_is_remote_shadow_allowed = allowed
	if spot_light != null:
		spot_light.shadow_enabled = allowed


func _ensure_lights() -> void:
	spot_light = get_node_or_null("LanternSpot") as SpotLight3D
	if spot_light == null:
		spot_light = SpotLight3D.new()
		spot_light.name = "LanternSpot"
		add_child(spot_light)

	spot_light.spot_angle = spot_angle_deg
	spot_light.spot_angle_attenuation = 1.45
	spot_light.spot_attenuation = 1.55
	spot_light.shadow_enabled = _is_remote_shadow_allowed
	spot_light.shadow_bias = 0.035
	spot_light.shadow_normal_bias = 1.25
	spot_light.shadow_blur = 1.5
	spot_light.light_specular = 0.38
	spot_light.light_volumetric_fog_energy = volumetric_beam_energy

	if use_lens_projector:
		spot_light.light_projector = _get_or_build_lens_projector()

	# Smooth distance fade for remote teammates so lights never pop abruptly.
	if not is_local_player:
		spot_light.distance_fade_enabled = true
		spot_light.distance_fade_begin = 24.0
		spot_light.distance_fade_shadow = 16.0
		spot_light.distance_fade_length = 8.0

	fill_light = get_node_or_null("LanternFill") as OmniLight3D
	if fill_light == null:
		fill_light = OmniLight3D.new()
		fill_light.name = "LanternFill"
		add_child(fill_light)

	fill_light.shadow_enabled = false
	fill_light.omni_attenuation = 1.9
	fill_light.light_specular = 0.18
	fill_light.light_volumetric_fog_energy = 0.45
	if not is_local_player:
		fill_light.distance_fade_enabled = true
		fill_light.distance_fade_begin = 18.0
		fill_light.distance_fade_length = 6.0


static func _get_or_build_lens_projector() -> ImageTexture:
	## Procedural 128x128 frosted glass lantern cookie: bright hot core, soft glass ring, subtle cage vignetting.
	if _cached_projector != null:
		return _cached_projector
	const SIZE: int = 128
	var img := Image.create(SIZE, SIZE, false, Image.FORMAT_RGB8)
	var half: float = float(SIZE) * 0.5
	for y in range(SIZE):
		for x in range(SIZE):
			var nx: float = (float(x) + 0.5 - half) / half
			var ny: float = (float(y) + 0.5 - half) / half
			var r: float = sqrt(nx * nx + ny * ny)
			var angle: float = atan2(ny, nx)
			# Smooth optical falloff + subtle glass ring + very soft 4-bar lantern cage hint
			var core: float = clampf(1.0 - smoothstep(0.08, 0.96, r), 0.0, 1.0)
			var glass_ring: float = 0.08 * exp(-pow((r - 0.58) / 0.09, 2.0))
			var cage_hint: float = 1.0 - 0.07 * pow(absf(cos(angle * 2.0)), 14.0) * smoothstep(0.35, 0.85, r)
			var val: float = clampf((core + glass_ring) * cage_hint, 0.0, 1.0)
			img.set_pixel(x, y, Color(val, val * 0.98, val * 0.94))
	_cached_projector = ImageTexture.create_from_image(img)
	return _cached_projector


func _compute_flicker() -> float:
	if _fuel_ratio <= 0.001:
		return 0.0
	if _fuel_ratio > low_fuel_threshold:
		# Subtle organic flame breathing even at full fuel
		return 0.975 + 0.025 * sin(_time * 3.4 + 0.4 * sin(_time * 7.1))

	var urgency: float = clampf((low_fuel_threshold - _fuel_ratio) / maxf(low_fuel_threshold, 0.01), 0.0, 1.0)
	var wave: float = sin(_time * 13.5) * sin(_time * 5.3) + 0.45 * sin(_time * 31.0)
	var dip: float = clampf(0.5 + 0.5 * wave, 0.0, 1.0)
	var min_floor: float = lerpf(0.70, 0.20, urgency)
	return lerpf(min_floor, 1.0, dip)


func _apply_lighting(flicker: float) -> void:
	if spot_light == null or fill_light == null:
		return

	if _fuel_ratio <= 0.001:
		spot_light.light_energy = 0.0
		fill_light.light_energy = 0.04
		fill_light.omni_range = 1.6
		fill_light.light_color = critical_color
		return

	var color: Color
	if _fuel_ratio > low_fuel_threshold:
		var t_high: float = (_fuel_ratio - low_fuel_threshold) / maxf(1.0 - low_fuel_threshold, 0.01)
		color = low_color.lerp(full_color, clampf(t_high, 0.0, 1.0))
	else:
		var t_low: float = (_fuel_ratio - critical_threshold) / maxf(low_fuel_threshold - critical_threshold, 0.01)
		color = critical_color.lerp(low_color, clampf(t_low, 0.0, 1.0))

	var strength: float = lerpf(0.28, 1.0, pow(_fuel_ratio, 0.55)) * flicker
	spot_light.light_color = color
	spot_light.light_energy = max_spot_energy * strength
	spot_light.spot_range = lerpf(min_spot_range, max_spot_range, pow(_fuel_ratio, 0.45))

	fill_light.light_color = color
	fill_light.light_energy = max_fill_energy * strength
	fill_light.omni_range = lerpf(2.2, max_fill_range, _fuel_ratio)
