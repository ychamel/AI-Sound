shader_type spatial;
render_mode cull_disabled;

uniform vec3 deep_color : source_color = vec3(0.025, 0.19, 0.24);
uniform vec3 light_color : source_color = vec3(0.10, 0.43, 0.45);
uniform vec3 foam_color : source_color = vec3(0.62, 0.80, 0.72);

varying vec3 water_position;

void vertex() {
	vec3 world_position = (MODEL_MATRIX * vec4(VERTEX, 1.0)).xyz;
	float long_wave = world_position.x * 0.12 + world_position.z * 0.17 + TIME * 0.58;
	float short_wave = world_position.x * 0.31 - world_position.z * 0.27 - TIME * 0.39;
	float wave_height = sin(long_wave) * 0.10 + sin(short_wave) * 0.035;
	VERTEX.y += wave_height;
	float slope = cos(long_wave) * 0.10 * 0.12 + cos(short_wave) * 0.035 * 0.31;
	NORMAL = normalize(vec3(-slope, 1.0, 0.0));
	water_position = (MODEL_MATRIX * vec4(VERTEX, 1.0)).xyz;
}

void fragment() {
	float swell = sin(water_position.x * 0.13 + water_position.z * 0.08 + TIME * 0.12);
	float ripple = sin(water_position.x * 0.31 + water_position.z * 0.25 + TIME * 0.58) * 0.5 + 0.5;
	float water_mix = clamp(0.28 + swell * 0.18 + ripple * 0.18, 0.0, 1.0);
	float crest = smoothstep(0.94, 0.99, ripple) * 0.26;
	ALBEDO = mix(mix(deep_color, light_color, water_mix), foam_color, crest);
	ROUGHNESS = 0.22;
	METALLIC = 0.12;
}
