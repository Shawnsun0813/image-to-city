# Extracted Metrics: Extend3D (CVPR 2026) & Alexander Tectonic Construction

All benchmarks, equations, limitations, and construction dimensions below are extracted verbatim or metrically converted from the project reference files in `docs/references/`.

---

## 1. Seungwoo Yoon, Jinmo Kim & Jaesik Park — *Extend3D: Town-Scale 3D Generation* (CVPR 2026, pp. 5892–5901)

- **Source file**: `docs/references/Yoon_Extend3D_Town-Scale_3D_Generation_CVPR_2026_paper.pdf` (10 pages, Seoul National University, Open Access CVPR 2026).

### 1.1 Core Pipeline & Quantitative Findings (`§§1–5`, pp. 5892–5899)

1. **Problem Diagnosed (`§1–§2`, pp. 5892–5894)**:
   - Object-centric 3D latent flow models (`Trellis`, `Hunyuan3D-2.1`, `TripoSG`) use fixed-size latent grids (`N³` sparse structure `Z_SS` + `[M]³ × R^l` structured latent `Z_SLAT`). Scaling a single latent grid to a town blurs fine building geometry like a low-resolution image (`p. 5893`).
   - Sequential tile outpainting pipelines (`SynCity`, `3DTown`, `EvoScene`) generate sub-scenes tile by tile, causing **visible inter-tile seams**, **unnatural water edges**, **vanishing ground floors**, **repeated objects**, and **randomly rotated buildings** that ignore input orientation (`pp. 5893–5895, 5898`).

2. **Four Technical Mechanisms in Extend3D (`§4.1–§4.3`, pp. 5895–5897)**:
   - **Extended `x, y` Latent Grid + Overlapping Patch-wise Flow (`§4.1`, Eqs. 7–9, p. 5895–5896)**: Expands latent space to `aN × bN × N` (up to `a = b = 6`, `36×` original volume in Fig. 1 Vatican City, `p. 5898`; `a = b = 2` in ablations) and slides an `N³` window with stride `N / d` (`division factor d`), averaging velocity fields across overlapping patches at every ODE step + dilated sampling during sparse-structure generation.
   - **Monocular Point-Cloud Initialization + Iterative Under-Noised SDEdit (`§4.2`, Eq. 10, pp. 5896–5897)**: Voxelizes `MoGe-2` metric depth point cloud `P` into `O_0`, encodes `Z_0^(g) = E(O_0)`, and applies **under-noising**:
     `Z_{t_start} = (1 - t_noise) * Z_0^(g) + t_noise * eps`, with **`t_noise < t_start`** (`0.6 < 0.8`), iterated `O_n = SDEdit(O_{n-1})`. Denoising along a longer trajectory than the added noise causes the model to treat missing/occluded regions as noise and fill them without erasing seen geometry.
   - **3D-Aware Two-Stage Prior Optimization (`§4.3`, Eqs. 11–13, p. 5897)**:
     - *Sparse Structure BCE Loss (`L_SS`, Eq. 11)*: `L_SS = -(1/|P|) * sum_{p in P} log sigma(D(Z_t^SS - t * v_hat_t)_p)` prevents initialized ground floors and visible walls from vanishing during denoising.
     - *Structured Latent Rendering Loss (`L_SLAT`, Eqs. 12–13)*: `L_SLAT = LPIPS(I_hat, I) - SSIM(I_hat, I)` via differentiable Gaussian Splatting in the input camera view `P`, sharpening textures and erasing patch boundary seams.

### 1.2 Extracted Benchmark & Ablation Tables (`§5.1–§5.4`, pp. 5897–5899)

