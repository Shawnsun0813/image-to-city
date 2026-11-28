// Diagnosis / concept-pack only: view distance as grey (white = near, black = depth_max and beyond). Unlit, no fog.
shader_type spatial;
render_mode unshaded, cull_disabled, fog_disabled;
uniform float depth_max = 45.0;

void fragment() {
	float d = clamp(length(VERTEX) / depth_max, 0.0, 1.0);
	ALBEDO = vec3(1.0 - d);
}
