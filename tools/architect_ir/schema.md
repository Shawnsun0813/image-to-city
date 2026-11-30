# Architect IR — two-level YAML (`architect-ir/1`)

The structure layer (① Architect) writes **only** this file. `compile_yaml.py` checks it against a field whitelist
and the discrete levels in `presets.yaml`, then expands it into the structural fields of the city `spec.json`
(`terraces`, `water`, `no_build_zones`, `streets`, `building_rules`, `vegetation`, landmark positions).
Everything else in the spec (painting, camera, ridges, palette, style, every colour) is kept from the base spec.

## Hard rules
1. **No colour, haze, material or shader fields.** Keys such as `color`, `colors`, `tint`, `fog`, `haze`,
   `material`, `texture`, `shader`, `palette`, `style` and any `#hex` value anywhere are rejected
   (exit code 3, permission boundary). Colours belong to ③ the rendering layer and are inherited from the base spec.
2. **No absolute coordinates.** Positions are normalised ratios inside the site (`0–1`) or semantic anchors.
   Sizes are preset level names (metres live only in `presets.yaml`).
3. **Unknown fields and unknown levels are errors** (exit codes 2 / 4). Nothing is silently dropped.
4. **YAML 1.1 note:** never use bare `on`, `off`, `yes`, `no` as keys or values (they parse as booleans).
5. **Semantic IDs are kept.** A zone id becomes the terrace / water / zone id in the spec. IDs that the base spec's
   camera anchors and landmarks refer to (`on: <terrace id>`) must still exist.

## Coordinates
Plan `uv` of the site rectangle: `u = 0` left (west) → `1` right; **`v = 0` back (far from the painter) → `1` front**.
Zone sides: `back` (v small), `front` (v large), `left` (u small), `right` (u large).

## Top level
```yaml
schema: architect-ir/1
urban_layout: {...}   # Level 1
components:   {...}   # Level 2
notes: "free text (no colours)"
```

## Level 1 — `urban_layout`
```yaml
urban_layout:
  frame: [0.0, 0.0, 1.0, 1.0]       # optional sub-rectangle of the site [u0, v0, u1, v1]
  root:                             # a node: exactly one of split / repeat / zone
    split: {axis: v, ratios: [3, 4, 3]}   # axis v = back→front bands, u = left→right; ratios are relative
    parts:                          # one node per ratio
      - zone: {id: upper_terrace, terrace: {slope: terraced, above: mid_terrace}}
      - repeat: {count: 3, axis: v}       # n equal parts from one template
        part: {zone: {id: "step_{i}", terrace: {slope: terraced, above: previous, first_above: ground}}}
      - split: {axis: u, ratios: [2, 1]}
        parts:
          - zone: {id: low_town, terrace: {slope: gentle, above: ground}}
          - zone: {id: river, water: {edge: river}}
  overlays:                         # optional zones placed inside another zone (local 0–1 rectangle)
    - {id: orchard, within: low_town, rect: [0.1, 0.5, 0.9, 1.0], no_build: {kind: orchard}}
  network:                          # streets as polylines through anchors
    - {id: main_street, width: street, through: [river.back@0.5, low_town.center, upper_terrace.front@0.4]}
    - {id: hill_stair, width: lane, kind: stair, through: [low_town.back@0.2, upper_terrace.center]}
  walk: {start: river.back@0.5}      # optional: where the walking route starts
```
Leaf zone fields: `id` (required), `terrace: {slope, above}` (`above`: a zone id, `ground`, or `previous` inside
`repeat`), `water: {edge}`, `no_build: {kind: plaza | garden | foreground_void | orchard | view_corridor}`,
`inset` (0–0.45, shrinks the rectangle on all sides), `label`, `provenance`.
A zone with neither terrace nor water is open ground (an anchor / building area on the terrace it lies in).

### Anchors
`<zone>.center` · `<zone>.<side>` · `<zone>.<side>@t` (t = 0–1 along that side, left→right or back→front) ·
`<zone>:a/b` (local fractions inside the zone: a along u, b along v; quote it inside `{...}` / `[...]`) · `landmark:<id>` (position of a base-spec landmark).

