---
name: street-enclosure-townscape
description: Design and audit street cross-sections (D/H, W/D), positive outdoor space, primary/secondary facade contours, doorway/tree cadence, and serial-vision walk cameras using quantitative rules from Yoshinobu Ashihara, Allan B. Jacobs, and Gordon Cullen. Use when authoring, refining, or reviewing streets, building_rules, landmarks, or walk viewpoints in spec.json or masterplan.json.
---

# Street Enclosure & Townscape Metrics (`street-enclosure-townscape`)

Apply these rules in **ASD-STE100** form (active voice, one rule per statement, exact numeric bounds) whenever you author or audit `streets[]`, `building_rules[]`, `landmarks[]`, `terraces[]`, or `walk` in `spec.json` and `masterplan.json`. Read [ashihara-jacobs-cullen-metrics.md](references/ashihara-jacobs-cullen-metrics.md) for book page citations and historical measured benchmarks.

---

## 1. Street Cross-Section Ratios: `D/H` and `W/D` (Ashihara & Jacobs)

Define `D` as clear wall-to-wall street width (`width_m + 2 * setback_m`), `H` as flanking eave height, and `W` as individual building frontage bay width (`bay_m`).

| Street Typology | `kind` / Context | Clear Width `D` (m) | Eave Height `H` (m) | Target `D/H` | Target `W/D` | `setback_m` / `gap_m` | Ground Interface |
|---|---|---|---|---|---|---|---|
| **Hillside / Medieval Lane** | `lane`, `stair` | `2.2–3.6` | `5.2–9.5` | `0.35–0.75` | `1.20–2.20` | `0.0–0.2` / `[0.0, 0.2]` | `wall` + stone plinth |
| **Town Main Street** | `street` (commercial/mixed) | `4.8–8.5` | `6.5–12.0` | `0.65–1.15` | `0.55–0.95` | `0.0–0.3` / `[0.0, 0.25]` | `wall` or `eave` |
| **Portico / Arcade Street** | `street` (`arcade`) | `7.5–13.5` (walkway `3.0–5.0`) | `8.5–15.0` (arcade `4.5–6.0`) | `0.70–1.10` | `0.50–0.85` | `0.0` / `[0.0, 0.15]` | `arcade` (bay `3.5–5.5 m`) |
| **Canal Fondamenta** | `street` + `water` (minor) | `10.0–24.0` (quay `2.8–6.5` + water) | `8.0–15.0` | `1.10–2.20` | `0.30–0.65` | `0.0–0.4` / `[0.0, 0.25]` | `wall` + water steps |
| **Grand Waterfront / Canal** | `water` (major basin/canal) | `24.0–60.0` | `10.0–18.0` | `2.00–3.30` | `0.15–0.35` | `0.0–0.5` / `[0.0, 0.30]` | `wall` / `arcade` + poles |
| **Post-Road & Bridge** | `street` / `bridge` | `3.5–6.5` (bridge `2.8–4.8`) | `4.5–7.5` (bridgeheads) | `0.80–1.50` | `0.70–1.10` | `0.0–0.4` / `[0.0, 0.35]` | `eave` + `0.95 m` railing |

### Mandatory Cross-Section Rules
- Keep ordinary town streets inside `0.4 ≤ D/H ≤ 2.0`. Flag any non-waterfront street with `D/H > 3.5` as unenclosed sprawl.
- Maintain continuous street-wall frontage coverage `≥ 60%` along `row` streets (hard fail below `35%`).
- Set shopfront/townhouse bay ratio `W/D ≤ 1.0` on commercial streets (`5.0–8.5 m` wide) to create brisk pedestrian rhythm. Subdivide any building wider than `12 m` into `4.5–6.5 m` bays.
- Enforce continuous party walls (`gap_m: [0.0, 0.25]`, `gap_prob ≤ 0.10`) in medieval, hillside, and canal cores; never exceed `gap_m = 0.8 m` inside urban blocks.

