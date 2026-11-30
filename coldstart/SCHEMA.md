# 冷启动城市规格 `spec.json`：通用格式 v1 (`coldstart-spec-1`)

这是“读画 AI”与“建筑师图解层（Architect Layer）”的唯一输出格式，与具体画作 100% 无关，同时向后兼容 `coldstart-spec-0`。它采用建筑师的空间表达契约：
- **原画叠层图解 (`diagram`)**：先在原画像素坐标 `px` 内标出地形边线、视廊、肌理方向与地标锚点，编译后自动校验三维台地前缘与山脊线的重投影像素偏差（`≤ 7%` 画高）；
- **图底与三维视锥 (`terraces`, `water`, `no_build_zones`, `streets`)**：用 `0–1` 归一化平面坐标画草图，外围台地自动生成自然缓坡裙边；实体虚空间用 `plaza / garden / foreground_void`，坡地地标视廊用 `sightline_cone`（只限制屋脊与树顶高度，不剃光地面）；
- **剖面、桥梁与水系 (`terraces[].level`, `ridges`, `streets`, `water`)**：台地标高相对于下一级给出；平贴台地的街道自动消隐挡土裙边，跨水 `bridge` 按抛物线起拱并生成护栏与木排架/石拱桥墩；水域支持近岸浅水色过渡、木船/贡多拉与系船桩；
- **组合地标、顺边街墙与三色来源 (`landmarks[].parts`, `building_rules`, `provenance`)**：主地标用表面吸附部件组装，沿街联排房严格顺应街道切线紧贴排布（共用山墙），全部要素自动绘制 `<city>/build/provenance_map.png`。

## 坐标约定
- 场地是一个 `extent_m = [W, D]` 米的矩形，平面坐标 `uv`：`u = 0` 在西（画面左），`u = 1` 在东；**`v = 0` 在远处（画面深处），`v = 1` 在近处（靠近画家）**。
- 高度 `y` 向上，单位米。最低的可走地面自动平移至 `y = 0`。
- 像素坐标 `px = [x, y]`，以原画左上角为原点，原画尺寸见 `painting.size_px`。
- 来源标签必须是三选一：`原画可见`（暖红 `#d9480f`） / `根据原画推断`（琥珀 `#e67700`） / `新增设计`（湖蓝 `#1c7ed6`）。

## 顶层字段

