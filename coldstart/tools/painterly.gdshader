shader_type spatial;
render_mode cull_disabled, specular_disabled;

// Painting-agnostic painterly watercolor/woodblock shader for Godot GL Compatibility (GLSL ES 3.0 safe).
// Surface kind encoded in COLOR.a:
//   0 = terrain/ground, 1 = wall, 2 = roof, 3 = foliage, 4 = water, 5 = retaining_stone.

uniform vec3 shadow_tint : source_color = vec3(0.47, 0.50, 0.58);
// Shadow side = the surface's own colour darkened (hue kept), nudged slightly towards shadow_tint.
// shadow_value: shadow/lit brightness ratio as seen on screen (watercolour shade step ~0.6-0.7).
// shadow_cool: 0 = pure darkening, 1 = fully re-hued by shadow_tint.
uniform float shadow_value = 0.64;
uniform float shadow_floor = 0.30;      // min on-screen luminance of a shadowed surface (style.shadow_floor)
uniform float shadow_cool = 0.22;
uniform float wash_amp = 0.065;
uniform float grain_amp = 0.028;

// ---- generic style channels (rendering layer; spec.style, all default 0 = previous look) ----
uniform vec3 paper_col : source_color = vec3(0.91, 0.88, 0.80);
uniform vec3 sky_col : source_color = vec3(0.82, 0.80, 0.72);
uniform float shadow_hue_shift_deg = 0.0;   // max hue rotation of shadow sides TOWARD shadow_tint's hue (degrees)
uniform float shade_bands = 0.0;            // 0 smooth light ramp .. 1 hard flat bands (2 levels)
uniform float brush_facet = 0.0;            // directional stroke / facet modulation of the surface colour
uniform float canvas_tooth = 0.0;           // paper / canvas grain strength (screen space, no aliasing)
uniform float edge_reserve = 0.0;           // paper left unpainted at silhouettes (grazing faces)
uniform float wet_ground_reflect = 0.0;     // reserved: sky reflection on flat ground (rain scenes)
uniform float local_warm_glow = 0.0;        // reserved: warm emissive glow on walls (night scenes)
uniform float foliage_massing = 0.0;
// ---- painted texture pack (coldstart/tools/texture_pack.py): 3-variant atlases, world-space triplanar ----
uniform sampler2D tex_wall : filter_linear_mipmap, repeat_enable;
uniform sampler2D tex_roof : filter_linear_mipmap, repeat_enable;
uniform sampler2D tex_ground : filter_linear_mipmap, repeat_enable;
uniform sampler2D tex_foliage : filter_linear_mipmap, repeat_enable;
uniform vec3 lum_wall = vec3(0.45);      // per-variant mean luminance (LINEAR light) of each atlas
uniform vec3 lum_roof = vec3(0.6);
uniform vec3 lum_ground = vec3(0.6);
uniform vec3 lum_foliage = vec3(0.4);
uniform float texture_strength = 0.0;    // 0 = no texture; 1 = full painted value/stroke structure
uniform float texture_hue = 0.35;        // share of the painted strokes' own hue carried into the surface colour
uniform float foliage_ragged = 0.0;
// ---- palette harmonisation (painting layer; spec.style; defaults = no change) ----
uniform float roof_saturation = 1.0;       // 1 = spec roof colour, 0.7 = 30 % less saturated
uniform float roof_tone_var = 0.0;         // per-building roof value variation (+-), avoids one uniform roof colour
uniform vec3 stone_tint : source_color = vec3(0.80, 0.72, 0.55);   // retaining-stone hue (style.stone_tint, "auto" = painting's warm earth midtone)
uniform float stone_tint_mix = 0.0;
uniform vec3 foliage_mid : source_color = vec3(0.48, 0.62, 0.45);  // painting's foliage midtone (style.foliage_mid, "auto" = from painting)
uniform float foliage_lift = 0.0;          // lift dark crowns toward foliage_mid (never darkens)
uniform float foliage_floor = 0.0;         // minimum on-screen luminance of foliage incl. shadow side (0.30 = 30 %)
uniform float foliage_tex_contrast = 1.0;  // contrast of painted strokes on foliage (lower = matte, no glossy speckle)      // break smooth crown silhouettes using the foliage texture        // dark inner foliage masses: deeper crown shade + clump-scale dark patches

