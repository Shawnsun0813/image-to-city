// Diagnosis / concept-pack only: neutral clay render. Unlit, shaded by face orientation so forms, openings and eaves read clearly.
shader_type spatial;
render_mode unshaded, cull_disabled, fog_disabled;
varying vec3 wn;
void vertex() { wn = normalize((MODEL_MATRIX * vec4(NORMAL, 0.0)).xyz); }
void fragment() {
	vec3 n = normalize(wn);
	float shade = 0.42 + 0.38 * max(dot(n, normalize(vec3(-0.5, 0.8, 0.35))), 0.0) + 0.12 * n.y;
	ALBEDO = vec3(clamp(shade, 0.0, 1.0));
}