```jsonc
{
  "schema": "coldstart-spec-1", // 兼容 "coldstart-spec-0"
  "painting": { "file": "painting.jpg", "size_px": [W, H], "title": "...", "reading_summary": "立意、剖面与空间序列" },
  "site": { "extent_m": [W, D], "scale_evidence": "如何推断尺度（门高、层高、船长、树高…）" },

  "diagram": {             // 原画 2D 建筑图解（px 坐标），输出 build/diagram_on_painting.png 并校验重投影偏差
    "contours": [
      { "id": "C_T2", "kind": "terrace_edge" | "water_edge" | "ridge" | "foreground",
        "terrace": "T2",   // 可选：显式绑定校验台地 ID（或由 C_<ID> 自动匹配）
        "ridge": "ne_blue_ridge", // 可选：显式绑定校验山脊 ID
        "points_px": [[x,y], ...], "label": "...", "provenance": "..." }
    ],
    "sightlines": [
      { "id": "SL1", "from_px": [x,y], "to_px": [x,y], "label": "主视线/对景轴线" }
    ],
    "fabric_zones": [
      { "id": "FZ1", "kind": "buildings" | "foliage" | "void" | "water",
        "polygon_px": [[x,y], ...], "ridge_dir_deg": 0, "label": "..." }
    ],
    "landmark_markers": [
      { "id": "church", "base_px": [x,y], "top_px": [x,y], "label": "教堂+钟楼" }
    ]
  },

  "terraces": [            // 图底 + 剖面：每块可走平台（外圈自动生成 46m 自然山麓缓坡过渡）
    { "id": "T0", "label": "坡脚果园路",
      "polygon_uv": [[u,v], ...],
      "level": { "of": "ground" | "<terrace id>", "rise_m": 0.0 },
      "edge": "retaining_wall" | "slope",
      "provenance": "...", "evidence": [ { "px": [x,y], "note": "..." } ] }
  ],
  "ridges": [              // 多层背景山体/山脊折线
    { "id": "nw_hill", "points_uv": [[u,v], ...], "peak_rise_m": 28, "width_m": 60,
      "end_ratio": 0.40, "color": "#6c784c", "crest_color": "#3f5236", "provenance": "..." }
  ],
  "hill": { "peak_uv": [u,v], "peak_rise_m": 0, "note": "兼容 v0 单峰背景山体" },

  "water": [               // 可选：水体多边形（河道、海湾、运河）+ 近岸浅水过渡 + 木船/系船桩
    { "id": "canal", "polygon_uv": [[u,v], ...], "level_m": -0.5,
      "color": "#456f7d", "shallow_color": "#6b9398",
      "boats": [
        { "at_uv": [u,v], "yaw_deg": 20, "length_m": 8.5, "width_m": 1.6,
          "style": "gondola" | "skiff", "color": "#26282e", "cabin": true }
      ],
      "mooring_poles": [ { "points_uv": [[u,v], ...], "height_m": 3.2, "color": "#5a4632" } ],
      "provenance": "..." }
  ],

  "no_build_zones": [      // 正形虚空间与三维剖面视锥
    { "id": "NB_cone", "kind": "sightline_cone", // 三维高度包络：不清空地面建筑和树木，仅限制屋脊/树顶低于视线面
      "polygon_uv": [[u,v], ...], "from_uv": [u,v], "to_landmark": "church",
      "visible_top_ratio": 0.65, "margin_m": 2.5, "note": "保护钟楼上部视野" },
    { "id": "NB_plaza", "kind": "plaza" | "garden" | "foreground_void" | "view_corridor",
      "polygon_uv": [[u,v], ...], "note": "2D 地面实体留白区" }
  ],

  "streets": [             // 路网：折线；相邻折线端点距离 < 0.03 视为连通
    { "id": "S1", "kind": "street" | "lane" | "stair" | "ramp" | "bridge",
      "points_uv": [[u,v], ...], "width_m": 3.0,
      "arch_rise_m": 1.6, "bridge_style": "timber_trestle" | "stone_arch", // 仅 kind=="bridge" 使用
      "deck_color": "#b89b72", "railing_color": "#9f8058",
      "provenance": "...", "evidence": [...] }
  ],

  "building_rules": [      // 建造规则（不逐栋给坐标）
    { "id": "R1", "rule": "row", "along": "S1", "side": "left" | "right" | "both",
      "setback_m": 0.0, "gap_m": [0.0, 0.25], "gap_prob": 0.0,
      "ridge_offset_deg": 0, // row 默认严格顺应街道切线；如需微偏可设 [-12, 12]
      "bay_m": [5, 8], "depth_m": [7, 10], "storeys": [2, 3], "storey_h_m": 3.0,
      "roof": "hip" | "gable" | "mono", "roof_pitch_deg": 24, "ridge": "parallel" | "perpendicular",
      "eave_m": 0.45, "ground_interface": "wall" | "arcade" | "eave", "chimney_prob": 0.28,
      "plinth_color": "#9e8d68", "wall_colors": ["#hex", ...], "roof_colors": ["#hex", ...],
      "provenance": "...", "evidence": [...] },
    { "id": "R2", "rule": "cluster", "on_terrace": "T2", "zone_uv": [[u,v], ...], "count": 8,
      "ridge_dir_deg": 0, "gap_m": [0.2, 0.8], "bay_m": [5,8], "depth_m": [6,9], "storeys": [2,3],
      "roof": "gable", "roof_pitch_deg": 24, "wall_colors": [...], "roof_colors": [...],
      "provenance": "...", "evidence": [...] }
  ],

  "landmarks": [
    { "id": "church", "type": "church" | "tower" | "house" | "other",
      "at_uv": [u,v], "on": "<terrace id>", "footprint_m": [w, d], "height_m": 14, "rotation_deg": 0,
      "roof": "gable", "wall_color": "#hex", "roof_color": "#hex",
      "parts": [           // 表面配合的多部件地标组装（box / gable / hip / mono / open_belfry / arcade / chimney / cylinder）
        { "id": "nave", "shape": "gable", "size_m": [20, 11.5, 14.5], "attach_to": null,
          "on_face": "center", "align": "flush_bottom", "roof_pitch_deg": 28, "ridge_along_w": true },
        { "id": "south_aisle", "shape": "mono", "size_m": [16.5, 5.0, 8.8], "attach_to": "nave",
          "on_face": "south", "align": "flush_bottom", "roof_pitch_deg": 26, "buttresses": 3 },
        { "id": "belfry", "shape": "box", "size_m": [6.4, 6.4, 22.0], "attach_to": "nave", "on_face": "east" },
        { "id": "bell_chamber", "shape": "open_belfry", "size_m": [5.8, 5.8, 7.8], "attach_to": "belfry",
          "on_face": "top", "roof": "lantern" }
      ],
      "anchors": [ { "part": "<part_id>.top" | "<part_id>.eave" | "<part_id>.base" | "<part_id>.roof_ridge", "px": [x,y] } ],
      "provenance": "...", "evidence": [...] }
  ],

  "vegetation": [
    { "type": "cypress" | "broadleaf" | "olive", "points_uv": [[u,v], ...],
      "polygon_uv": [[u,v], ...], "count": 25, "min_sep_m": 3.4,
      "height_m": [9, 14], "colors": ["#hex", ...], "provenance": "..." }
  ],

  "camera": {               // 锁住坡脚/地面人眼高度（[gy - 3, gy + max_eye_above_ground_m]）+ 移轴 cy_offset [-0.36, 0.36]
    "guess": { "from_uv": [u,v], "eye_rise_m": 2.5, "max_eye_above_ground_m": 12.0, "fov_deg": 40, "note": "画家站在哪" },
    "anchors": [ { "uv": [u,v], "on": "<terrace id>", "y_offset_m": 0, "px": [x,y], "note": "..." } ]
  },

  "sections": [ { "id": "A", "from_uv": [u,v], "to_uv": [u,v], "why": "..." } ],
  "walk": { "start_uv": [u,v], "goal": "<landmark id>", "note": "体验路线：从哪走到哪" },
  "unknowns": [ { "what": "...", "choice": "...", "why": "画里看不到，按什么地域常识定" } ],
  "palette": {
    "sky": "#hex", "sky_zenith": "#hex", "sky_mid": "#hex", "sky_horizon": "#hex",
    "ground": "#hex", "retaining_wall": "#hex", "street": "#hex", "stair": "#hex",
    "hill": "#hex", "ridge_far": "#hex", "shadow_tint": "#hex",
    "sun_azimuth_deg": -140.0, "sun_altitude_deg": 44.0
  }
}
```

