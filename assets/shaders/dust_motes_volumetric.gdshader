shader_type spatial;
render_mode blend_mix, depth_draw_never, cull_disabled, specular_disabled, shadows_disabled;

// Soft floating dust motes for a GPUParticles3D draw pass (QuadMesh).
// The particle system supplies the motion; this shader supplies the camera-facing
// soft disc, near/far depth fades and a per-mote sparkle. Motes are lit by lanterns
// and OmniLight3D (no unshaded), so they stay invisible in unlit dark rock by design.
// shadows_disabled keeps them out of the shadow budget.

uniform vec4 dust_color : source_color = vec4(0.62, 0.58, 0.52, 1.0);
uniform float softness : hint_range(0.05, 1.0) = 0.45;
uniform float base_alpha : hint_range(0.0, 1.0) = 0.35;
uniform float fade_near : hint_range(0.05, 4.0) = 0.6;
uniform float fade_far : hint_range(2.0, 80.0) = 24.0;
uniform float sparkle : hint_range(0.0, 1.0) = 0.15;
uniform float emission_strength : hint_range(0.0, 1.0) = 0.0;

varying float mote_seed;

void vertex() {
	// Camera-facing quad: rebuild the model-view basis from the inverse view matrix.
	// Per-particle scale is kept from the instance basis column lengths; the world origin is kept.
	float sx = length(MODEL_MATRIX[0].xyz);
	float sy = length(MODEL_MATRIX[1].xyz);
	vec3 origin = MODEL_MATRIX[3].xyz;
	mat4 facing = mat4(
		vec4(INV_VIEW_MATRIX[0].xyz * sx, 0.0),
		vec4(INV_VIEW_MATRIX[1].xyz * sy, 0.0),
		vec4(INV_VIEW_MATRIX[2].xyz, 0.0),
		vec4(origin, 1.0));
	MODELVIEW_MATRIX = VIEW_MATRIX * facing;
	// Stable per-mote hash from its world origin (no INSTANCE_CUSTOM dependency).
	mote_seed = fract(sin(dot(origin, vec3(12.9898, 78.233, 37.719))) * 43758.5453);
}

void fragment() {
	// Soft radial disc from UV: 1.0 at the centre, 0.0 at the quad edge.
	float r = length(UV * 2.0 - 1.0);
	float soft = 1.0 - smoothstep(1.0 - softness, 1.0, r);

	// Depth fade on view-space distance. In fragment(), VERTEX is view-space, so the camera sits at 0.
	float dist = length(VERTEX);
	float near_fade = smoothstep(fade_near, fade_near + 0.5, dist);
	float far_fade = 1.0 - smoothstep(fade_far * 0.5, fade_far, dist);

	// Brightness jitter in [1 - sparkle, 1 + sparkle] so motes do not read as identical dots.
	float twinkle = 1.0 + sparkle * (mote_seed - 0.5) * 2.0;

	ALBEDO = dust_color.rgb * twinkle;
	ROUGHNESS = 1.0;
	METALLIC = 0.0;
	EMISSION = dust_color.rgb * emission_strength * twinkle;
	ALPHA = base_alpha * soft * near_fade * far_fade;
}
