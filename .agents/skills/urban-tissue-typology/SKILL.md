---
name: urban-tissue-typology
description: Generate and audit street-network hierarchy, pertinent parcel strips, corner mutations, regional residential building rules, and multi-part primary landmarks from Italian typo-morphology (Caniggia & Maffei, Rossi), comparative urban housing metrics (Firley & Deupi), and pattern thresholds (Alexander). Use when authoring or reviewing streets, edges, terraces, building_rules, lot_rules, landmarks.parts[], or unseen off-canvas 70% urban blocks in spec.json or masterplan.json.
---

# Urban Tissue & Housing Typology (`urban-tissue-typology`)

Apply these rules in order when drafting or auditing `spec.json` (`coldstart-spec-1`) or `config/masterplan.json`. Follow **ASD-STE100**: use active voice, state one rule per item, and enforce the metric bounds below. For source page citations and measured book tables, read [references/caniggia-firley-alexander-metrics.md](references/caniggia-firley-alexander-metrics.md).

## 1. Four-Stage Route Morphogenesis (Completing the Unseen 70%)

Never leave a painted street as a single-line stage-set facade (`单线假立面`). Construct a closed, walkable block graph across both visible and off-canvas zones in four sequential stages (Caniggia & Maffei §2.2.2–2.2.3, Tables 23–26, 44):

1. **Stage 1 — Trace Matrix Routes (`Percorso matrice`)**:
   - Place primary `street` polylines along topographic carrying lines: shoreline quays, valley-bottom banks, ridge crests, or contour ledges (`grade ≤ 10%`).
   - Allow curvilinear deflection (`5°–25°` per bend) around terrain obstacles instead of forcing a rigid Euclidean grid across water or cliffs.
   - Space active destination nodes (`plaza`, `bridge`, `church`, `market`) at `≤ 45 m` (`150 ft`) intervals along primary pedestrian promenades, with paved stroll width `3.0–6.0 m` (`10–20 ft`, Alexander `#31`).
2. **Stage 2 — Branch Planned Building Routes (`Percorso di impianto edilizio`)**:
   - Sprout secondary `street`, `lane`, `ramp`, or `stair` routes orthogonally (`80°–100°`) from the Matrix Route at intervals of `36–60 m` (`2×` pertinent-strip depth when double-loaded, or `18–32 m` in tight port/hillside tissues).
   - Keep `street` grade `≤ 10%`, `ramp` grade `≤ 12.5%–15%`, and `stair` pitch `≤ 35°` (`grade ≤ 0.62`), snapping endpoint distances within `< 0.03 uv` (`≤ 0.05 m` node tolerance) so zero dead-end islands occur.
3. **Stage 3 — Close Blocks with Connecting Routes (`Percorso di collegamento`)**:
   - Insert back-lanes (`width_m: 2.0–3.2 m`) parallel to the Matrix Route behind the pertinent strip (`14–26 m` offset) to connect adjacent Planned Building Routes into closed walkable loops (`contrada` / `isolato`).
   - Bound standard urban blocks to `28–50 m` width × `40–90 m` length (`18–32 m × 25–60 m` in steep port towns; `50–80 m × 70–120 m` in courtyard blocks).
   - Alternate parallel street roles (Caniggia `1–3–2–3–4` model): assign shopfronts/arcades to the nodal Matrix Route (`1`) and quiet residential/warehouse backs (`rows: 2`, `back_gap: 1.0–3.0 m`) to the first parallel Connecting Route (`3`).
4. **Stage 4 — Cut Break-Through Routes Sparingly (`Percorso di ristrutturazione`)**:
   - Add diagonal restructuring cuts only when linking two major poles (e.g., station-to-bridgehead axis); absorb the resulting trapezoidal corner plots with specialized buildings or articulated corner blocks.

## 2. Pertinent Strips, Party-Wall Parcels & Corner Rules

1. **Pertinent Strip Depth (`Fascia di pertinenza`)**:
   - Size each street-front pertinent strip to `14.0–25.0 m` total depth on flat ground (`9.0–16.0 m` building footprint + `4.0–10.0 m` rear pertinent yard).
   - On terraced hillsides (`terraces[]`), restrict total bench depth to `14.0–22.0 m` (`1` contour lane of `2.4–3.5 m` + `1–2` house depths) with `2.5–6.5 m` tier rise (`#169 Terraced Slope`) so down-slope roofs visually overlap upper retaining walls.