| Experiment / Variant | LPIPS ↓ | SSIM ↑ | PSNR (dB) ↑ | Chamfer Dist (CD) ↓ | F-score (`0.05`) ↑ | Source Table & Engineering Takeaway |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `Trellis` (single fixed latent) | `0.650` | `0.239` | `10.0` | `0.0315` | `0.442` | **Tab. 2 (p. 5897)**: Fixed object latent blurs town-scale structure and texture. |
| `Hunyuan3D-2.1` | `0.683` | `0.255` | `10.4` | `0.0192` | `0.567` | **Tab. 2 (p. 5897)**: Object-centric shape prior misses ground & multi-block layout. |
| `EvoScene` (sequential + video) | `0.482` | `0.310` | `13.2` | `0.0188` | `0.498` | **Tab. 2 (p. 5897)**: Sequential completion still distorts geometry (`87.1%` human loss vs Extend3D, Tab. 1). |
| `SynCity` (text outpainting) | Intra-LPIPS `0.631` | — | CLIP `0.251` | — | HPSv3 `3.254` | **Tab. 3 (p. 5897)**: Outpainting degrades cross-patch consistency (`0.631` vs Extend3D `0.571`) and water edges. |
| Patch-wise flow **only** (no init) | `0.606` | `0.209` | `9.63` | `0.0348` | **`0.261`** | **Tab. 5 (p. 5899)**: Uninitialized patch generation completely breaks building positions. |
| `+ Point-cloud initialize` | `0.425` | `0.312` | `13.0` | `0.0083` | **`0.693`** | **Tab. 5 (p. 5899)**: Metric geometric initialization gives `2.65×` jump in F-score. |
| `+ SS optim. (w/o L_SLAT)` | `0.400` | `0.333` | `13.8` | **`0.0078`** | **`0.708`** | **Tab. 2 & 5**: **Best pure 3D geometry** (`CD 0.0078`, `F-score 0.708`); prevents vanishing floors. |
| `+ SLAT optim. (Full Extend3D, d=4)` | **`0.240`** | **`0.611`** | **`20.4`** | `0.0086` | `0.694` | **Tab. 2 & 5**: Massive texture gain (`+6.6 dB` PSNR), **but slight geometry degradation** (`CD 0.0078 → 0.0086`). |
| Overlap division `d = 2` / `4` / `8` | `0.251 / 0.240 / 0.237` | `0.598 / 0.611 / 0.615` | `19.8 / 20.4 / 20.5` | `0.0088 / 0.0086 / 0.0079` | `0.692 / 0.694 / 0.699` | **Tab. 4 (p. 5899)**: `d = 2` (`50%` overlap) distorts local structure (Fig. 7A); `d ≥ 4` (`≥ 75%` overlap) fixes local errors. |
| SDEdit `t_noise / t_start`: `0.6/0.6` vs `0.8/0.8` vs `0.8/0.6` vs **`0.6/0.8`** | `0.388 / 0.550 / 0.622 / 0.387` | `0.324 / 0.216 / 0.219 / 0.327` | `13.4 / 9.91 / 9.79 / 13.5` | `0.0081 / 0.0292 / 0.0518 / 0.0078` | `0.657 / 0.378 / 0.249 / 0.680` | **Tab. 6 (p. 5899)**: High noise (`0.8/0.8`) or over-noising (`0.8/0.6`) destroys seen structure; **under-noising (`0.6/0.8`)** best completes holes while preserving anchors. |

### 1.3 Authentic Limitations of Extend3D (`§6 Limitations`, p. 5899) & Direct Project Rules

1. **Street-Level Perspective Breakdown (`p. 5899`)**: Extend3D explicitly reports *"limited performance on street-level images... due to a significant mismatch between the scales of the x and y coordinates, arising from the vanishing points."* In addition, its output is a fused voxel/Gaussian/mesh field optimized toward the **single input camera `P`** (`Eq. 12`), lacking editable architectural semantics (individual lots, walkable stairs, collision-clean arcades) and requiring heavy GPU memory (`SLAT optimization requires considerable memory`).
2. **Why `12_Image_to_City` Uses Explicit Intermediate Compilation (`SCOPE.md` §一.3 & §四)**:
   - For **M1 (Unseen 70% Town Completion)**: Replace neural voxel outpainting with **camera-calibrated raycasting (`L_SS` prior)** + **Caniggian coupled street/parcel graphs (`d ≥ 4` coupling across block boundaries)** + **`≤ 2` rounds of `≤ 3` conservative VIGA prescriptions (`under-noising` principle)**, solving the vanishing-point `x/y` scale mismatch on oblique/street-level paintings.
   - For **M2 (Close-Up Watercolor Skin `< 15 m`)**: Separate geometry from appearance (`Tab. 5` geometry-texture trade-off) by modeling `≥ 0.15 m` tectonic relief as **explicit 3D Godot meshes** and generating **orthographic single-wall watercolor textures** under low/moderate denoise (`t ≤ 0.35–0.55`) rather than high-noise SDEdit (`t ≥ 0.8`) or oblique perspective projection baking.

