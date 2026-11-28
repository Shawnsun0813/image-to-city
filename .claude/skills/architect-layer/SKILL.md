---
name: architect-layer
description: Teach reading, building, and reviewing agents to analyze city paintings via architectural diagrams and construct cities via canonical urbanism & spatial principles (Ching, Lynch, Cullen, Rowe/Nolli, Alexander, Rossi/Muratori, Krier/Sitte, Laseau). Use before authoring or auditing any spec.json or masterplan.json.
---

# Architect Layer: Diagram-Driven Spatial Thinking (`architect-layer`)

Follow these rules in order before writing coordinates or judging screenshots. Use **ASD-STE100** clarity: one spatial rule per item, active voice, concrete thresholds.

## 0. Painting Element Visual Inventory (`看画识形` — Mandatory Before Any Book Template)
Inspect `<city>/painting.*` directly and record a quantitative visual inventory in `reading.md` **before** writing `building_rules`. Record only geometric measurements; never name a region or style (no template like "Japanese house" or "Mediterranean house"). Book typologies may only be used afterwards, as a check on the measured numbers:
1. **Roof-to-Wall Height Ratio (`H_roof : H_wall`) & Roof Pitch**: Measure pixel heights of visible walls vs. roofs on 3–5 representative buildings. Record the measured `H_roof : H_wall`, roof pitch (degrees), eave height (m, from the human/door scale) and storey count as numbers. Also record roof shell thickness relative to wall height and hip ratio (0 = gable end, 1 = fully hipped). These numbers go straight into `building_rules`; never replace them with a default from another painting.
2. **Gable & Ridge Orientation Angle (`yaw` & Echelon Overlap)**: Read which face of the row faces the painter:
   - Measure the main ridge angle relative to the picture plane (degrees) and whether consecutive houses step back along an oblique line (offset per house, m). Match `streets` angle and `ridge_along_w` / `yaw` so the rendered roof planes and gable triangles face the exact direction painted.
3. **Foreground Ground-to-Water / Void Split**: Measure the exact pixel boundary between water, bridge, road, and land in the lower third of the frame. Never fill a water foreground with an oversized land terrace polygon.
4. **Tree Trunk-to-Crown Ratio & Silhouette**: Measure, per tree group: total height, crown width : height (flatness), exposed trunk share of height, and crown droop (0 = upright, 1 = hanging). Describe trees by these numbers, not by species names.
5. **Background Ridge Slope & Aspect Ratio**: Measure horizontal width vs. vertical rise of background hills in pixels; distinguish broad gentle foothills (`rise : span < 1 : 5`) from steep crags instead of placing high-amplitude parabolic cones.

## 1. Analytical Diagramming Before 3D (Paul Laseau & Mark Garcia)
Draw 5 separate 2D layers directly on the painting (`diagram` in `spec.json` → `diagram_on_painting.png`) before estimating `[u, v]` coordinates:
1. **Contours & Datum (`contours[]`)**: Trace `terrace_edge` (retaining wall lips), `water_edge` (shorelines), `ridge` (background crests), and `foreground` ground limits.
2. **Depth Layers & Occlusion**: Order planes into foreground frame, midground fabric, primary landmark crown, and distant atmospheric ridges.
3. **Sightlines & Landmarks (`sightlines[]`, `landmark_markers[]`)**: Mark base pixel and apex pixel of every primary landmark; trace visual corridors from viewer and along streets.
4. **Circulation & Level Changes**: Trace visible paths, stair slits, ramps, and bridges across level breaks.
5. **Urban Fabric & Ridge Grain (`fabric_zones[]`)**: Bound continuous building blocks (`buildings`), green bands (`foliage`), and unbuilt negative spaces (`void`), and assign `ridge_dir_deg` arrows parallel to contours or shorelines.

## 2. Eight Canonical Architecture & Urbanism Rules

1. **Form, Space & Order (Francis D.K. Ching)**
   - Lock horizontal **Datum** lines (water level, terrace retaining walls, continuous eave bands) before placing single buildings.
   - Enforce **Massing Hierarchy**: primary landmarks must exceed ordinary fabric in height and footprint; never let random houses rival a monument.
   - Maintain **Axis** alignment between approach streets/stairs and landmark focal faces.

2. **Urban Legibility (Kevin Lynch — *The Image of the City*)**
   - Define all 5 elements explicitly in `spec.json`: **Paths** (`streets`), **Edges** (retaining walls, shorelines), **Districts** (`terraces` / `building_rules`), **Nodes** (squares, stair landings, bridgeheads), and **Landmarks** (`landmarks`).
   - Connect every Path end to end; never leave dead-end isolated terraces.

3. **Serial Vision & Townscape (Gordon Cullen — *Townscape*)**
   - Compose the walk route as a sequence of visual events: **Approach** (foreground orchard/quay) → **Deflection / Occlusion** (wall or cypress screen hides summit) → **Framing** (gap or alley frames tower) → **Reveal** (open terrace/plaza) → **Summit** → **Lookback Panorama** (descending rooflines over valley/water).
   - Never place pedestrian viewpoints inside foliage spheres or closer than `1.5 m` facing a blank wall.