varying vec3 wpos;
varying vec3 wnrm;
varying float surf_kind;

float hash21(vec2 p) {
	p = fract(p * vec2(123.34, 456.21));
	p += dot(p, p + 45.32);
	return fract(p.x * p.y);
}

vec3 rgb2hsv(vec3 c) {
	vec4 K = vec4(0.0, -1.0 / 3.0, 2.0 / 3.0, -1.0);
	vec4 p = mix(vec4(c.bg, K.wz), vec4(c.gb, K.xy), step(c.b, c.g));
	vec4 q = mix(vec4(p.xyw, c.r), vec4(c.r, p.yzx), step(p.x, c.r));
	float d = q.x - min(q.w, q.y);
	return vec3(abs(q.z + (q.w - q.y) / (6.0 * d + 1e-10)), d / (q.x + 1e-10), q.x);
}

vec3 hsv2rgb(vec3 c) {
	vec3 p = abs(fract(c.xxx + vec3(1.0, 2.0 / 3.0, 1.0 / 3.0)) * 6.0 - 3.0);
	return c.z * mix(vec3(1.0), clamp(p - 1.0, 0.0, 1.0), c.y);
}

vec3 hue_toward(vec3 col, vec3 target, float max_deg) {
	// rotate col's hue toward target's hue by at most max_deg (value and saturation kept)
	vec3 a = rgb2hsv(col);
	vec3 t = rgb2hsv(target);
	float dh = fract(t.x - a.x + 0.5) - 0.5;
	float lim = max_deg / 360.0;
	a.x = fract(a.x + clamp(dh, -lim, lim));
	return hsv2rgb(a);
}

vec3 atlas3(sampler2D t, vec2 uv, float v) {
	vec2 f = fract(uv);
	vec2 a = vec2((v + f.x) / 3.0, f.y);
	// atlases are sampled raw (no source_color: the Compatibility renderer did not decode it) and decoded here
	return pow(textureGrad(t, a, dFdx(uv) * vec2(1.0 / 3.0, 1.0), dFdy(uv) * vec2(1.0 / 3.0, 1.0)).rgb, vec3(2.2));
}

vec3 atlas3_lod(sampler2D t, vec2 uv, float v, float lod) {
	vec2 f = fract(uv);
	return pow(textureLod(t, vec2((v + f.x) / 3.0, f.y), lod).rgb, vec3(2.2));
}

vec3 tri_atlas_lod(sampler2D t, vec3 p, vec3 n, float scale, float v, float lod) {
	vec3 w = pow(abs(n), vec3(4.0));
	w /= (w.x + w.y + w.z + 1e-5);
	return w.x * atlas3_lod(t, p.zy * scale, v, lod) + w.y * atlas3_lod(t, p.xz * scale, v, lod) + w.z * atlas3_lod(t, p.xy * scale, v, lod);
}

vec3 tri_atlas(sampler2D t, vec3 p, vec3 n, float scale, float v) {
	vec3 w = pow(abs(n), vec3(4.0));
	w /= (w.x + w.y + w.z + 1e-5);
	return w.x * atlas3(t, p.zy * scale, v) + w.y * atlas3(t, p.xz * scale, v) + w.z * atlas3(t, p.xy * scale, v);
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
	wnrm = normalize((MODEL_MATRIX * vec4(NORMAL, 0.0)).xyz);
	surf_kind = floor(COLOR.a * 10.0 + 0.5);
}

