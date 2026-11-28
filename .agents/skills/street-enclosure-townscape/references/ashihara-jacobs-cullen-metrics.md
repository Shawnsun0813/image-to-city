# Primary-Source Metrics: Ashihara, Jacobs & Cullen

All figures and formulas below come directly from the four scanned reference books in `docs/references/`. Use these benchmarks to calibrate `spec.json`, `masterplan.json`, and `audit_architect_layer.py`.

---

## 1. Yoshinobu Ashihara — *Exterior Design in Architecture* (`外部空间设计`)

- **Positive (`P`) vs. Negative (`N`) Space (Book pp. 13–15, Figs. 1-17A/B; PDF `p_018–020`)**:
  - `P-space` establishes an outer perimeter frame first and orders space centripetally inward ("pouring water into a cup", e.g., walled Italian hill towns Asti and Perugia).
  - `N-space` expands centrifugally outward around isolated sculptural objects ("spilling water on a table"). A single detached box creates `N-space`; two or more aligned walls begin mutual interference and enclosure.
- **Visual Cone & Elevation Angle Law (Book pp. 27–28, Figs. 2-1A/B; PDF `p_032–033`, citing Märtens, Blumenfeld, Hegemann & Peets, Zucker)**:
  - Normal human vertical field of view spans `60°` (`40°` above horizon, `20°` below); foveal fixation spans `1°`.
  - **`D/H = 1.0` (`45°` elevation)**: Inflection point of spatial quality; height balances width. Below `D/H = 1.0`, walls interfere strongly and force attention onto facade openings, material grain, and sun angle.
  - **`D/H = 2.0` (`27°` elevation, $\tan \theta_1 = 1/2$)**: Optimal distance to perceive a **single building as a complete monument** with sky margin above its cornice (`40° - 27° = 13°` sky band).
  - **`D/H = 3.0` (`18°` elevation, $\tan \theta_2 = 1/3$)**: Optimal distance to read a **landmark grouped with surrounding urban fabric and background ridges**.
  - **`D/H > 4.0` (`< 14°` elevation, Book p. 30; PDF `p_035`)**: Mutual spatial enclosure dissipates.
- **Plaza Enclosure Band (Book p. 30; PDF `p_035`, citing Camillo Sitte)**:
  - Minimum plaza width equals principal building height (`D/H = 1.0`); maximum width never exceeds twice building height (`D/H = 2.0`). `1.0 ≤ D/H ≤ 2.0` yields the most compact, balanced civic room.
- **One-Tenth Theory & `20–25 m` External Module (Book pp. 31–34, Figs. 2-4, 2-6; PDF `p_036–039`)**:
  - Exterior dimensions require `8–10×` interior room dimensions: a `4.5-tatami` intimate room (`2.7 m × 2.7 m`) scales to **`21.6–27.0 m`** (`70–80 ft`), matching maximum human face-recognition range.
  - Apply a **`20–25 m` (`80 ft`) coordinate module**: introduce a recessed court, shopfront rhythm shift, wall projection, paving texture shift, or level step every `20–25 m` (e.g., Komazawa Olympic Park `21.6 m` axis bays).

---

## 2. Yoshinobu Ashihara — *The Aesthetic Townscape* (`街道的美学`)

- **Historical `D/H` Progression (Book pp. 35, 164–165; PDF `p_039, p_168–169`)**:
  - Italian medieval walled streets: **`D/H ≈ 0.5`**; Renaissance ideal (Leonardo da Vinci): **`D/H = 1.0`**; Baroque avenues: **`D/H = 2.0`**; daylight apartment planning: **`D/H ≈ 1.5`**.
- **Primary (`1st`) vs. Secondary (`2nd`) Contours (Book pp. 56–59, Figs. 46–47; PDF `p_060–063`)**:
  - **Primary Contour**: Permanent masonry/structural building mass and cornice silhouette (dominant in Italian, Greek, and Parisian streets).
  - **Secondary Contour**: Protruding signs, awnings, shutters, and temporary attachments.
  - **Geometric Occlusion Formula (Book p. 57; PDF `p_061`)**: A side projection of `p = 1.0 m` blocks the primary wall until `2.0 m` away at `27°` ($\tan 27^\circ \approx 1/2$) and `3.0 m` away at `18°`. Ordered rhythmic fixtures (uniform arcades, gas lamps) merge into the Primary Contour; chaotic projections destroy street legibility.
- **Overlook Pitch Law (Book pp. 67–68, Figs. 56–57; PDF `p_071–072`, citing Dreyfuss & Tadahiko Higuchi)**:
  - Standing natural gaze tilts **`10°` downward** (`15°` seated). Empirical tests at Tokyo Tower (`150 m` / `250 m`) and Mt. Hakodate confirm **`8°–10°` downward pitch** as the optimal panoramic `lookback` angle from `+1.5 m` eye height.