## 2026-11-29 通用原语与风格层字段（纯几何 / 光学命名）

| 位置 | 字段 | 范围 | 作用 |
|---|---|---|---|
| `building_rules[]` | `shell_thickness_m` | 0.18–0.55 | 屋顶壳厚（厚檐封边） |
| | `hip_ratio` | 0–1 | 0 双坡、0.35–0.55 半四坡（歇山类）、1 四坡 |
| | `camber` | −0.35–0.35 | 屋面隆起（>0 圆厚壳）/ 反曲（<0） |
| | `roof_jitter` | 0–0.1 | 同组屋顶的明度 ±、色相微漂 |
| `vegetation[]` | `crown.aspect_wh` / `droop` / `trunk_exposure` / `clump_count` | 0.2–3 / 0–1 / 0.05–0.85 / 3–9 | 簇生树冠：宽高比、下垂度（垂枝帘）、露干比、偏心团数 |
| | `target_screen_coverage` | 0–1 | 按原画机位下多边形的屏幕面积反推株数（只算可种的空地，树冠可外伸 0.8 m） |
| `terraces[]` | `edge: "slope"` + `slope_run_ratio` / `slope_max_run_m` | 1–3 / 1.6–6 | 台地间自然草石斜坡（折曲扰动、圆唇缓脚），不切垂直挡墙 |
| `no_build_zones[]` | `kind: "orchard"` | — | 不建房；穿过 `foreground_void` / `garden` / `orchard` 的台阶自动收窄到 ≤ 2.0 m |
| `ridges[]` | `crest_noise_m`、`extend_frac`（缺省 0.15）、`haze`（缺省按远近自动 0–0.45） | — | 脊顶起伏、画框外延、空气退晕；顶层 `auto_lookback_ridge`（缺省 true）在画家身后自动生成远谷山脊 |
| 顶层 `style`（③ 画法层） | `ink_outline_strength` `ink_width_px` `ink_color` `shadow_value` `shadow_cool` `shadow_hue_shift_deg` `shade_bands` `brush_facet` `bokashi_band` `canvas_tooth` `edge_reserve` `wet_ground_reflect` `local_warm_glow` | 见 `compile_city.STYLE_DEFAULTS` | 缺省 ← `visual_inventory.style_estimate`（原画边缘、平涂比例、笔触方向一致性、细纹能量、暗部色相）← spec 覆盖；`layout.style._source` 记录每项来源 |

