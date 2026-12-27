class_name CaveAtmosphereController
extends Node
## Professional Godot 4.3+ Forward+ WorldEnvironment controller:
## - Filmic tonemapper: AgX on Godot 4.4+, ACES Filmic fallback on 4.3 (no harsh orange->yellow shift)
## - Warm-key vs. cool-shadow ambient contrast (never muddy gray)
## - SSIL colored light bounce + SSAO crevice grounding + HDR ore bloom
## - Scalable graphics quality presets (LOW / MEDIUM / HIGH / ULTRA)

enum QualityTier { LOW, MEDIUM, HIGH, ULTRA }

@export var world_environment: WorldEnvironment
@export var quality_tier: QualityTier = QualityTier.HIGH
@export var base_exposure: float = 1.02

const DEPTH_PALETTES: Array[Dictionary] = [
	# Layer 0: Surface Yard (cool dusk sky bounce contrasting warm yard lamps)
	{
		"ambient": Color(0.26, 0.34, 0.48),
		"ambient_energy": 0.40,
		"fog_color": Color(0.14, 0.19, 0.26),
		"fog_density": 0.008,
		"vol_density": 0.010,
	},
	# Shallow depth band: cool slate shadows vs. warm lanterns
	{
		"ambient": Color(0.10, 0.13, 0.18),
		"ambient_energy": 0.13,
		"fog_color": Color(0.055, 0.068, 0.088),
		"fog_density": 0.015,
		"vol_density": 0.020,
	},
	# Mid-depth band: damp mineral teal-blue shadow floor
	{
		"ambient": Color(0.07, 0.13, 0.17),
		"ambient_energy": 0.10,
		"fog_color": Color(0.032, 0.058, 0.075),
		"fog_density": 0.021,
		"vol_density": 0.026,
	},
	# Deep depth band: deep indigo shadow floor
	{
		"ambient": Color(0.06, 0.075, 0.14),
		"ambient_energy": 0.075,
		"fog_color": Color(0.025, 0.032, 0.062),
		"fog_density": 0.027,
		"vol_density": 0.032,
	},
	# Layer 10: Heart Core (warm geothermal ember undercurrent)
	{
		"ambient": Color(0.15, 0.07, 0.055),
		"ambient_energy": 0.095,
		"fog_color": Color(0.065, 0.024, 0.018),
		"fog_density": 0.024,
		"vol_density": 0.028,
	},
]

var _current_layer: int = 0


func _ready() -> void:
	if world_environment == null:
		world_environment = get_node_or_null("WorldEnvironment") as WorldEnvironment
	if world_environment != null and world_environment.environment == null:
		world_environment.environment = Environment.new()
	apply_quality_tier(quality_tier)
	apply_layer_mood(_current_layer)


## Godot 4.3 has no AgX enum member, and a parse-time Environment.TONE_MAPPER_AGX reference
## breaks the whole script there. Look the constant up at runtime instead: AgX on 4.4+, ACES on 4.3.
static func pick_tonemapper() -> int:
	if ClassDB.class_has_integer_constant("Environment", "TONE_MAPPER_AGX"):
		return ClassDB.class_get_integer_constant("Environment", "TONE_MAPPER_AGX")
	return Environment.TONE_MAPPER_ACES


func apply_quality_tier(tier: QualityTier) -> void:
	quality_tier = tier
	if world_environment == null or world_environment.environment == null:
		return
	var env: Environment = world_environment.environment

	# AgX (Godot 4.4+) gives cinematic warm-highlight rolloff without hue shift.
	env.tonemap_mode = pick_tonemapper()
	env.tonemap_exposure = base_exposure
	env.tonemap_white = 6.0

	# Subtle filmic color grading (richer contrast and saturation without crushing blacks).
	env.adjustment_enabled = true
	env.adjustment_brightness = 1.0
	env.adjustment_contrast = 1.06
	env.adjustment_saturation = 1.06

	env.background_mode = Environment.BG_COLOR
	env.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
	env.reflected_light_source = Environment.REFLECTION_SOURCE_DISABLED

	# Crisp HDR bloom: threshold > 1.1 ensures only emissive ore and lamp filaments glow.
	env.glow_enabled = true
	env.glow_normalized = true
	env.glow_hdr_threshold = 1.15
	env.glow_intensity = 0.42
	env.glow_bloom = 0.07
	env.glow_blend_mode = Environment.GLOW_BLEND_MODE_SOFTLIGHT

	# Scale expensive screen-space & volumetric effects cleanly across hardware tiers.
	env.ssao_enabled = tier != QualityTier.LOW
	env.ssao_radius = 1.25
	env.ssao_intensity = 1.45

	# SSIL bounces warm lantern and emissive ore colors onto adjacent rock walls.
	env.ssil_enabled = tier in [QualityTier.HIGH, QualityTier.ULTRA]
	env.ssil_radius = 4.0
	env.ssil_intensity = 0.85

	var use_vol: bool = tier in [QualityTier.HIGH, QualityTier.ULTRA]
	env.fog_enabled = not use_vol
	env.volumetric_fog_enabled = use_vol
	if use_vol:
		env.volumetric_fog_anisotropy = 0.58
		env.volumetric_fog_length = 42.0 if tier == QualityTier.ULTRA else 32.0
		env.volumetric_fog_detail_spread = 1.8

	apply_layer_mood(_current_layer)


func apply_layer_mood(layer_index: int) -> void:
	_current_layer = layer_index
	if world_environment == null or world_environment.environment == null:
		return
	var env: Environment = world_environment.environment
	var pal: Dictionary = DEPTH_PALETTES[_layer_to_band(layer_index)]

	var fog_col: Color = pal["fog_color"]
	env.background_color = fog_col
	env.ambient_light_color = pal["ambient"]
	env.ambient_light_energy = float(pal["ambient_energy"])

	if env.volumetric_fog_enabled:
		env.volumetric_fog_albedo = fog_col.lightened(0.22)
		env.volumetric_fog_density = float(pal["vol_density"])
	else:
		env.fog_light_color = fog_col
		env.fog_density = float(pal["fog_density"])


func _layer_to_band(layer_index: int) -> int:
	if layer_index <= 0:
		return 0
	if layer_index <= 3:
		return 1
	if layer_index <= 6:
		return 2
	if layer_index <= 9:
		return 3
	return 4
