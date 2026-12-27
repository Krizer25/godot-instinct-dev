shader_type spatial;
render_mode blend_mix, depth_draw_opaque, cull_back, diffuse_burley, specular_schlick_ggx;

uniform vec4 base_rock_color : source_color = vec4(0.20, 0.19, 0.21, 1.0);
uniform vec4 strata_color : source_color = vec4(0.13, 0.14, 0.17, 1.0);
uniform vec4 depth_tint : source_color = vec4(0.08, 0.11, 0.15, 1.0);
uniform float depth_blend : hint_range(0.0, 1.0) = 0.25;
uniform float triplanar_scale : hint_range(0.1, 4.0) = 0.55;
uniform float roughness_value : hint_range(0.4, 1.0) = 0.92;

varying vec3 world_pos;
varying vec3 world_normal;

float hash21(vec2 p) {
	p = fract(p * vec2(123.34, 456.21));
	p += dot(p, p + 45.32);
	return fract(p.x * p.y);
}

float value_noise(vec2 p) {
	vec2 i = floor(p);
	vec2 f = fract(p);
	f = f * f * (3.0 - 2.0 * f);
	float a = hash21(i);
	float b = hash21(i + vec2(1.0, 0.0));
	float c = hash21(i + vec2(0.0, 1.0));
	float d = hash21(i + vec2(1.0, 1.0));
	return mix(mix(a, b, f.x), mix(c, d, f.x), f.y);
}

void vertex() {
	world_pos = (MODEL_MATRIX * vec4(VERTEX, 1.0)).xyz;
	world_normal = normalize((MODEL_MATRIX * vec4(NORMAL, 0.0)).xyz);
}

void fragment() {
	vec3 blend_weights = abs(world_normal);
	blend_weights = pow(blend_weights, vec3(4.0));
	blend_weights /= max(blend_weights.x + blend_weights.y + blend_weights.z, 0.0001);

	float nx = value_noise(world_pos.zy * triplanar_scale);
	float ny = value_noise(world_pos.xz * triplanar_scale);
	float nz = value_noise(world_pos.xy * triplanar_scale);
	float rock_grain = nx * blend_weights.x + ny * blend_weights.y + nz * blend_weights.z;

	float strata = smoothstep(0.35, 0.65, sin(world_pos.y * 1.4 + rock_grain * 2.0) * 0.5 + 0.5);
	vec3 col = mix(strata_color.rgb, base_rock_color.rgb, strata);
	col *= 0.86 + 0.28 * rock_grain;
	col = mix(col, depth_tint.rgb, depth_blend);

	ALBEDO = col;
	ROUGHNESS = roughness_value;
	METALLIC = 0.02;
}