## 2026-11-29 建筑原语批次 1+2 字段（几何命名，与画无关；建议经 Architect IR / Patch Mode 写入）

| 位置 | 字段 | 取值 | 作用（实现） |
|---|---|---|---|
| `building_rules[]` | `tissue` | `contour_terrace` / `perimeter_block` / `row_shopfront` / `scattered_cluster` | 肌理：row 用错落/断开/抖动参数；cluster 走 `compile_city._place_tissue`（等高线错落排、沿边连续围合留内院、围绕 `node_uv` 半径 `radius_m` 的有机组团） |
| | `row_step_m`、`courtyard_ratio`、`node_uv`、`radius_m` | — | 等高排间距 / 内院比例 / 组团中心与半径 |
| | `plinth: auto`、`plinth_h_m` | 0.35–0.6 | 下坡侧整段毛石勒脚 + 勒脚线脚（`city.gd:_house`） |
| | `eave_m` | 编译器夹在 0.3–0.7 | 挑檐，真实檐下阴影线 |
| | `opening_depth_m`、`opening_frame` | 0.15–0.25；`sill` / `frame` / `none` | 墙面开真洞：暗背面 + 侧/顶/底窗套 + 窗台或窗框（`city.gd:_facade`），墨线改用简单外壳（`_house_hull`），转角保持锐利 |
| `landmarks[].parts[]` | `shape: spire` / `pagoda`（`tiers`） | — | 八角鼓座尖塔；层层收分 + 上翘四坡檐的塔顶 |
| `terraces[]` | `edge` | `vegetated_slope`（`slope_deg` 25–35）/ `stepped`（`step_max_m` ≤ 1.2、`step_run_m`）/ `embankment`（`batter_deg`）/ `cliff` | 碰撞仍是竖墙（实走不变），视觉为绿坡 / 种植台阶 / 斜砌石驳岸 / 岩壁（`_stepped_edge` 等） |
| `vegetation[]` | `crown.form` | `cloud` / `spire` / `tiers`（`tiers`、`trunk_curve`）/ `hedgerow`（`band_width_m`，`points_uv` 为折线，`line: true`） | 非球形块面树冠（`_facet_blob` 等）；树干根部长出地被 |
| `streets[kind=bridge]` | `bridge_style` | `arched_timber` / `stone_arch` / `flat_footbridge`（旧 `timber_trestle` 保留） | 弧形木拱 + 成对立柱 + 斜撑；石拱券 + 实心栏墙；薄板便桥（`_bridge_archetype`）；参数 `strut_angle_deg` `pier_spacing_m` `arch_span_m` `parapet_h_m` |
| `streets[]` | `role: primary`、`vista_target` | — | 主街 D/H（立面到立面 / 檐高）超出 0.8–2.0 时警告；街道尽端偏离对景地标 > 30° 时警告（`check_enclosure`） |
| `ridges[]` | `end_taper` | 0.05–0.45 | 两端收尖；山体两侧边缘现在也落到地面（无 90° 切口） |
| `style` | `shadow_floor` | 缺省 0.30 | 阴影屏幕明度下限（画法层） |