---

## 2. P/N Space, `20–25 m` Module, Elevation Angles & M1/M2 Contours (Ashihara)

### 2.1 Positive (`P`) vs. Negative (`N`) Outdoor Space
- Bound every plaza and terrace from the perimeter inward (`P-space`) with continuous building walls, retaining lips, or arcades.
- Prohibit isolated point boxes floating on open grass (`N-space`). Keep unbuilt bare-ground ratio `≤ 72%` on every non-orchard, non-plaza walkable terrace (Caniggia pertinent-strip rule).
- Size enclosed squares inside Camillo Sitte's balance band `1.0 ≤ D/H ≤ 2.0` (`width_m = 12–32 m` for `8–16 m` monuments).

### 2.2 The `20–25 m` External Rhythm Module ("One-Tenth Theory")
- Scale exterior rooms to `8–10×` interior room dimensions (`2.7 m × 8..10 = 21.6–27.0 m`), matching the `21–24 m` maximum face-recognition distance.
- Insert a spatial event every **`20–25 m`** along any street: a deflection bend, stair landing, pocket court, bridgehead, bay setback, or material change.

### 2.3 Landmark Elevation Angle Law (`45° / 27° / 18°`) & Overlook Pitch (`8°–10°`)
- Place detail-reading street viewpoints at `D/H ≈ 1.0` (**`45°` elevation**) where window mullions, eaves, and masonry texture dominate.
- Place plaza/monument viewpoints at `D/H ≈ 2.0` (**`27°` elevation**, $\tan \theta = 1/2$) so the entire landmark facade plus a sky margin fits inside the upper `40°` visual cone.
- Calibrate painter overview and town-composition viewpoints near `D/H ≈ 3.0` (**`18°` elevation**, $\tan \theta = 1/3$) so the primary landmark commands surrounding roofs and background ridges together.
- Tilt high-terrace `lookback` cameras downward by **`8°–12°`** (Higuchi/Ashihara `8°–10°` optimal overlook center) from human eye height (`+1.5 m`).

### 2.4 Primary vs. Secondary Contours → M1/M2 Geometry & Texture Split
Ashihara proves that a projection of depth $p$ hides the primary wall up to distance $2p$ at a `27°` viewing angle (`3p` at `18°`). Map facade elements strictly by projection depth $p$:

| Contour Class | Architectural Elements | Projection $p$ | Pipeline Target (M1 vs. M2) | Rule |
|---|---|---|---|---|
| **Primary Contour (1st)** | Structural outer walls, party-wall steps, roof pitches (`22°–30°`), stone plinths, landmark `parts[]` (nave, aisle, belfry, lantern) | Massing envelope | **M1 Whitebox Geometry** (`spec.json`) | Lock 100% in M1; never fake massing silhouettes with flat textures. |
| **Ordered Secondary (2nd-Geo)** | Deep eaves (`eave_m ≥ 0.35`), porticos/arcades, balconies, market stalls, bridge railings, mooring poles | `p ≥ 0.35 m` | **M1/M2 True Parallax Geometry** | Model as 3D geometry so 2 m lateral walking produces real occlusion parallax. |
| **Surface Secondary (2nd-Tex)** | Window frames, 30-slat shutters, flat shop signs, cornice bands, plaster stains, masonry joints | `p < 0.15 m` | **M2 Orthographic Wall UV Texture** | Paint into per-wall orthographic watercolor textures; prohibit chaotic protruding signs (`p > 0.6 m`) that destroy the 1st contour. |

---

## 3. Street-Wall Cadence, Openings & Trees (Allan B. Jacobs)