---

## 2. Christopher Alexander et al. — *A Pattern Language* (`建筑模式语言` 构造篇 & 边缘篇 `#119–#249`)

- **Source file**: `docs/references/建筑模式语言（上下） 城镇·建筑·构造 ([美] C. 亚历山大 等) ... .pdf` (`Construction` section: Book pp. 1878–2312 / PDF pp. 1895–2322; `Building Edge` patterns: Book pp. 1211–1605 / PDF pp. 1222–1616).

| Pattern # & Title | Bilingual Book Page / PDF Page | Original Book Measurement & Rule | Project 3D / Texture Rule (`M1` & `M2`) |
| :--- | :--- | :--- | :--- |
| **`#119` Arcades (`拱廊`)** | Book p.1211–1217 / PDF p.1222–1228 | Minimum depth **`≥ 7 ft` (`2.13 m`)**; keep ceiling soffit edge low; through-building arcade passage **`≤ 25 ft` (`7.62 m`)**. | Build as true 3D ground-floor recess/overhang (`2.1–2.4 m` public arcade; `1.4 m` compact shop eave); clear height `2.7–3.4 m`. |
| **`#158` Open Stairs (`室外楼梯`)** | Book p.1514–1519 / PDF p.1525–1530 | Direct exterior stairs from street to 2nd floor without ground-floor doors; upper sunny landing/gallery replaces internal corridor. | Build true 3D stepped stair volumes (`width 1.2–2.4 m`, cheek wall `≥ 0.20 m`, landing `≥ 1.2 m`). |
| **`#160` Building Edge (`建筑物边缘`)** & **`#168` Connection to Earth (`与大地连接`)** | Book p.1534–1537, 1589–1597 / PDF p.1545–1548, 1600–1608 | Treat building edge as a volumetric zone (`6 ft / 1.83 m` deep for galleries/terraces/balconies `#167`); blur building-to-ground boundary with brick/stone steps, paths, and sitting walls. | Prohibit bare box-to-plane intersections; anchor every house with a `plinth`, `stair`, `arcade`, `eave`, or `sitting wall`. |
| **`#205` Structure Follows Social Spaces** & **`#206` Efficient Structure** | Book p.1889–1913 / PDF p.1900–1924 | Align load-bearing walls, columns, and vaults directly with social rooms (`bay_m` = room module) and thickened wall piers. | Lock `post_spacing` (`1.8–3.6 m`) and bay widths (`4.5–7.5 m`) to integer structural bays so facade openings never straddle posts. |
| **`#208` Gradual Stiffening** & **`#211` Thickening the Outer Walls (`加厚外墙`)** | Book p.1937–1943, 1973–1977 / PDF p.1948–1954, 1984–1988 | Outer walls carry alcoves, window seats, and buttressing piers along an inverted catenary load path, stepping wider toward the ground. | Give sloped plinths and ground-floor masonry walls visible batter or `+0.06–0.12 m` base projection over upper plaster walls. |
| **`#212` Columns at the Corners** & **`#213` Final Column Distribution (`柱的最后分布`)** | Book p.1979–2003 / PDF p.1990–2014 | Place columns at every room/alcove corner (`#212`). Step stiffener/column spacing tighter on upper floors and wider on lower floors (`PDF p.2014` illustrative table: 1-storey `2'–5'`; 2-storey GF `3'–6'`, 2F `1'–3'`; 3-storey GF `4'–8'`, 2F `3'–6'`, 3F `1'–3'`; 4-storey GF `5'–∞`, 2F `4'–8'`, 3F `3'–6'`, 4F `1'–3'`). | Express wider ground-floor structural spans (`arcade` / shopfront `1.8–3.6 m`) supporting tighter upper window/balustrade rhythms (`0.9–1.8 m`). |
| **`#215` Ground Floor Slab (`底层地面`)** | Book p.2015–2017 / PDF p.2026–2028 | Build a perimeter masonry dwarf wall and raise the ground-floor slab **`6–9 in` (`0.15–0.23 m`)** above natural exterior ground to prevent dampness and coldness. | Raise residential ground-floor doors `+0.15–0.25 m` (`1–2` steps) on flat streets; extend sloped `plinth` `0.40–2.50 m` on hills. |
| **`#216` Box Columns** & **`#226` Column Place (`柱旁空间`)** | Book p.2019–2027, 2119–2121 / PDF p.2030–2038, 2130–2132 | Thin `4 in` (`0.10 m`) steel pipes or `6 in` (`0.15 m`) concrete posts slice up space and repel people (`~5 ft / 1.5 m` social radius). Make freestanding columns as thick as a human torso: **at least `12 in` (`0.30 m`), preferably `16 in` (`0.40 m`)** (`至少有 12 英寸粗，最好 16 英寸`). | Enforce **`0.30–0.40 m`** cross-section on masonry/arcade piers and **`≥ 0.18–0.25 m`** on timber posts (`< 15 m` Band A); prohibit `< 0.15 m` stick columns. |
| **`#217` Perimeter Beams** & **`#227` Column Connection (`柱的连接`)** | Book p.2027–2033, 2123–2131 / PDF p.2038–2044, 2134–2142 | Tie column tops with continuous perimeter ring beams (`#217`) and reinforce every beam-column corner with triangular **gussets/diagonal braces** (`斜撑`) or **flared capitals/corbels** (`柱帽`) to carry bending moments smoothly. | Add `0.20–0.35 m` corner brackets, corbels, or arch spandrels between arcade/eave posts and lintel beams in Band A. |
| **`#223` Deep Reveals (`深窗洞`)** & **`#225` Frames as Thickened Edges (`门窗边框加厚`)** | Book p.2099–2101, 2111–2113 / PDF p.2110–2112, 2122–2124 | Splay window reveals **`10–12 in` (`0.25–0.30 m`) wide (`约一英尺宽`)** at **`50°–60°`** to the window plane to soften glare (`#223`); build door/window frames as **integral thickened wall edges** (`墙的增厚部分`) rather than thin inserted strips (`#225`). | Model `0.20–0.30 m` recessed reveals + `0.10–0.20 m` frame surrounds on hero `< 10 m` portals/windows; bake crisp AO reveal shadows on standard row textures. |
| **`#232` Roof Caps (`屋顶顶饰`)** | Book p.2155–2159 / PDF p.2166–2170 | Crown roof peaks and gable ends with tectonic finials, ridge caps, chimneys, dormers (`#231`), or vents marking where roof meets sky. | Add 3D ridge caps (`0.15–0.25 m`), fascia thickness (`≥ 0.12 m`), and `chimney` blocks (`chimney_prob: 0.25–0.40`) to break synthetic rooflines. |
| **`#240` Half-Inch Trim (`半英寸宽的压缝条`)** | Book p.2209–2213 / PDF p.2220–2224 | Cover construction tolerances between panels/materials with **`0.5–1.0 in` (`12–25 mm`)** trim strips rather than oversized `2–3 in` (`50–75 mm`) moldings or zero-tolerance machine seams. | Render `12–25 mm` timber battens, window mullions (`#239`), and plaster bands in **orthographic watercolor textures** (never as micro-polygons). |
| **`#242` Front Door Bench** & **`#243` Sitting Wall (`可坐矮墙`)** | Book p.2227, 2233 / PDF p.2238, 2244 | Enclose outdoor terraces/gardens and flank front doors with low sitting walls **`~16 in` (`0.40 m`) high** and **at least `12 in` (`0.30 m`) wide** (`矮墙高约 16 英寸，宽以能坐为限，至少 12 英寸`). | Use `0.40 m × 0.35 m` 3D low stone walls along quays, bridgeheads, terrace steps, and shop thresholds. |
| **`#247` Paving with Cracks** & **`#248` Soft Tile and Brick** & **`#249` Ornament** | Book p.2258–2282 / PDF p.2268–2292 | Lay stone/soft-brick paving slabs directly on earth with **`1 in` (`25 mm`) open cracks** for grass and moss (`#247`); place ornament along structural seams, edges, and openings (`#249`). | Paint irregular `25 mm` mossy stone joints, soft weathered brick/tile washes, and seam ornament into ground/facade watercolor shaders, fading cleanly at UV borders. |