2. **Modular Narrow-Frontage Lots & Zero Arbitrary Setback**:
   - Subdivide basic residential rows from Caniggia's `5.0–6.0 m` elementary cell (`bay_m: [4.5, 7.5]`), keeping short sides on the street and long party walls perpendicular to the street tangent.
   - Build fronts flush with the street edge (`setback_m: 0.0–0.6 m`, `#122 Building Fronts`); allow `ridge_offset_deg: [-12, 12]` only to follow curved street tangents without sawtooth gaps.
   - Share load-bearing lateral party walls (`gap_m: [0.0, 0.25]`, `gap_prob: 0.0`) in urban cores; reserve wider firebreak/garden gaps (`gap_m: [1.5, 4.0]`) strictly for peripheral valley/cape cottages.
3. **Corner Lot Specialization (`Synchronic / Diachronic Corner Variant`)**:
   - Shorten corner plot depth to `1.0×–1.5×` cell depth (`8.0–20.0 m`, zero deep backyard) so the corner building wraps cleanly onto the Planned Building Route (Caniggia Table 25, Firley p.33).
   - Orient the primary doorway and shopfront/arcade toward the higher-nodality Matrix Route (`#110 Main Entrance`).
   - Treat the first `5.0–8.0 m` along the perpendicular Planned Building Route as a blind lateral wall or upper-window-only flank; start secondary infill doorways only past the corner house's rear wall (`clogging` / `intasamento` in `1×–3×` cell steps).

## 3. Four Regional Housing Tissue Archetypes (`spec.json` / `masterplan.json`)

Select the regional grammar matching the painting's climate, roof silhouette, and water/slope relation; write exact ranges into `building_rules[]` or `lot_rules.districts`:

| Parameter (`SCHEMA.md`) | ① Mediterranean / Provençal Hilltown Row | ② Venetian / Jiangnan Canal Merchant & Palazzo | ③ Edo Post-Town / East Asian Eave Machiya | ④ Enclosed Courtyard / Perimeter Block |
| :--- | :--- | :--- | :--- | :--- |
| **Rule & Placement** | `row` along contour `street`/`lane` on `terraces` | `row` along `water` quay / canal `street` | `row` along highway / canal `street` | `row` (4-side block) or courtyard `cluster` |
| **Parcel Frontage `bay_m`** | `[4.5, 6.8]` (`1×` cell) | Merchant `[5.0, 7.5]`; Palazzo `[14.0, 24.0]` (`3–4×`) | `[4.8, 7.8]` (`2.5–4.5 ken` / shophouse `5.0 m`) | Courtyard `[12.0, 18.0]`; Block unit `[8.5, 16.0]` |
| **Footprint Depth `depth_m`** | `[7.5, 11.5]` (`1–2` cells; steep `[4.5, 7.5]`) | `[10.0, 16.0]` (deep port warehouse `[14.0, 22.0]`) | Front body `[7.5, 11.0]` (full eel-lot `18–36 m` w/ rear `kura`) | Wing depth `[4.5, 6.5]` around `[5.2, 15.0]` court |
| **Storeys `storeys`** | `[2, 4]` (`[2, 3]` village; `[4, 5]` Ligurian port) | `[3, 4]` (`[2, 3]` Jiangnan water-town) | `[1, 2]` (`2` machiya / shophouse) | Trad. court `[1, 2]`; Urban perimeter `[4, 6]` |
| **Storey Height `storey_h_m`** | Avg `2.9–3.2` (GF workshop `3.4–3.8`, upper `2.8–3.1`) | Avg `3.3–3.6` (GF water-gate/shop `3.6–4.5`, *piano nobile* `3.5–4.2`) | Avg `2.8–3.1` (GF shop `3.0–3.6`, upper `zushi` `2.4–2.9`) | Avg `3.0–3.3` (GF commercial `3.6–4.2`, upper `2.9–3.3`) |
| **Setback & Gap `setback_m` / `gap_m`** | `setback_m: 0.0–0.3`, `gap_m: [0.0, 0.25]` | `setback_m: 0.0–0.5` (after `3.5–5.0 m` quay), `gap_m: [0.0, 0.30]` (`<4 m` calli) | `setback_m: 0.0–0.4`, `gap_m: [0.0, 0.20]` | `setback_m: 0.0`, `gap_m: [0.0, 0.20]` |
| **Ground Interface** | `"wall"` or `"arcade"` + stone steps | `"arcade"` / water-portal / `"eave"` (`1.4–2.4 m` deep) | `"eave"` (`hisashi` `1.2–1.8 m`) or `"arcade"` (`5-foot-way` `2.1–2.4 m`) | `"wall"` w/ off-center gate screen or `"arcade"` |
| **Roof & Pitch `roof_pitch_deg`** | `"gable"` / `"hip"`, `18°–26°` (Roman/canal tile) | `"hip"` / `"gable"`, `20°–28°` | `"gable"`, `22°–30°` | `"gable"` `24°–30°` (East Asia) or `"hip"`/`15°–25°` |
| **Ridge & Eave `ridge` / `eave_m`** | `"parallel"` to contour, `eave_m: 0.30–0.45` | `"parallel"` to canal/quay, `eave_m: 0.45–0.75` | `"parallel"` (*hirairi*), `eave_m: 0.65–1.20` | `"parallel"` to street/court, `eave_m: 0.40–0.80` |
| **Site Coverage & Plinth** | `65%–82%`; stone `plinth` `0.4–2.5 m` into slope | `68%–85%`; flood/tide stone `plinth` `0.5–1.5 m` above water | `68%–82%`; raised `yuka` floor `+0.45–0.60 m` + stone sill | `38%–82%` (Siheyuan `37.5%`, Patio `81.7%`, Block `53%–66%`) |