- **Doorway Cadence**: Place `20–27` doorways per `100 m` per side (`3.7–5.0 m` spacing) on main/market streets, and `15–22` doorways per `100 m` (`4.5–6.5 m` spacing, `1` door per row bay) on residential lanes.
- **Cross-Street Permeability**: Provide a cross-lane, stair slit, or public passage at least every `60–90 m`; never build unbroken blind block walls longer than `60 m`.
- **Window-to-Wall Ratio & Relief**: Target `18%–32%` facade opening area using vertical windows (`H:W = 1.6:1` to `2.2:1`) with `0.15–0.30 m` sill/shutter relief.
- **Height Harmony**: Limit adjacent ordinary row houses to `≤ 1 storey` difference (`≤ 3.2 m` eave step); reserve `> 1.5×` height jumps exclusively for `landmarks[]`.
- **Street Tree Cadence**: Space street or canal trees at **`4.5–7.6 m`** (`15–25 ft`) for continuous canopy enclosure (`≤ 9.0 m` max on boulevards), continuing right up to intersections (`≤ 5 m` from corners).
- **Exterior Stairs**: Keep stair slope `≤ 32°` (`rise 0.14–0.17 m`, `tread 0.28–0.34 m`) and insert a `≥ 1.5 m` flat landing at every street junction and every `3.5–4.5 m` of vertical climb.

---

## 4. Serial Vision, Deflection & Camera Choreography (Gordon Cullen)

### 4.1 Path Geometry Rules (`Existing View → Emerging View`)
- **Prohibit Gun-Barrel Straight Streets**: Never lay out a zero-deflection straight street longer than **`45 m`** (audit hard limit **`60 m`**).
- **Deflection Angle (`12°–28°`)**: Bend streets by `12°–28°` every `20–40 m` so an oblique gable wall, arcade pier, or belfry closes the axis (`Closed Vista`) while hinting at hidden space beyond (`Anticipation`).
- **Pinch-Point / Narrowing**: Compress alley width to **`2.2–3.5 m`** (`D/H = 0.4–0.7`) immediately before entering a plaza or waterfront quay (`D/H = 1.2–2.2`), and enter squares **off-center** (Sitte rule).
- **Connectivity**: Connect every street into a continuous pedestrian graph (`≤ 1` intentional cul-de-sac court per town; zero isolated terrace paths).

### 4.2 Walk Viewpoint Selection Rules (`walk_0..3` & `lookback`)
Place pedestrian cameras at `+1.55 m` eye height with `≥ 1.5 m` wall clearance, `< 15%` foreground ray occlusion within `2.5 m`, and zero tree-sphere intersections:
1. **`walk_0` (Here & There Threshold, `0%–12%` route)**: Frame the distant landmark (`14°–22°` elevation) through foreground tree trunks, an archway, or a bridgehead.
2. **`walk_1` (Deflected Enclosure, `28%–45%` route)**: Stand inside a tight lane (`D/H = 0.5–1.1`) `12–25 m` before a `12°–28°` bend or stair flight where flanking eaves crop the sky and an `Incident` (tower tip, chimney, cypress) peaks above roofs.
3. **`walk_2` (Pinch-Point Reveal, `60%–80%` route)**: Position `3–8 m` before a throat opening into an upper street, bridge crest, or square so dark foreground walls contrast with sunlit `Emerging View` space.
4. **`walk_3` (Oblique Monument Parvis, `90%–100%` route)**: Stand off-axis in the destination plaza at `D/H = 1.5–2.5` (`22°–33°` elevation) to capture articulated landmark `parts[]` in three-quarter light.
5. **`lookback` (Change-of-Level Panorama)**: Stand `1.5–2.5 m` behind an upper terrace parapet lip, aim down-slope at `-8°` to `-12°` pitch, and truncate midground roadbed behind lower cascading roofs, water, and distant ridges.

---

## 5. Quantitative Audit Command

Run the read-only architectural audit on any compiled cold-start city before accepting `spec.json`:

```powershell
C:\Users\archi\AppData\Local\Programs\Python\Python312\python.exe .agents/skills/architect-layer/scripts/audit_architect_layer.py coldstart/<city>
```
