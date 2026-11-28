---
name: town-scale-3d-generation
description: Govern out-of-view town expansion (M1 unseen 70% completion), close-up 3D tectonic geometry versus orthographic watercolor facade texture splitting (M2 < 15 m street skin), and minimum structural member thicknesses from Extend3D (CVPR 2026) and Alexander's Construction patterns (#119, #158, #160, #168, #205–#249). Use when expanding single paintings into walkable 3D towns, designing procedural building/street generators, generating orthographic facade textures, or auditing close-up street shots for paper-thin artifacts and 30 FPS compliance.
---

# Town-Scale 3D Generation & Tectonic Split (`town-scale-3d-generation`)

Apply these engineering rules when compiling unseen urban fabric (`M1`) or building close-up street geometry and watercolor skins (`M2`). Follow **ASD-STE100**: use active voice, state one rule per item, and enforce the exact metric thresholds below. For extracted paper benchmarks, equations, and book page citations, read [references/extend3d-and-tectonics.md](references/extend3d-and-tectonics.md).

## 1. Out-of-View Town Expansion Rules (`M1` Unseen 70% Completion)

Translate the empirical findings and failure modes of *Extend3D* (Yoon et al., CVPR 2026, §§4–6, Tables 2–6) into deterministic geometric compilation:

1. **Lock Metric Structural Priors Before Expanding (`L_SS` Anchor Rule)**:
   - Calibrate camera parameters (`RMS < 5%` image width) and raycast visible `terraces[]`, `water[]`, and `landmarks[]` anchors before generating unseen blocks (`Extend3D` Tab. 5: omitting structural initialization collapses geometric `F-score` from `0.693` to `0.261` and causes vanishing floors).
   - Clamp every building base to a continuous walkable `terrace` or sloped `plinth` skirt (`base - foot ≥ 0.40 m` on slopes; zero floating footprints).
2. **Couple Unseen Blocks via Shared Street & Datum Overlaps (`d ≥ 4` Coupling Rule)**:
   - Prohibit sequential tile-by-tile outpainting, which produces visible block seams and broken water/shoreline edges (`SynCity` failure mode, `Extend3D` §2, §5.3).
   - Couple off-canvas `新增设计` blocks (`70%` unseen area) directly to `原画可见` / `根据原画推断` foreground zones by extending continuous shoreline/contour polylines, snapping street endpoints within `< 0.03 uv` (`≤ 0.05 m`), and mirroring `14.0–25.0 m` pertinent strips across shared streets (`Extend3D` Tab. 4: dense overlap `d = 4–8` eliminates local structural distortion seen at `d = 2`).
3. **Refine Occluded Zones via Conservative Iterative Deltas (`Under-Noising` Rule)**:
   - Complete occluded/back-street zones in `≤ 2` read-only VIGA verification rounds, applying `≤ 3` quantitative deltas (`metres / uv / degrees / #hex`) per round while locking validated foreground anchors (`Extend3D` Tab. 6: conservative `t_noise = 0.6 < t_start = 0.8` reaches `F-score 0.680`, whereas aggressive `0.8 / 0.8` re-noising destroys structure to `0.378`).
4. **Enforce Metric Typology Priors Against Vanishing-Point Foreshortening**:
   - Never extrapolate raw monocular depth or perspective pixel widths into deep street recession (`Extend3D` §6 p.5899: street-level vanishing points cause severe `x/y` scale mismatch).
   - Override foreshortened background depth with explicit typological bounds (`bay_m: 4.5–8.0 m`, `depth_m: 7.5–16.0 m`, `storey_h_m: 2.8–4.2 m`) along the calibrated UV street graph.

## 2. Three-Band LOD & Geometry-vs-Texture Split (`M2` Street Skin)

Decouple 3D structural geometry from 2D surface appearance (`Extend3D` Tab. 5: appearance optimization boosts `PSNR 13.8 → 20.4` but degrades geometric `CD` if allowed to warp meshes). Enforce this three-band split to sustain **`≥ 30 FPS` at `1280×720`** on `1 GiB` `gl_compatibility` integrated GPUs:

| Viewing Band | Distance from Eye | 3D Mesh Geometry Scope | Texture / Shader Scope | Prohibited Failure Modes |
| :--- | :--- | :--- | :--- | :--- |
| **Band A: Close-Up Street** | **`0.0 – 15.0 m`** (incl. `2.0 m` lateral walk & turn check) | Build true 3D geometry for **every member with relief/overhang `≥ 0.15 m`**: sloped `plinth`, `arcade` / `shopfront eave`, stout columns + brackets, open `stair`s, bridges, balconies, deep window reveals/shutters (`≥ 0.20 m`), awnings, boats, mooring poles. | Map **orthographic single-wall watercolor elevations** (`aspect-matched` to `bay_m` or `1.8 m` post module); fade outer `0.15–0.30 m` UV margins into base wall `#hex` to hide corner seams; keep img2img/SDEdit denoise `≤ 0.35–0.55`. | Zero oblique painter-camera projection on `< 15 m` walls (causes `2 m` parallax smearing and baked tree-branch ghosts); zero high-noise (`t ≥ 0.8`) SDEdit wash-out. |
| **Band B: Midground Fabric** | **`15.0 – 30.0 m`** | Keep watertight building massing, pitched roofs with `eave_m` overhang, sloped stone `plinth`s, retaining walls, and multi-part `landmarks.parts[]`. Cull sub-`0.20 m` brackets/shutters. | Apply tiled/template orthographic facade washes + warm/cool soft watercolor diffuse lighting + paper-grain shader. | Zero unplinthed floating boxes; zero unshaded flat `#FFFFF0` overexposed faces (keep median luminance within `±0.12` of painting). |
| **Band C: Far & Painter View** | **`> 30.0 m`** & Sky Band | Keep low-poly district silhouettes, layered `ridges[]`, and `ALPHA_SCISSOR` + spherical-normal canopy clumps (avoid deep alpha overdraw). | Use painter-camera projection where visible + 3-stop watercolor sky dome + dedicated distant mountain/sky matte layer. | Zero multi-layer translucent foliage overdraw dropping `720p` below `30 FPS`; zero bare procedural grey horizon. |

