// Diagnosis only: flat object-ID colour, no light, no fog, no tonemap influence on hue.
shader_type spatial;
render_mode unshaded, cull_disabled, fog_disabled;

void fragment() {
	ALBEDO = COLOR.rgb;
}