void fragment() {
	vec3 c = clamp(COLOR.rgb, 0.0, 1.0);
	vec2 uv_p = wpos.xz * 0.22 + vec2(wpos.y * 0.17, -wpos.y * 0.13);
	float n1 = vnoise(uv_p);
	float n2 = vnoise(uv_p * 3.1 + vec2(7.3, 2.9));
	float wash = (n1 * 0.65 + n2 * 0.35 - 0.5) * 2.0;
	float k = wash * wash_amp;

	if (surf_kind < 0.5) {
		// 0 = Terrain: subtle warm linen & sage watercolor wash without yellow oversaturation
		c = mix(c, c * vec3(1.025, 1.02, 0.985), smoothstep(0.38, 0.78, n1) * 0.32);
		c = mix(c, c * vec3(0.92, 0.96, 0.88), smoothstep(0.55, 0.88, n2) * 0.22);
	} else if (surf_kind < 1.5) {
		// 1 = Wall: fine vertical wood-lattice / lime-plaster brushwork micro-texture (±0.035)
		float h_coord = (wpos.x + wpos.z) * 4.2;
		float aa = clamp(1.0 - fwidth(h_coord) * 1.4, 0.0, 1.0);
		float v_slat = sin(h_coord * 6.28318) * 0.5;
		float plaster = vnoise(vec2((wpos.x - wpos.z) * 1.35, wpos.y * 0.55)) - 0.5;
		float tex_w = (v_slat * 0.55 * aa + plaster * 0.85) * 0.035;
		c = clamp(c * (1.0 + tex_w), 0.0, 1.0);
	} else if (surf_kind < 2.5) {
		// 2 = Roof: fine thatch / terracotta tile ridge furrow micro-texture (±0.04)
		float rib_coord = (wpos.x + wpos.z) * 3.1;
		float aa_r = clamp(1.0 - fwidth(rib_coord) * 1.3, 0.0, 1.0);
		float furrow = sin(rib_coord * 6.28318) * 0.5 * aa_r;
		float slope_wash = vnoise(vec2((wpos.x - wpos.z) * 1.8, wpos.y * 2.4)) - 0.5;
		c = clamp(c * (1.0 + (furrow * 0.65 + slope_wash * 0.75) * 0.04), 0.0, 1.0);
	} else if (surf_kind < 3.5) {
		// 3 = Foliage: loose painterly brushstroke dapple and warm-cool leaf clusters
		k *= 1.25;
		c = clamp(c + vec3(0.018, 0.024, -0.006) * wash, 0.0, 1.0);
		if (foliage_massing > 0.001) {
			float m = smoothstep(0.42, 0.78, vnoise(wpos.xz * 0.33 + vec2(wpos.y * 0.41, 2.7)));
			c *= 1.0 - foliage_massing * 0.32 * m;
		}
	} else if (surf_kind < 4.5) {
		// 4 = Water: calm horizontal woodblock/watercolor ripple wash
		float rip = vnoise(vec2(wpos.x * 0.45, wpos.z * 1.25));
		k *= 0.55;
		c = mix(c, clamp(c * vec3(0.96, 1.01, 1.04) + vec3(0.025), 0.0, 1.0), smoothstep(0.42, 0.82, rip) * 0.36);
	} else {
		// 5 = Retaining stone / ishigaki: soft painterly coursed stone blocks (±0.055)
		float row_f = wpos.y / 0.62;
		float row_id = floor(row_f);
		float fy = fract(row_f);
		float aa_s = clamp(1.0 - fwidth(row_f) * 1.6, 0.15, 1.0);
		float along = (wpos.x + wpos.z) + mod(row_id, 2.0) * 0.72 + hash21(vec2(row_id, 3.1)) * 0.35;
		float col_f = along / 1.32;
		float col_id = floor(col_f);
		float fx = fract(col_f);
		float h_seam = 1.0 - smoothstep(0.0, 0.11, min(fy, 1.0 - fy));
		float v_seam = 1.0 - smoothstep(0.0, 0.08, min(fx, 1.0 - fx));
		float seam = max(h_seam, v_seam * 0.78);
		float block_tone = (hash21(vec2(col_id, row_id)) - 0.5) * 0.065;
		float stone_mod = (block_tone - seam * 0.068) * aa_s;
		c = clamp(c + vec3(stone_mod), 0.0, 1.0);
	}

	c = clamp(c * (1.0 + k * 0.65), 0.0, 1.0);

	// Painted texture pack: brightness-normalised painted strokes keep the spec colour (calibration) but carry the
	// painting's own stroke structure and part of its hue. Variant: per-object hue jitter (walls / roofs),
	// colour value (foliage light / mid / deep), slope + patches (ground: earth / grass / rock).
	if (texture_strength > 0.001 && surf_kind < 3.5 || (texture_strength > 0.001 && surf_kind > 4.5)) {
		vec3 tx = vec3(0.0);
		vec3 txb = vec3(0.5);
		float ml = 0.6;
		float lin_l = dot(c, vec3(0.2126, 0.7152, 0.0722));
		if (surf_kind < 0.5 || surf_kind > 4.5) {
			// rock only on retaining stone; walkable ground, stairs and slopes use earth / grass patches
			float v = surf_kind > 4.5 ? 2.0 : floor(clamp(vnoise(wpos.xz * 0.045 + 3.7) * 2.0, 0.0, 1.999));
			// stroke size follows distance: fine tiles near the walker, coarse tiles far away (strokes ~constant on screen)
			float vdg = length((VIEW_MATRIX * vec4(wpos, 1.0)).xyz);
			float sc = mix(1.0 / 2.5, 1.0 / 9.0, smoothstep(8.0, 45.0, vdg));
			tx = tri_atlas(tex_ground, wpos, wnrm, sc, v);
			txb = tri_atlas_lod(tex_ground, wpos, wnrm, sc, v, 4.5);
			ml = v < 0.5 ? lum_ground.x : (v < 1.5 ? lum_ground.y : lum_ground.z);
		} else if (surf_kind < 1.5) {
			float v = floor(hash21(floor(COLOR.rg * 211.0)) * 2.999);
			tx = tri_atlas(tex_wall, wpos, wnrm, 1.0 / 3.0, v);
			txb = tri_atlas_lod(tex_wall, wpos, wnrm, 1.0 / 3.0, v, 5.5);
			ml = v < 0.5 ? lum_wall.x : (v < 1.5 ? lum_wall.y : lum_wall.z);
		} else if (surf_kind < 2.5) {
			float v = floor(hash21(floor(COLOR.rg * 173.0)) * 2.999);
			tx = tri_atlas(tex_roof, wpos, wnrm, 1.0 / 2.5, v);
			txb = tri_atlas_lod(tex_roof, wpos, wnrm, 1.0 / 2.5, v, 5.5);
			ml = v < 0.5 ? lum_roof.x : (v < 1.5 ? lum_roof.y : lum_roof.z);
		} else {
			float sl = pow(max(lin_l, 0.0), 1.0 / 2.2);
			float v = sl > 0.52 ? 0.0 : (sl > 0.36 ? 1.0 : 2.0);
			tx = tri_atlas(tex_foliage, wpos, wnrm, 1.0 / 2.5, v);
			txb = tri_atlas_lod(tex_foliage, wpos, wnrm, 1.0 / 2.5, v, 5.5);
			ml = v < 0.5 ? lum_foliage.x : (v < 1.5 ? lum_foliage.y : lum_foliage.z);
		}
		float tl = dot(tx, vec3(0.2126, 0.7152, 0.0722));
		// far surfaces (distant ridges, hills) show no tile detail: fade with view distance
		float vd = length((VIEW_MATRIX * vec4(wpos, 1.0)).xyz);
		float ts = texture_strength * (1.0 - smoothstep(90.0, 200.0, vd));
		float tlb = dot(txb, vec3(0.2126, 0.7152, 0.0722));
		float val = tl / max(tlb, 0.01);                      // stroke-scale value structure (local mean 1: no drift)
		if (surf_kind > 2.5 && surf_kind < 3.5) {
			// foliage: bright speckles on dark crowns read as wet / glossy; keep the strokes matte
			val = clamp(1.0 + (val - 1.0) * foliage_tex_contrast, 0.7, 1.25);
		}
		vec3 cc = c * mix(1.0, val, ts);                       // spec colour kept on average (calibration)
		vec3 carry = tx * (dot(cc, vec3(0.2126, 0.7152, 0.0722)) / max(tl, 0.01));
		c = clamp(mix(cc, carry, ts * texture_hue), 0.0, 1.0);
		if (foliage_ragged > 0.001 && surf_kind > 2.5 && surf_kind < 3.5) {
			float fr = 1.0 - clamp(abs(dot(NORMAL, VIEW)), 0.0, 1.0);
			float tn = tl / max(ml, 0.01);
			if (fr > 0.45 && tn < smoothstep(0.45, 1.0, fr) * 1.7 * foliage_ragged) { discard; }
		}
	}

	// Palette harmonisation (generic channels, all default to no change)
	{
		vec3 LW = vec3(0.2126, 0.7152, 0.0722);
		float lc = dot(c, LW);
		if (surf_kind > 1.5 && surf_kind < 2.5) {
			c = mix(vec3(lc), c, roof_saturation);
			float tv = (hash21(floor(COLOR.rg * 97.0) + vec2(1.7, 0.3)) - 0.5) * 2.0;
			c = clamp(c * (1.0 + tv * roof_tone_var), 0.0, 1.0);
		} else if (surf_kind > 4.5 && stone_tint_mix > 0.001) {
			vec3 tu = stone_tint / max(dot(stone_tint, LW), 0.02);
			c = mix(c, clamp(tu * lc, 0.0, 1.0), stone_tint_mix);
		} else if (surf_kind > 2.5 && surf_kind < 3.5 && foliage_lift > 0.001) {
			float tf = dot(foliage_mid, LW);
			vec3 lifted = c * clamp(tf / max(lc, 0.01), 1.0, 2.6);
			lifted = mix(lifted, foliage_mid * (dot(lifted, LW) / max(tf, 0.01)), 0.35);
			c = clamp(mix(c, lifted, foliage_lift), 0.0, 1.0);
		}
	}

	// Directional brush facets: oriented stroke cells in world space, faded by screen derivative (no moire)
	if (brush_facet > 0.001 && surf_kind < 4.5) {
		// Constructive strokes: small patches (~1.6 m) each with ONE stroke direction (hash), strokes ~0.25 x 0.9 m
		vec2 q = wpos.xz + vec2(wpos.y * 0.71, -wpos.y * 0.53);
		vec2 patch = floor(q / 1.6);
		float ang = (hash21(patch + 0.37) * 0.9 + 0.55) * 3.14159;        // mostly diagonal family, varied per patch
		vec2 dv = vec2(cos(ang), sin(ang));
		vec2 sq = vec2(dot(q, dv) / 0.9, dot(q, vec2(-dv.y, dv.x)) / 0.25);
		float cell = hash21(floor(sq) + patch * 7.13);
		float patch_tone = hash21(patch + 5.1) - 0.5;
		float aa_b = clamp(1.0 - max(fwidth(sq.x), fwidth(sq.y)) * 0.7, 0.0, 1.0);
		c = clamp(c * (1.0 + ((cell - 0.5) * 0.10 * aa_b + patch_tone * 0.03) * brush_facet), 0.0, 1.0);
	}
	// Reserved wet-ground sky reflection (flat, upward ground only)
	if (wet_ground_reflect > 0.001 && surf_kind < 0.5) {
		float fres = pow(1.0 - clamp(abs(dot(NORMAL, VIEW)), 0.0, 1.0), 3.0);
		c = mix(c, sky_col, clamp(wet_ground_reflect * (0.15 + 0.6 * fres), 0.0, 0.8));
	}
	// Paper reserve at grazing silhouettes
	if (edge_reserve > 0.001 && (surf_kind < 2.5 || surf_kind > 3.5)) {   // never on foliage: no white rims on crowns
		float fr = 1.0 - clamp(abs(dot(NORMAL, VIEW)), 0.0, 1.0);
		c = mix(c, paper_col, edge_reserve * 0.55 * smoothstep(0.70, 0.98, fr));
	}

	// Paper / canvas tooth (screen space -> never aliases into stripes)
	float tooth = (vnoise(SCREEN_UV * vec2(320.0, 180.0)) - 0.5) * grain_amp;
	if (canvas_tooth > 0.001) {
		vec2 sp = SCREEN_UV * vec2(900.0, 600.0);
		float weave = (sin(sp.x * 2.1) * sin(sp.y * 2.3)) * 0.5;
		float fine = vnoise(SCREEN_UV * vec2(760.0, 520.0)) - 0.5;
		tooth += (fine * 0.75 + weave * 0.25) * 0.075 * canvas_tooth;
	}
	ALBEDO = clamp(c * (1.0 + tooth), 0.0, 1.0);
	if (local_warm_glow > 0.001 && surf_kind > 0.5 && surf_kind < 1.5) {
		EMISSION = vec3(1.0, 0.72, 0.38) * local_warm_glow * 0.35 * smoothstep(0.55, 0.85, vnoise(wpos.xz * 0.6 + wpos.y));
	}
	// fully matte on every surface kind (foliage, walls, roofs, ground, stone): no specular, no metal
	ROUGHNESS = 1.0;
	SPECULAR = 0.0;
	METALLIC = 0.0;
}

