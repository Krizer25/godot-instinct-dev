shader_type canvas_item;

uniform float fuel_ratio : hint_range(0.0, 1.0) = 1.0;
uniform float warning_threshold : hint_range(0.05, 0.4) = 0.22;
uniform vec4 vignette_color : source_color = vec4(0.04, 0.02, 0.01, 1.0);
uniform float flicker_speed : hint_range(1.0, 20.0) = 9.0;

void fragment() {
	float low_factor = clamp((warning_threshold - fuel_ratio) / max(warning_threshold, 0.001), 0.0, 1.0);
	vec2 centered = UV - vec2(0.5);
	float dist = length(centered) * 1.4142;

	float flicker = 0.85 + 0.15 * sin(TIME * flicker_speed) * sin(TIME * (flicker_speed * 0.37));
	float inner_edge = mix(0.85, 0.28, low_factor);
	float edge_mask = smoothstep(inner_edge, 1.05, dist);
	float alpha = edge_mask * low_factor * 0.88 * flicker;

	COLOR = vec4(vignette_color.rgb, clamp(alpha, 0.0, 0.92));
}
