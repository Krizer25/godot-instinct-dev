shader_type spatial;
render_mode blend_mix, depth_draw_opaque, cull_back, diffuse_burley, specular_schlick_ggx;

uniform vec4 rock_color : source_color = vec4(0.18, 0.17, 0.19, 1.0);
uniform vec4 vein_color : source_color = vec4(0.95, 0.68, 0.22, 1.0);
uniform float emission_strength : hint_range(0.0, 8.0) = 2.4;
uniform float pulse_speed : hint_range(0.0, 6.0) = 1.6;
uniform float crack_progress : hint_range(0.0, 1.0) = 0.0;
uniform float vein_scale : hint_range(1.0, 16.0) = 4.5;
uniform float vein_threshold : hint_range(0.2, 0.9) = 0.62;

varying vec3 world_pos;

float hash31(vec3 p) {
	p = fract(p * 0.1031);
	p += dot(p, p.yzx + 33.33);
	return fract((p.x + p.y) * p.z);
}

float noise3(vec3 p) {
	vec3 i = floor(p);
	vec3 f = fract(p);
	f = f * f * (3.0 - 2.0 * f);

	float n000 = hash31(i + vec3(0.0, 0.0, 0.0));
	float n100 = hash31(i + vec3(1.0, 0.0, 0.0));
	float n010 = hash31(i + vec3(0.0, 1.0, 0.0));
	float n110 = hash31(i + vec3(1.0, 1.0, 0.0));
	float n001 = hash31(i + vec3(0.0, 0.0, 1.0));
	float n101 = hash31(i + vec3(1.0, 0.0, 1.0));
	float n011 = hash31(i + vec3(0.0, 1.0, 1.0));
	float n111 = hash31(i + vec3(1.0, 1.0, 1.0));

	float nx00 = mix(n000, n100, f.x);
	float nx10 = mix(n010, n110, f.x);
	float nx01 = mix(n001, n101, f.x);
	float nx11 = mix(n011, n111, f.x);

	float nxy0 = mix(nx00, nx10, f.y);
	float nxy1 = mix(nx01, nx11, f.y);
	return mix(nxy0, nxy1, f.z);
}

void vertex() {
	world_pos = (MODEL_MATRIX * vec4(VERTEX, 1.0)).xyz;
}

void fragment() {
	float n = noise3(world_pos * vein_scale);
	float vein_mask = smoothstep(vein_threshold, vein_threshold + 0.14, n);

	float crack_noise = abs(noise3(world_pos * (vein_scale * 2.2)) - 0.5) * 2.0;
	float crack_mask = step(crack_noise, crack_progress * 0.42) * step(0.01, crack_progress);

	float pulse = 0.72 + 0.28 * sin(TIME * pulse_speed + world_pos.x + world_pos.z);
	vec3 base_albedo = mix(rock_color.rgb, vein_color.rgb, vein_mask);
	base_albedo = mix(base_albedo, vec3(0.03, 0.03, 0.04), crack_mask * 0.85);

	ALBEDO = base_albedo;
	ROUGHNESS = mix(0.88, 0.35, vein_mask);
	METALLIC = mix(0.05, 0.65, vein_mask);

	float glow_boost = 1.0 + crack_progress * 1.4;
	EMISSION = vein_color.rgb * vein_mask * emission_strength * pulse * glow_boost;
}
