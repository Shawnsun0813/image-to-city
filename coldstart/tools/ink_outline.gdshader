shader_type spatial;
render_mode unshaded, cull_front, depth_draw_opaque, fog_disabled, shadows_disabled;

// Painting-agnostic screen-width ink silhouette (inverted hull pushed along the projected normal).
// Drawn on a merged/smoothed copy of each mesh so hard box corners do not split the line.
// width_px is in screen pixels, so the line keeps the same weight near and far (style.ink_width_px 0.5..2.5).
uniform float width_px = 1.2;
uniform float strength = 0.6;                       // line weight: 0 = no line, 1 = full width (colour is always ink, never paper)
uniform vec3 ink_col : source_color = vec3(0.16, 0.15, 0.13);
uniform vec3 paper_col : source_color = vec3(0.91, 0.88, 0.80);

void vertex() {
	vec4 clip = PROJECTION_MATRIX * (MODELVIEW_MATRIX * vec4(VERTEX, 1.0));
	vec3 nv = normalize(mat3(MODELVIEW_MATRIX) * NORMAL);
	vec4 nc = PROJECTION_MATRIX * vec4(nv, 0.0);
	vec2 dir = nc.xy;
	float l = length(dir);
	dir = l > 1e-5 ? dir / l : vec2(0.0);
	clip.xy += dir * (width_px * clamp(strength, 0.0, 1.0) * 2.0 / VIEWPORT_SIZE) * clip.w;
	POSITION = clip;
}

void fragment() {
	ALBEDO = ink_col;   // low strength used to blend toward paper and drew pale rims on crowns (11-29 bug)
}
