shader_type spatial;
render_mode cull_disabled, specular_disabled;

// Painting-agnostic painterly watercolor shader for Godot GL Compatibility (GLSL ES 3.0 safe).
// Surface kind encoded in COLOR.a: 0=terrain/plinth, 1=wall, 2=roof, 3=foliage, 4=water.

uniform vec3 shadow_tint : source_color = vec3(0.46, 0.52, 0.62);
uniform float wash_amp = 0.085;
uniform float grain_amp = 0.036;

varying vec3 wpos;
varying float surf_kind;

float hash21(vec2 p) {
	p = fract(p * vec2(123.34, 456.21));
	p += dot(p, p + 45.32);
	return fract(p.x * p.y);
}

float vnoise(vec2 p) {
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
	wpos = (MODEL_MATRIX * vec4(VERTEX, 1.0)).xyz;
	surf_kind = floor(COLOR.a * 10.0 + 0.5);
}

void fragment() {
	vec3 c = clamp(COLOR.rgb, 0.0, 1.0);
	vec2 uv_p = wpos.xz * 0.22 + vec2(wpos.y * 0.17, -wpos.y * 0.13);
	float n1 = vnoise(uv_p);
	float n2 = vnoise(uv_p * 3.1 + vec2(7.3, 2.9));
	float wash = (n1 * 0.65 + n2 * 0.35 - 0.5) * 2.0;

	// Subtle pigment pooling: modulate tone while keeping watercolor luminosity
	float k = wash * wash_amp;
	if (surf_kind < 0.5) {
		// Terrain & plinths: subtle warm linen & sage variation without yellow oversaturation
		c = mix(c, c * vec3(1.04, 1.03, 0.98), smoothstep(0.38, 0.76, n1) * 0.38);
		c = mix(c, c * vec3(0.88, 0.95, 0.82), smoothstep(0.54, 0.88, n2) * 0.24);
	} else if (surf_kind > 1.5 && surf_kind < 2.5) {
		// Terracotta / tile / thatch roofs: subtle warm-cool tile variation
		k *= 1.25;
		c = mix(c, c * vec3(1.08, 0.98, 0.92), smoothstep(0.45, 0.80, n2) * 0.30);
	} else if (surf_kind > 2.5 && surf_kind < 3.5) {
		// Foliage: painterly brushstroke dapple and warm-sage / cool-emerald split
		k *= 1.40;
		c += vec3(0.024, 0.030, -0.010) * wash;
	} else if (surf_kind > 3.5) {
		// Water: subtle horizontal ripple wash
		float rip = vnoise(vec2(wpos.x * 0.55, wpos.z * 1.35));
		k *= 0.75;
		c = mix(c, c * vec3(0.92, 1.00, 1.08), rip * 0.42);
	}
	c = clamp(c - (c - c * c) * k, 0.0, 1.0);

	// Screen-space subtle cold-press paper tooth
	float tooth = (vnoise(SCREEN_UV * vec2(320.0, 180.0)) - 0.5) * grain_amp;
	ALBEDO = clamp(c * (1.0 + tooth), 0.0, 1.0);
	ROUGHNESS = 1.0;
	SPECULAR = 0.0;
}

void light() {
	float ndl = dot(NORMAL, LIGHT);
	float ramp = smoothstep(-0.20, 0.48, ndl);
	vec3 shadow_col = ALBEDO * mix(vec3(0.56, 0.60, 0.68), shadow_tint, 0.45);
	vec3 lit_col = ALBEDO * LIGHT_COLOR;
	if (surf_kind > 2.5 && surf_kind < 3.5) {
		// Translucent watercolor foliage: both self-shadow and cast-shadow hold luminous cool-green tone
		ramp = smoothstep(-0.36, 0.44, ndl);
		shadow_col = max(shadow_col, 0.54 * ALBEDO + vec3(0.022, 0.038, 0.022));
		float lit_amt = clamp(ramp * (0.35 + 0.65 * ATTENUATION), 0.0, 1.0);
		DIFFUSE_LIGHT += mix(shadow_col, lit_col, lit_amt);
	} else {
		float lit_amt = clamp(ramp * ATTENUATION, 0.0, 1.0);
		DIFFUSE_LIGHT += mix(shadow_col, lit_col, lit_amt);
	}
}