## 3. Minimum Tectonic Member Dimensions (Anti-Cardboard Rules)

Eliminate paper-thin `0 m` planes (`纸片感`) in Band A (`< 15 m`) by enforcing Christopher Alexander's Construction and Building-Edge dimensions (`#119, #158, #160, #168, #205–#249`):

| Tectonic Element | Representation (`< 15 m`) | Hard Metric Bounds | Alexander Pattern & Engineering Rule |
| :--- | :--- | :--- | :--- |
| **Thickened Street Edge / Arcade / Shop Eave** | **True 3D Geometry** | Public `arcade` clear depth **`2.10–2.40 m`** (`≥ 7 ft`); compact `shopfront eave` **`1.20–1.80 m`** (`1.40 m` on `A.quay`); gallery/balcony **`≥ 1.80 m`** (`6 ft`). Keep soffit edge low at **`2.70–3.40 m`**; cap through-building arcade tunnels at **`≤ 7.60 m`** (`25 ft`). | `#119 Arcades`, `#160 Building Edge`, `#167 Six-Foot Balcony` — creates habitable shadow band and walkable wet-weather shelter. |
| **Plinth & Raised Ground Slab** | **True 3D Geometry** | Level-street slab step **`+0.15–0.23 m`** (`6–9 in`) above pavement (flush `0.0 m` inside open shops); sloped stone `plinth` skirt **`0.40–2.50 m`** below lowest floor corner; wall base toe thickening `+0.06–0.12 m`. | `#168 Connection to the Earth`, `#211 Thickening the Outer Walls`, `#215 Ground Floor Slab` — anchors walls into terrain. |
| **Freestanding Columns & Posts** | **True 3D Geometry** | Masonry/arcade column width or diameter **`0.30–0.40 m`** (`12–16 in`); heavy timber gallery post **`0.18–0.30 m`**. **Prohibit `< 0.15 m` (`< 6 in`) stick posts**. Step bay spacing wider on GF (`1.80–3.60 m`) than upper galleries (`1.20–2.40 m`). | `#212 Columns at the Corners`, `#213 Final Column Distribution`, `#216 Box Columns`, `#226 Column Place` — thin `< 6 in` posts read as brittle wires. |
| **Column Capitals, Gussets & Arch Spandrels** | **True 3D Geometry** | Corner bracket / diagonal brace / capital depth **`0.20–0.35 m`** (`8–14 in`) at every post-to-beam junction, or arch soffit ring thickness **`≥ 0.25 m`**. | `#227 Column Connection` — eliminates harsh `90°` stick-on-box joints and transfers visual load smoothly. |
| **Exterior Open Stairs & Landings** | **True 3D Geometry** | Clear stair width **`1.20–2.40 m`**; riser `0.15–0.18 m`, tread `0.28–0.32 m` (`pitch ≤ 35°`); solid stepped stringer/cheek wall thickness **`≥ 0.20 m`**; landing depth **`≥ 1.20 m`**. | `#158 Open Stairs` — build as solid stepped masonry/timber masses open directly to the street without ground doors. |
| **Sitting Walls, Parapets & Door Benches** | **True 3D Geometry** | Quay/terrace sitting wall height **`0.40–0.45 m`** (`16 in`) and top width **`0.30–0.40 m`** (`≥ 12 in`); bridge/drop guard parapet height **`0.90–1.05 m`**, thickness **`0.20–0.30 m`**; front-door bench `0.42 m` high × `0.40 m` deep. | `#242 Front Door Bench`, `#243 Sitting Wall` — doubles as edge barrier and social seating without blocking views. |
| **Roof Eaves, Fascia & Ridge Caps** | **True 3D Geometry** | Overhang `eave_m`: **`0.35–0.65 m`** (Mediterranean/port) or **`0.65–1.20 m`** (East Asian eave); fascia/verge board thickness **`0.12–0.18 m`**; ridge tile / chimney cap relief **`0.15–0.25 m`** (`chimney` shaft `0.45–0.70 m` wide). | `#116 Cascade of Roofs`, `#220 Roof Vaults`, `#232 Roof Caps` — prevents razor-sharp `0 m` polygon roof edges against the sky. |
| **Window/Door Reveals & Surrounds** | **Hybrid** (`≥ 0.15 m` 3D on hero `< 10 m` fronts; painted shadow beyond) | Hero `< 10 m` openings: recess jambs **`0.20–0.30 m`** (`10–12 in`, splayed `50°–60°` inside) with **`0.10–0.20 m`** thickened exterior stone/stucco frame surround. Standard row walls: paint crisp ambient-occlusion reveal shadows into orthographic texture. | `#223 Deep Reveals`, `#224 Low Doorway`, `#225 Frames as Thickened Edges` — eliminates flat sticker-window look. |
| **Fine Trim, Small Panes & Paving Cracks** | **Orthographic Texture / Shader Only** | Paint **`12–25 mm` (`0.5–1.0 in`)** batten/mullion trim, small window panes, lapped board lines, and **`25 mm` (`1 in`)** grass-filled stone paving joints directly in textures; **never tessellate sub-`0.08 m` details as 3D meshes**. | `#234 Lapped Outside Walls`, `#239 Small Panes`, `#240 Half-Inch Trim`, `#247 Paving with Cracks`, `#248 Soft Tile and Brick`, `#249 Ornament`. |