- **Concave vs. Convex Waterfronts (Book pp. 156–157, Figs. 25–26; PDF `p_160–161`)**:
  - Curve shorelines **inward (concave bay / inner bend)** so pedestrian sightlines cut across water, shoreline edge, and flanking facades simultaneously ("negative-corner space of water", e.g., Nice Promenade). Convex bends throw sightlines out into empty water.
- **Measured `D/H` and `W/D` Table (Book pp. 166–168, Table 1; PDF `p_170–172`)**:
  - Street vitality requires both `D/H ≤ 1.0` and **frontage-bay-to-street-width `W/D ≤ 1.0`** (subdivide wide facades so `W/D < 1`):
    - **Yokohama Chinatown**: `D = 8.5 m`, `W ≈ 5.0 m` → **`D/H = 0.8`, `W/D = 0.9`**.
    - **Yokohama Motomachi**: `D = 8.0 m` (`11.6 m` with `1.8 m` ground setbacks), `W = 5.0–6.0 m` → **`D/H = 0.7`, `W/D = 0.9`**.
    - **Yokohamabashi Arcade**: `D = 7.0 m`, 2-storey timber shops `W = 2.7–3.6 m` → **`D/H = 1.0`, `W/D = 0.5`**.
    - **Paris Rue Saint-Honoré**: `D = 8.0 m` + `2 × 1.8 m` recessed ground arcade = `11.6 m`.

---

## 3. Allan B. Jacobs — *Great Streets* (`伟大的街道`)

### 3.1 Measured Historical Street Cross-Sections (`1" = 50'` / `1:600` Drawings)

| Street & City | Book Pages (PDF) | Total `D` (m) | Storeys / `H` (m) | `D/H` | Bay `W` (m) | Doorway Spacing | Key Section Details |
|---|---|---|---|---|---|---|---|
| **Via dei Giubbonari**, Rome | pp. 18–25 (`ch2` pp. 1–8) | `4.9–5.2` (`16–17'`) | `3–5F` / `18.3–19.0` | `0.26–0.28` | `8–12` | **`4.8 m`** (`15'`, ~21/100m/side) | `<300 m` curved lane; flared plaza ends (`15.2 m`) |
| **Via dei Coronari**, Rome | pp. 134–135 (`part2_1` pp. 6–7) | `5.8` (`19'`) | `4–5F` / `15.0–18.0` | `0.32–0.39` | `7–11` | **`4.0 m`** (`13'`, ~25/100m/side) | Curbless paving; slight facade jogs; pocket square at `1/4` length |
| **Via dei Greci**, Rome | p. 277 (`part4_1` p. 12) | `4.6` (`15'`) | `4F` / `13.7` (`45'`) | `0.33` | `7–10` | `4.5–6.0 m` | Short tight lane; non-oppressive despite `D/H = 0.33` |
| **Borgo Pio**, Rome | pp. 162–163 (`part2_mid` pp. 9–10) | `10.1` (`33'`) | `3–6F` (4F typ, `14 m`) | `0.72` | `11.4` (shop `5.5`) | **`3.8 m`** (`12.5'`, ~26/100m/side) | `300 m` length; `W/D = 0.55` shopfronts |
| **Strøget**, Copenhagen | pp. 18–27 (`ch2` pp. 1–10) | `11.6` (`38'`) | `3–5F` / `14.0–17.0` | `0.68–0.83` | `14.0` (`47'`) | **`4.8 m`** (`15'`) | `1060 m` spine linking 4 squares (`27.4 m` at Højbro Plads) |
| **Bologna Porticos** (`Zamboni` / `San Vitale` / `Castiglione`) | pp. 120–128 (`ch9` pp. 3–11) | `9.5–15.2` (`31–50'`) | `3–5F` / `13.0–17.0` | `0.65–1.05` | `8–14` | `4.5–6.5 m` | Roadway `5–7 m`; covered porticos `3–5 m` wide, `4.5–6.1 m` high, pier span `<7.6 m` |
| **Strada Nuova**, Venice | pp. 168–169 (`part2_mid` pp. 15–16) | `9.1` (`30'`) | `1–5F` (4F typ, `13.5 m`) | `0.67` | `12.7` (shop `6.0–7.5`) | `4.0–5.5 m` + orthogonal `calle` | Narrow `calle` (`<0.9–2.5 m`) intersect orthogonally |
| **Grand Canal**, Venice | pp. 60–71 (`ch4` pp. 1–12) | `45` (Rialto) to `58–61` (`190–200'`) | `2–5F` (4F typ, `14–18 m`) | `2.50–3.80` | `10–18` | Water steps + mooring poles per palazzo | 5-segment gentle reverse-"S" curve; shallow pitched red-pink tile roofs |
| **Achterburgwal / Looiersgracht**, Amsterdam | pp. 180–183 (`part2_end` pp. 3–6) | `22.9–26.2` (`75–86'`, water `8.2–12.2`) | `3–5F` + steep gable (`13–16 m`) | `1.45–1.85` | **`6.1–6.4`** (`20–21'`) | Multiple stoops/doors per `6.2 m` bay | Quays `7.0–7.3 m` each side; trees every **`6.1 m` (`20'`)**; humped bridges |