4. **Figure-Ground & Positive Void (Colin Rowe — *Collage City* & Giambattista Nolli)**
   - Carve **positive shaped urban voids** (streets, plazas, gardens in `no_build_zones[]`) out of continuous solid street-wall poché (`gap_m: [0.0, 0.3]`, `gap_prob: 0.0`).
   - Prohibit scattered isolated boxes floating in empty white ground.

5. **Pattern Language for Slope & Street Edge (Christopher Alexander)**
   - **Terraced Slope (#169) & Bench Depth Ratio**: Follow curved contour polygons; keep hillside terrace bench depth compact (`14–22 m`, fitting 1 lane + 1–2 house depths) with `4.5–6.5 m` tier rise (`25%–40%` grade) so lower roofs and trees visually overlap upper retaining walls instead of exposing wide flat lawns. Grade outer site edges smoothly into natural hillside skirts.
   - **Cascading Roofs (#116) & Street-Wall Alignment**: Align row houses flush with their street/contour tangent so party walls meet cleanly without sawtooth overlap rejections; hide hillside lanes behind down-slope roof ridges rather than exposing elevated boardwalks across bare grass.
   - **Main Entrance (#110) & Arcade (#119)**: Orient primary doorways toward the street or quay; keep street-level ground floor readable.
   - **Positive Outdoor Space (#106) & Staircase as Stage (#66)**: Treat landings and stairs as social spines aligning with view corridors.

6. **Urban Morphology & Primary Elements (Aldo Rossi, Saverio Muratori, Gianfranco Caniggia)**
   - Build Monuments/Landmarks as articulated tectonic **Primary Elements** (`parts[]` joined via `on_face` and `align`: nave, west facade, pitched aisle, stout belfry shaft, open bell chamber, arcade), never a single flat box.
   - Build Residential Tissue from narrow-bay repeatable modules sharing continuous party walls and consistent roof pitch.
   - Anchor sloped buildings with distinct stone plinths (`base - foot > 0.4 m`) matching retaining wall material.

7. **Urban Space Proportion & 3D Sightlines (Rob Krier & Camillo Sitte)**
   - Target enclosed street **Height-to-Width (`H/W`)** ratios: hillside lanes `1:1` to `2:1`; waterfront quays `1:1.5` to `1:3`.
   - Enter plazas off-center (`Sitte`) so the landmark reads obliquely in perspective rather than blocking the axis dead-on.
   - **3D Sectional Sightlines vs 2D Clear-Cuts**: On sloped terrain, protect landmark visibility via a **3D elevation sightline cone** (`kind: "sightline_cone"`, capping roof/tree top heights below the viewer-to-landmark ray) rather than bulldozing an empty 2D grass strip down the middle of the town; reserve 2D `no_build_zones` (`plaza`, `garden`, `foreground_void`) for genuine plazas, canals, and unbuilt foreground orchards.
   - **Human-Level Painter Camera & Diagram Lock**: Constrain painter camera height near ground/terrace eye level (`+1.5..+15 m` + vertical shift `cy_offset`, never high-altitude drone top-down), and verify that projected 3D contours/ridges match 2D `diagram` pixel lines within `6%` of image height.

8. **Provenance Honesty (`WORKFLOW.md`)**
   - Tag every visible element `原画可见`, inferred geometry `根据原画推断`, and back-street/off-canvas completions `新增设计`. Never invent ungrounded foreground obstructions.

## 3. Specialized Book-Grounded Domain Skills & Quantitative Audit

Load the matching specialized skill when designing or auditing specific scales, and always run the deterministic metric auditor after compiling:

1. **[urban-tissue-typology](../urban-tissue-typology/SKILL.md)** (Caniggia & Maffei, Firley & Deupi, Alexander `#31–#169`):
   - Use for 4-stage route morphogenesis (`Matrix → Planned → Connecting loop → Break-through`), `14–25 m` pertinent parcel strips, corner lot mutations, residential archetypes (use them only to sanity-check measured ratios; measured numbers from §0 always win), and multi-part `landmarks.parts[]` scaling.
2. **[street-enclosure-townscape](../street-enclosure-townscape/SKILL.md)** (Ashihara *Exterior Design* & *The Aesthetic Townscape*, Jacobs *Great Streets*, Cullen *Townscape*):
   - Use for street cross-section `D/H` (`0.4–2.0`) and `W/D` (`≤ 1.0` commercial), `20–25 m` rhythm module, `45° / 27° / 18°` landmark elevation angles, primary vs. secondary contour geometry split, doorway/tree cadence, `12°–28°` vista deflection, and `walk_0..3` / `lookback` camera choreography.
3. **[town-scale-3d-generation](../town-scale-3d-generation/SKILL.md)** (*Extend3D* CVPR 2026 & Alexander Construction `#119–#249`):
   - Use for coupled unseen-70% block completion, 3-band LOD (`< 15 m` true parallax geometry vs. orthographic single-wall watercolor textures), and minimum structural member thicknesses (`≥ 0.15–0.40 m` anti-cardboard thresholds).
4. **Deterministic Quantitative Audit (`audit_architect_layer.py`)**:
   - Run `C:\Users\archi\AppData\Local\Programs\Python\Python312\python.exe .agents/skills/architect-layer/scripts/audit_architect_layer.py coldstart/<city>` to score `D/H` enclosure, pertinent-strip lawn sprawl, landmark `18°–27°` elevation angle, party-wall `W/D`, and Cullen path deflection (`target ≥ 80 / 100`).
