// Camera projection of the original painting onto the city (film "projection mapping" / matte technique).
// Surfaces the painting camera can see show the painting's own pixels, unlit (the painting already contains its light).
// Hidden surfaces (behind something, facing away, outside the frame) fall back to the vertex colour, lit.
shader_type spatial;
render_mode cull_disabled, specular_disabled;

uniform sampler2D painting : source_color, filter_linear_mipmap, repeat_disable;
uniform sampler2D depth_map : filter_nearest, repeat_disable;  // R = distance from painting eye (m), ray-cast at bake time
uniform mat4 paint_view;      // world -> painting camera
uniform mat4 paint_proj;      // painting camera projection (vertical fov, aspect 1.5)
uniform vec3 paint_eye;
uniform float strength = 1.0;     // 0 = off, 1 = full projection
uniform float facing_min = 0.20;  // below this |cos| the surface is too grazing to receive paint
uniform float facing_soft = 0.25; // fade width above facing_min
uniform float depth_bias = 0.8;   // metres of slack for the occlusion test
uniform float edge_fade = 0.01;   // fade near the frame border (uv units)
uniform float near_start = 15.0;  // metres from the *viewer*: closer than this = materials only
uniform float near_end = 45.0;
// Region rules (diagnosis 2026-11-26): painted water may only land on water; painted far background only on background/matte
uniform sampler2D region_mask : filter_nearest, repeat_disable;  // R water, G far (tools/projection_masks.py)
uniform float far_min_dist = 170.0;   // far-background pixels need a receiver at least this far from the painting eye
// View-dependent fade: full projection when looking along the painting's rays, none beyond ~35° off them
uniform float view_cos_full = 0.97;
uniform float view_cos_zero = 0.82;    // farther than this = full painting projection (matte-painting rule: projection is for the far field)

#include "res://art/watercolor_surface.gdshaderinc"

varying vec3 world_pos;
varying vec3 world_nrm;

void vertex() {
	world_pos = (MODEL_MATRIX * vec4(VERTEX, 1.0)).xyz;
	world_nrm = normalize((MODEL_MATRIX * vec4(NORMAL, 0.0)).xyz);
}

void fragment() {
	vec3 base = COLOR.rgb;
	float w = 0.0;
	vec3 paint = base;
	vec4 clip = paint_proj * paint_view * vec4(world_pos, 1.0);
	if (clip.w > 0.0) {
		vec2 ndc = clip.xy / clip.w;
		vec2 uv = vec2(ndc.x * 0.5 + 0.5, 0.5 - ndc.y * 0.5);
		vec2 inside = smoothstep(vec2(0.0), vec2(edge_fade), uv) * smoothstep(vec2(0.0), vec2(edge_fade), 1.0 - uv);
		if (inside.x * inside.y > 0.0) {
			vec3 to_eye = paint_eye - world_pos;
			float dist = length(to_eye);
			float facing = abs(dot(normalize(world_nrm), to_eye / dist));
			float f = smoothstep(facing_min, facing_min + facing_soft, facing);
			float hit = texture(depth_map, uv).r;
			float visible = dist <= hit + depth_bias + dist * 0.004 ? 1.0 : 0.0;
			vec3 region = texture(region_mask, uv).rgb;
			float kind = floor(COLOR.a * 15.0 + 0.5);
			float region_ok = 1.0;
			if (region.r > 0.5 && kind != 6.0) region_ok = 0.0;
			if (region.g > 0.5 && !(kind == 7.0 || kind == 0.0)) region_ok = 0.0;
			if (region.g > 0.5 && dist < far_min_dist) region_ok = 0.0;
			float view_agree = dot(normalize(world_pos - CAMERA_POSITION_WORLD), -to_eye / dist);
			float view_ok = smoothstep(view_cos_zero, view_cos_full, view_agree);
			float viewer = length(CAMERA_POSITION_WORLD - world_pos);
			float far_field = smoothstep(near_start, near_end, viewer);
			// Looking exactly along the painting's rays the projection is correct by construction: rules step aside.
			// As soon as the view departs from the painting camera, the region / facing / angle / distance rules take over.
			// "exact" means standing where the painter stood, not merely looking the same way (that made a stray white blot on the quay)
			float exact = smoothstep(0.9985, 0.99995, view_agree) * (1.0 - smoothstep(1.0, 6.0, length(CAMERA_POSITION_WORLD - paint_eye)));
			float rules = f * far_field * region_ok * view_ok;
			w = strength * visible * inside.x * inside.y * mix(rules, 1.0, exact);
			paint = texture(painting, uv).rgb;
		}
	}
	vec3 near_field = wc_surface(base, world_pos, normalize(world_nrm), floor(COLOR.a * 15.0 + 0.5), SCREEN_UV);
	ALBEDO = near_field * (1.0 - w);
	EMISSION = paint * w;
}