### 3.2 Universal Design Thresholds (Book pp. 269–301)
- **30° Oblique Sightline & `D/H` Limit (pp. 274–276)**: Most great streets fall inside **`D/H = 1.1–2.5`** (`H:D = 1:1.1` to `1:2.5`). At a `30°` oblique glance across a street, `H / oblique_distance ≥ 1:2` (`D/H ≤ 2.0`) gives strong spatial definition; below `1:5` (`D/H > 2.5` without dense trees), street definition fails. Absolute street width `> 137 m` (`450 ft`) destroys enclosure regardless of building height (p. 273).
- **Doorway & Intersection Cadence (pp. 282, 298)**: Best retail streets average **`1` shop door every `3.7 m` (`12 ft`, ~27 doors/100m)**; cross-streets or public passages occur at least every **`90 m` (`300 ft`)**.
- **Facade Articulation & Height Consistency (pp. 279–284)**: Articulate walls with `≥ 0.15 m` (`6 in`) cornice/belt projections and shuttered windows (`14` windows per `45 m` on Via Cola di Rienzo). Keep neighboring building heights within `1–2` storeys (`≤ 3` max), breaking silhouette only for churches or corner towers.
- **Tree Spacing & Street Lamps (pp. 290–291, 295)**: Plant deciduous canopy trees **`4.5–7.6 m` (`15–25 ft`)** apart (`9.0 m / 30 ft` max on 4-row boulevards) right up to street corners; keep pedestrian lamp posts **`≤ 4.5–6.0 m` (`15–20 ft`)** high.
- **Comfortable Pedestrian Density (p. 269)**: `3–8` people/min/meter of walkway width feels lively yet uncrowded (`< 2` feels empty; `> 13` causes congestion).

---

## 4. Gordon Cullen — *The Concise Townscape* (`简明城镇景观设计`)

- **Serial Vision: `Existing View` vs. `Emerging View` (Book pp. vii–viii, 1–4; PDF `p_007–008, p_016–019`)**:
  - Uniform straight roads cause rapid visual habituation. Split the walk into an `Existing View` ("Here") and an `Emerging View` ("There") revealed through sudden planar offsets, arches, and bends (8-frame model walk, Book p. 1).
- **Here & There / Netting (Book pp. ix, 13, 23, 166–167; PDF `p_009, p_028, p_038, p_181–182`)**:
  - Frame distant monuments, ships, or hills through foreground arches, colonnades, or tree trunks (`Netting`) to link near and far planes without exposing barren midground.
- **Closed Vista, Deflection & Anticipation (Book pp. 14, 27, 31, 33; PDF `p_029, p_042, p_046, p_048`)**:
  - Terminate straight segments with a `Block house` or angle the street (`Deflection`, `12°–28°`) so the terminal facade reads obliquely and stirs curiosity (`Anticipation`) about unseen space around the bend.
- **Punctuation, Narrows & Fluctuation (Book pp. 29–30; PDF `p_044–045`)**:
  - Compress lanes (`Narrows`, `2.2–3.5 m`) before squares (`Fluctuation` of wide-narrow-wide) so enclosure acts as grammatical punctuation between districts.
- **Projection/Recession & Incident (Book pp. 10, 28; PDF `p_025, p_043`)**:
  - Place a focal `Incident` (belfry, clock tower, bay window, vivid sign, lone cypress) on slightly recessed/projecting wall planes to anchor the eye along residential streets.
- **Change of Level & Sky Truncation (Book pp. viii–ix, 34, 159–161; PDF `p_008–009, p_049, p_174–176`)**:
  - Positions `Above datum` command panoramic authority; positions `Below datum` create sheltered intimacy. Use terrace parapet edges to cut (`Truncate`) cluttered midground slopes so the viewer leaps directly from foreground stone edge to cascading roofs, valley, and sky.
