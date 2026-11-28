// Near-field watercolor surface materials — OWNED BY THE watercolor-art AGENT.
// Contract (do not change the signature; the projection shader calls it for every pixel):
//   vec3 wc_surface(vec3 base, vec3 wpos, vec3 wnrm, float kind, vec2 screen_uv)
//   base      = flat vertex colour chosen by the generator (already the right hue for that object)
//   wpos/wnrm = world position / world normal (metres)
//   kind      = surface class (rounded float): 0 other, 1 roof tile, 2 plaster/brick wall, 3 timber (posts, doors, window frames),
//               4 stone (bridges, stairs, quay & retaining walls, rocks), 5 paving / ground, 6 water, 7 vegetation,
//               8 cloth (awnings, canvas covers; art-4, requested from the generator; until then canvas stays kind 0/2)
//   screen_uv = SCREEN_UV, for paper grain that stays fixed to the screen if wanted
// Return the albedo to use where the painting projection is faded out (near field, hidden faces, back sides).
// Textures: declare `uniform sampler2D <name> : ...;` here and list name → res:// path in
// config/art_direction.json → materials.textures; scalar uniforms → materials.params. The generator binds them.
// Must compile on the GL Compatibility renderer (GLSL ES 3.0 subset).
//
// art-3 implementation (watercolor-art, 2026-11-26)
// - All patterns are baked into one 512² tileable texture (wc_pattern, every channel mean 0.5) and sampled with
//   world-space planar UVs, so the GPU's mipmaps do the anti-aliasing: far away a pattern fades to its mean,
//   i.e. back to `base`, which keeps the hand-off to the projected painting seamless. No derivatives, no hashes.
//     R roof tile   : 16 cover/pan tile rows × 12 courses over 3.52 × 3.36 m (row 0.22 m, course 0.28 m), runs down the slope
//     G ashlar stone: 8 courses × 0.40 m, blocks 0.5–1.2 m, over 3.2 × 3.2 m (also used ÷2.6 as faint brick on sand-gold walls)
//     B timber      : 8 vertical planks × 0.16 m over 1.28 × 2.56 m, streaked grain, end joints, a few knots
//     A paving      : art-4 random-course flagstones 0.6–1.1 m over 4.8 × 4.8 m, dark narrow joints, wet blotches
//   Edges in every channel carry a darker rim = pigment pooling at the wet edge.
// - wc_noise (256² tileable): R paper grain (screen space), G pigment granulation, B soft wash, A dried wash-front lines.
// - Colour changes use the watercolor density rule c' = c − (c − c²)·k (darkening also saturates, hue of `base` kept),
//   then a small warm/cool tint sampled from the reference paintings.
// art-4 (A-quay target 04): paving flags + moss in the joints, cloth water stains (kind 8), leaf dapple +
// warm/cool split on vegetation (kind 7), weathered grey on lit timber.
// Cost: 4 texture fetches + ~70 ALU per pixel, no branches.

uniform sampler2D wc_pattern : filter_linear_mipmap, repeat_enable;
uniform sampler2D wc_noise : filter_linear_mipmap, repeat_enable;

uniform float wc_pattern_amp = 1.0;     // global multiplier on all pattern contrast (0 = flat washes only)
uniform float wc_roof_contrast = 0.55;
uniform float wc_stone_contrast = 0.42;
uniform float wc_timber_contrast = 0.40;
uniform float wc_paving_contrast = 0.30;
uniform float wc_brick_contrast = 0.22;  // faint coursing on saturated (sand-gold / red) kind-2 walls
uniform float wc_roof_sheen = 0.35;      // sky-lavender light on top of the cover tiles
uniform float wc_wash_amp = 0.30;        // low-frequency density variation (wet-in-wet)
uniform float wc_wash_light = 0.05;      // extra multiplicative wash so pale plaster still shows its wash
uniform float wc_gran_amp = 0.18;        // pigment granulation specks, stronger in recesses
uniform float wc_edge_amp = 0.30;        // dried wash-front lines
uniform float wc_edge_mean = 0.1331;     // mean of wc_noise.a (keeps the far field at base colour)
uniform float wc_moss = 0.35;
uniform float wc_paper_amp = 0.05;       // screen-space paper grain
uniform float wc_paper_tiles = 2.8;      // wc_noise repeats per screen height (≈1 texel per pixel at 720p)
uniform float wc_screen_aspect = 1.7778;
uniform float wc_other_amp = 0.6;        // wash strength on kinds without a pattern (0, 6, 7)
uniform float wc_pave_moss = 0.55;       // art-4: green moss in the flagstone joints, in patches
uniform float wc_cloth_stain = 0.5;      // art-4: tide-marked water stains on canvas (kind 8)
uniform float wc_leaf_amp = 0.25;        // art-4: leaf-cluster dapple on vegetation (kind 7)
uniform float wc_leaf_warm = 0.06;       // art-4: warm-yellow lit / cool-green shade split on vegetation