- **Courtyard Daylight Guard (Firley p.18, p.287, p.333)**: Never carve an enclosed residential courtyard narrower than `5.0 m` in 1–2 storey houses (`Patio/Dar: 5.2–8.0 m`) or `12.0–15.0 m` in 4–6 storey perimeter blocks (`H_wall / W_court ≤ 1.5`); reject `< 26 m²` lightwells as uninhabitable shafts.

## 4. Primary Elements (`Special Nodal Buildings`) & Forecourt (`Parvis`) Rules

1. **Massing Hierarchy via Successive Doubling (Caniggia §2.2.1 & Rossi)**:
   - Scale every monumental `landmark` (`church`, `station`, `town_hall`, `temple`, `market`) as a `2×–4×` multiple of the local basic cell: footprint width `12.0–30.0 m`, eave height `1.4×–1.8×` adjacent row houses, and tower/belfry apex `2.0×–3.2×` adjacent roof ridges.
   - Place **Nodal Polar Landmarks** (`church`, `market_hall`, `clock_tower`) at primary Matrix Route intersections or summit poles; place large-footprint **Anti-Nodal Complexes** (`convent`, `rail_yard`, `warehouse`) at block fringes or district boundaries (Caniggia §2.2.3, `[460]–[480]`).
2. **Multi-Part Tectonic Assembly (`landmarks[].parts[]` & Alexander `#116`)**:
   - Prohibit single unarticulated boxes for primary landmarks (`parts.length ≥ 3`).
   - Assemble a cascade of roofs stepping down from the highest dominant hall (`nave` / `main_hall`: `gable` or `hip`, `height_m: 11–16 m`) to lower attached volumes (`south_aisle` / `side_wing`: `mono` or `gable` at `0.55×–0.70×` nave height; `entrance_arcade` / `portico`: `3.5–5.0 m` high; `belfry` shaft `5.0–7.0 m` square + `open_belfry` lantern on `top`).
3. **Forecourt (`Parvis`) & Sightline Envelope (`#61`, `#106`)**:
   - Pair every primary nodal landmark with a convex `no_build_zones[]` forecourt (`kind: "plaza"`), keeping transverse square width `14.0–22.0 m` (`45–70 ft`, never `> 22 m` in minor towns per Alexander `#61`) and length `1.2×–2.2×` width.
   - Enter the `parvis` off-center from streets/stairs so the landmark reads in three-quarter perspective, and protect upper tower/gable visibility across sloped foregrounds with a 3D `sightline_cone` (`visible_top_ratio: 0.55–0.75`) rather than clearing an empty 2D grass strip.