void light() {
	float ndl = dot(NORMAL, LIGHT);
	float ramp = smoothstep(-0.18, 0.45, ndl);
	// Spec colours are sampled from sun-lit areas of the painting, so a sun-lit face must show the spec colour:
	// use the light's strength only (no warm tint, no extra 0.96 dimming). Calibrated by city.gd --calib (lit error <= 8/255).
	vec3 sun_c = vec3(clamp(dot(LIGHT_COLOR / 3.14159265, vec3(0.2126, 0.7152, 0.0722)), 0.0, 1.2));
	// Old shadow mixed every colour towards one fixed grey-blue, so dark colours got LIGHTER in shade and
	// all hues collapsed to grey (calibration 11-29: #3a3530 shadow = 1.48x its lit value, sat 0.17 -> 0.02).
	// ALBEDO is linear here, so the on-screen ratio shadow_value becomes pow(shadow_value, 2.2) in linear light.
	vec3 tint_unit = shadow_tint / max(dot(shadow_tint, vec3(0.2126, 0.7152, 0.0722)), 0.05);
	vec3 sh_base = shadow_hue_shift_deg > 0.01 ? hue_toward(ALBEDO, shadow_tint, shadow_hue_shift_deg) : ALBEDO;
	vec3 shadow_col = sh_base * mix(vec3(1.0), tint_unit, shadow_cool) * pow(shadow_value, 2.2) * sun_c;
	vec3 lit_col = ALBEDO * sun_c;
	{
		// shadows never sink below shadow_floor on-screen luminance (watercolour darks stay transparent), unless the
		// surface itself is that dark in light (openings, iron): then they keep 85 % of their lit value
		vec3 LWs = vec3(0.2126, 0.7152, 0.0722);
		float fl_s = min(pow(shadow_floor, 2.2), dot(lit_col, LWs) * 0.85);
		float sl = dot(shadow_col, LWs);
		if (sl < fl_s) { shadow_col *= fl_s / max(sl, 0.004); }
	}
	float lit_amt = clamp(ramp * (0.28 + 0.72 * ATTENUATION), 0.0, 1.0);
	if (surf_kind > 2.5 && surf_kind < 3.5) {
		float f_ramp = smoothstep(-0.32, 0.42, ndl);
		lit_amt = mix(mix(0.46, 0.14, foliage_massing), 1.0, clamp(f_ramp * (0.36 + 0.64 * ATTENUATION), 0.0, 1.0));
	}
	if (shade_bands > 0.001) {
		float levels = mix(12.0, 2.0, clamp(shade_bands, 0.0, 1.0));
		float q = floor(lit_amt * (levels - 1.0) + 0.5) / (levels - 1.0);
		lit_amt = mix(lit_amt, q, clamp(shade_bands * 1.4, 0.0, 1.0));
	}
	vec3 target_rgb = mix(shadow_col, lit_col, lit_amt);
	if (foliage_floor > 0.001 && surf_kind > 2.5 && surf_kind < 3.5) {
		// foreground crowns never crush to black: on-screen luminance >= foliage_floor (sRGB -> linear)
		float fl = pow(foliage_floor, 2.2);
		float tl0 = dot(target_rgb, vec3(0.2126, 0.7152, 0.0722));
		if (tl0 < fl) { target_rgb *= fl / max(tl0, 0.004); }
	}
	// Godot 4 Spatial Shader multiplies DIFFUSE_LIGHT * ALBEDO after light(); divide out ALBEDO so colors are never squared.
	DIFFUSE_LIGHT += target_rgb / max(ALBEDO, vec3(0.025));
}