float wc_is(float kind, float k) { return 1.0 - step(0.5, abs(kind - k)); }

vec3 wc_density(vec3 c, float k) { return c - (c - c * c) * k; }

vec3 wc_surface(vec3 base, vec3 wpos, vec3 wnrm, float kind, vec2 screen_uv) {
	vec3 c = clamp(base, 0.0, 1.0);
	float r_roof = wc_is(kind, 1.0);
	float r_wall = wc_is(kind, 2.0);
	float r_wood = wc_is(kind, 3.0);
	float r_stone = wc_is(kind, 4.0);
	float r_pave = wc_is(kind, 5.0);
	float r_cloth = wc_is(kind, 8.0);
	float r_veg = wc_is(kind, 7.0);
	float r_other = 1.0 - (r_roof + r_wall + r_wood + r_stone + r_pave + r_cloth);

	// faint brick coursing only on saturated walls (station sand-gold, temple red); white plaster stays plain
	float mx = max(c.r, max(c.g, c.b));
	float sat = (mx - min(c.r, min(c.g, c.b))) / max(mx, 0.001);
	float brick = r_wall * smoothstep(0.32, 0.45, sat);

	// ---- world-space planar frame: u across / along the face, v up the face (up the slope on roofs) ----
	vec3 n = normalize(wnrm);
	vec2 h = n.xz;
	float hl = length(h);
	vec3 t = hl > 0.001 ? vec3(-h.y, 0.0, h.x) / hl : vec3(1.0, 0.0, 0.0);
	vec3 s = cross(t, n);
	vec2 uv_side = vec2(dot(wpos, t), dot(wpos, s));
	vec2 uv_top = vec2(wpos.x, -wpos.z);
	float steep = mix(step(abs(n.y), 0.7), step(abs(n.y), 0.985), r_roof);
	vec2 uvm = mix(uv_top, uv_side, steep);

	// texture span in metres per kind
	vec2 span = vec2(3.2);
	span = mix(span, vec2(3.52, 3.36), r_roof);
	span = mix(span, vec2(1.28, 2.56), r_wood);
	span = mix(span, vec2(1.23), r_wall);
	span = mix(span, vec2(4.8), r_pave);   // art-4: large flags
	vec4 pat = texture(wc_pattern, vec2(uvm.x, -uvm.y) / span);

	vec4 sel = vec4(r_roof, r_stone + brick, r_wood, r_pave);
	float dp = dot(pat - 0.5, sel); // -0.5..0.5, 0 for kinds without pattern; mean 0 at a distance
	float contrast = r_roof * wc_roof_contrast + r_stone * wc_stone_contrast + r_wood * wc_timber_contrast
			+ r_pave * wc_paving_contrast + brick * wc_brick_contrast;

	vec4 gn = texture(wc_noise, uvm * 0.625);                                   // 1.6 m tile: granulation
	vec4 wn = texture(wc_noise, uvm * 0.1428 + vec2(0.37, 0.11) * kind);         // 7 m tile: wash + wash fronts
	float paper = texture(wc_noise, screen_uv * vec2(wc_screen_aspect, 1.0) * wc_paper_tiles).r;

	float gen = mix(1.0, wc_other_amp, r_other);
	float k = -dp * 4.0 * contrast * wc_pattern_amp;
	float leaf = texture(wc_noise, uvm * 0.9 + vec2(0.63, 0.29)).g;          // 1.1 m tile: leaf clusters
	k += r_veg * wc_leaf_amp * (0.5 - leaf) * 2.0;
	k += wc_gran_amp * gen * (gn.g - 0.5) * 2.0 * (1.0 + max(-dp, 0.0) * 2.0);
	k += wc_wash_amp * gen * (wn.b - 0.5) * 2.0;
	k += wc_edge_amp * gen * (wn.a - wc_edge_mean);
	c = clamp(wc_density(c, k), 0.0, 1.0);
	c *= 1.0 - wc_wash_light * gen * (wn.b - 0.5) * 2.0;

	// warm / cool tint: lo = recesses & dark blocks, hi = lit tile tops & pale blocks (sampled from 01/03/04 crops)
	vec3 lo = vec3(1.0);
	vec3 hi = vec3(1.0);
	lo = mix(lo, vec3(1.05, 0.98, 0.93), r_roof);  hi = mix(hi, vec3(0.95, 0.96, 1.05), r_roof);  // brown gaps, lavender tops
	lo = mix(lo, vec3(0.96, 0.98, 1.02), r_stone); hi = mix(hi, vec3(1.05, 1.00, 0.90), r_stone); // grey mortar, ochre faces
	lo = mix(lo, vec3(1.03, 0.97, 0.92), r_wood);  hi = mix(hi, vec3(0.97, 0.99, 1.04), r_wood);  // deep brown, weathered grey (art-4)
	lo = mix(lo, vec3(0.92, 0.97, 1.07), r_pave);  hi = mix(hi, vec3(1.04, 1.00, 0.93), r_pave);  // art-4: blue-grey flags, cream flags
	lo = mix(lo, vec3(0.96, 0.98, 1.02), r_wall);  hi = mix(hi, vec3(1.02, 0.99, 0.95), r_wall);  // cool shade, warm white
	lo = mix(lo, vec3(1.0 - wc_leaf_warm, 1.0, 1.0 + wc_leaf_warm), r_veg);
	hi = mix(hi, vec3(1.0 + wc_leaf_warm, 1.0 + wc_leaf_warm * 0.3, 1.0 - wc_leaf_warm), r_veg); // cool deep green, warm yellow
	float tt = clamp(0.5 + dp * 2.0 + (wn.b - 0.5) * 0.8 + r_veg * (leaf - 0.5) * 1.6, 0.0, 1.0);
	c *= mix(lo, hi, tt);

	// sky sheen on the cover tiles (the painting's roofs read as lavender-grey on top, charcoal in the gaps)
	c = mix(c, vec3(0.60, 0.58, 0.65), r_roof * wc_roof_sheen * clamp(dp * 2.0, 0.0, 1.0));

	// moss / lichen in the recesses of old roofs, quay stone and a little on paving
	float moss = smoothstep(0.62, 0.80, wn.b) * clamp(0.4 - dp * 2.0, 0.0, 1.0) * wc_moss * (r_roof + r_stone + 0.3 * r_pave);
	c = mix(c, vec3(0.42, 0.47, 0.26), moss * 0.6);
	// art-4: moss lives in the flagstone joints, in patches (target 04: green joints near the quay edge and walls)
	float joint = r_pave * (1.0 - smoothstep(0.08, 0.22, pat.a));
	float patchm = smoothstep(0.45, 0.68, wn.b) * (0.6 + 0.8 * gn.g);
	c = mix(c, vec3(0.30, 0.38, 0.17), clamp(joint * patchm * wc_pave_moss, 0.0, 0.85));
	// art-4: canvas water stains: pale-brown blotches with a darker dried tide line (target 04 awning)
	vec4 cn = texture(wc_noise, uvm * 0.4 + vec2(0.21, 0.53));
	float stain = smoothstep(0.62, 0.70, cn.b);   // ~20% of the cloth stained
	float tq = (cn.b - 0.62) / 0.022;
	float tide = exp(-tq * tq);
	c *= mix(vec3(1.0), vec3(0.90, 0.85, 0.79), r_cloth * wc_cloth_stain * stain);
	c *= 1.0 - r_cloth * wc_cloth_stain * 0.30 * tide * vec3(0.9, 1.0, 1.1);

	// paper grain, fixed to the screen like the sheet under the paint
	c *= 1.0 + wc_paper_amp * (paper - 0.5) * 2.0;
	return clamp(c, 0.0, 1.0);
}