## Level 2 — `components`
```yaml
components:
  buildings:
    - {id: river_row, along: main_street, side: both, cluster_layout: linear_waterfront,
       height_class: mid_2f, roof_form: thatch_steep, roof_pitch: steep, plot_width: narrow}
    - {id: hill_houses, zone: upper_terrace, cluster_layout: contour_staggered, count: 12,
       height_class: tall_3f, roof_form: gable, roof_pitch: low, plot_width: medium, ridge_dir_deg: 10}
  bridges:
    - {id: main_bridge, bridge_form: high_arch, width: street, from: low_town.right@0.6, to: river.right@0.9}
  vegetation:
    - {id: front_grove, type: olive, zone: orchard, canopy_density: dense, tree_form: round, tree_height: small}
    - {id: tower_column, type: cypress, points: ["upper_terrace:0.2/0.8", "upper_terrace:0.3/0.9"],
       tree_form: column, tree_height: medium}
  landmarks:
    - {id: church, at: "upper_terrace:0.5/0.3", on_terrace: upper_terrace}    # id must exist in the base spec
  links:                            # connection relations (checked: both ends must exist)
    - {from: river_row, to: main_street, relation: fronts}
```
Preset fields and their levels: see `presets.yaml`
(`terrace_slope`, `street_width`, `water_edge`, `height_class`, `roof_pitch`, `roof_form`, `plot_width`,
`bridge_form`, `cluster_layout`, `canopy_density`, `tree_form`, `tree_height`, `tree_type`, and the primitive families below).
Allowed `relation`: `fronts | crosses | overlooks | connects | frames | screens | terminates_vista`.

## Architectural primitive families (2026-11-29, batch 1 + 2)
All levels live in `presets.yaml`; the IR names levels only. Painting-agnostic, geometry only.

| Family | Where in the IR | Levels | Compiles to (spec.json) |
|---|---|---|---|
| `tissue_pattern` | `buildings[].tissue_pattern` (replaces or refines `cluster_layout`) | `contour_terrace` (row / zone), `perimeter_block` (row / zone), `row_shopfront` (row only: `along`), `scattered_cluster` (zone only; optional `node: <anchor>`) | `building_rules[].tissue` + gap / stagger / jitter / break / row step / courtyard / node / radius |
| `building_kit` | `buildings[].building_kit` | `slender`, `standard`, `deep_eave`, `masonry` | `plinth: auto`, `plinth_h_m`, `eave_m` 0.3–0.7, `opening_depth_m` 0.15–0.25, `opening_frame: sill / frame` |
| `landmark_kit` | `landmarks[].kit: [...]`, optional `tower_side: right/left/front/back`, `scale: <landmark_scale>` | `main_hall`, `stepped_gables`, `tower_base`, `open_belfry_lantern`, `spire`, `pagoda_roof` | `landmarks[].parts[]` sized as ratios of the main hall; base part ids / part colours reused by role |
| `edge_transition` | terrace zone `edge:` | `vegetated_slope` (25–35°, for steps > 1.5 m), `stepped_terrace` (curbs ≤ 1.2 m), `stone_embankment` (must touch water), `cliff_outcrop` (only when chosen) | `terraces[].edge` = `vegetated_slope / stepped / embankment / cliff` + parameters |
| polyline outlines | terrace zone `outline: {front / back / left / right: [o0, o1, ...]}` | 2–12 offsets per side, each −0.45…0.45 of the zone size (+ = outward); 2 values = slanted edge | `terraces[].polygon_uv` polyline; the neighbouring terrace on the same line takes the same polyline (no gap); both outlining one shared edge is an error |
| `foliage_archetype` | `vegetation[].foliage` (`type` / `tree_form` optional) | `painterly_cloud`, `cypress_spire`, `pine_tiers`, `hedgerow_mass` (needs `along: [anchors]`) | `vegetation[].crown.form` = `cloud / spire / tiers / hedgerow` (+ `tiers`, `trunk_curve`, `band_width_m`); hedgerow `line: true` |
| `bridge_archetype` | `bridges[].archetype` (`bridge_form` optional) | `arched_timber`, `stone_arch`, `flat_footbridge` | `streets[kind=bridge].bridge_style` + `strut_angle_deg / pier_spacing_m / arch_span_m / parapet_h_m`; deck colours still inherited |
| enclosure & vistas | `network[].role` (`street_role`), `network[].deflect: [{at 0.1–0.9, angle_deg 5–35, side}]`, `network[].vista: <landmark>`, link `relation: terminates_vista` | `primary` (D/H 0.8–2.0), `secondary`, `service` | bent street polyline, `streets[].vista_target`, `streets[].role`; **static warning** when a primary street's D/H (width + 2 × setback over the mean eave height of its row houses) is outside 0.8–2.0 → `architect_ir.warnings` |

Patch Mode (`patch_mode.py`) has the matching ops: `terrace_edge`, `terrace_outline` (any simple polygon), `terrace_add`
with `polygon:` (no rectangle limit) and `edge:`, `building_tissue`, `building_kit`, `bridge_archetype`, `landmark_kit`,
`street_vista`, and `tree_group_add` with `foliage:`.

## Exit codes of `compile_yaml.py`
`0` ok · `2` structure error (unknown field, bad anchor, missing id) · `3` permission boundary (colour / haze /
material / shader field or `#hex` value) · `4` unknown preset level.
