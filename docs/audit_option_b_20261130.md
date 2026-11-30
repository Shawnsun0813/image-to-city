# Option B 下一冲刺技术审计（只读）· 2026-11-30

> 范围：只读检查，未改任何管线代码。基线提交 `c026a25`。API 花费 $0。
> 时间估计 = 本地开发 + 本地验证（Godot / Python），不含任何付费调用。

## 总览

| # | 事项 | 现状一句话 | 缺口规模 | 估计本地时间 |
|---|---|---|---|---|
| 1 | `--clay` 三视图诊断 | 有原画机位、俯视正交机位、2D 剖面/图底图（matplotlib）；没有哑光白模材质与 3D 剖切 | 小 | **0.5–1 天** |
| 2 | 标准跨引擎 `.glb` | 能导出，楼栋 `B_*` / 地标 `LM_*` 分件；但无 UV、无碰撞、地形/街道/树合并、楼栋 ID 不稳定、着色器材质导不出、描边壳混入 | 中 | **2–3 天** |
| 3 | 单城 < $0.50、单 Patch < $0.05 | 每次调用都是一个完整 Claude Code 代理会话（多轮工具调用）；带重试与反思循环 | 中 | **1.5–2 天**（代码），验证需另批小额预算 |
| 4 | 单帧重绘探针（不执行） | 仓库已有 OpenRouter 图像模型客户端（`texture_pack.py` 在用）；缺深度图输出 | 计划 | 探针前置工作 **0.5 天**；探针本身 < $1，待批准 |

---

## 1. 哑光白模三视图诊断模式 `--clay`

### 现状（证据）
- `coldstart/tools/city.gd:_ready()` 用 `--key=value` 解析参数（`options`），已有 `--capture`、`--export`、`--walktest`、`--calib` 分支。
- 所有可见网格在 `commit()` 里统一 `mi.material_override = painterly_mat`（约第 279 行），描边壳在 `_add_outline()` 里另挂 `outline_mat`。
- `painting_view()`（移轴透视）和 `top_view()`（正交俯视）已存在；`_shot(path)` 负责存图。
- `painterly.gdshader` 已是 `specular_disabled`、`ROUGHNESS = 1.0`、`SPECULAR = 0.0`，但带纸纹、笔触、贴图包、色阶：不适合做"空间正确"的审查底图。
- 剖面：`compile_city.py` 已从 `spec.sections[]` 画 2D `sections.png`；图底：已画 2D `plan.png`（Nolli）。两者都是编译器侧示意，不是三维模型的实拍。

### 最小改动清单（全部在 `city.gd`，`painterly.gdshader` 不动）
| 改动 | 位置 | 内容 | 行数 |
|---|---|---|---|
| a. 参数分支 | `_ready()` | `options.has("clay")` → 建完几何后调用 `_clay_capture(dir)` 并退出（复用 `--capture` 的窗口尺寸设置） | ~6 |
| b. 白模材质 | 新函数 `_apply_clay()` | 一个 `StandardMaterial3D`：反照率中性灰 `#d8d4cc`、`roughness = 1`、`metallic = 0`、`metallic_specular = 0`、不用顶点色；遍历 `geo` 子节点替换 `material_override`；删除 `*_Ink` 描边节点；关天空球、雾，背景纯浅灰；太阳保留（投影给出体量） | ~25 |
| c. `clay_painting.png` | `_clay_capture` | 调 `painting_view()` + `_shot()`，与 `painting.png` 同机位同尺寸，可直接叠图对比 | ~5 |
| d. `clay_section.png` | `_clay_capture` | 取 `L.sections[0]`（无则取"主山顶 → 主地标"连线）；**正交相机放在剖切线上、视线垂直于剖面、`near = 0.01`**：近裁剪面就是剖切面，前半城被切掉，看到断面 + 背后立面；`cam.size` = 剖面长度 × 1.1；需要把 `sections` 写进 `layout.json`（`compile_city.write()` 加 1 行） | ~30（+1 行编译器） |
| e. `clay_nolli.png` | `_clay_capture` | `top_view()` + 两个 `unshaded` 材质：`B_*` / `LM_*` 节点纯黑，其余（地形、街道、水）纯白；隐藏树、山脊、天空；正交高对比 | ~20 |
| f. 报告 | `_clay_capture` | `clay_report.json`：三张图路径、剖面端点、黑像素占比（建筑覆盖率）供 G1 量化 | ~10 |

**风险**：近裁剪面剖切会切开碰撞无关的视觉网格，正好是想要的效果；剖切线穿过地标时需要地标网格是实心封闭体（`_house` 是封闭盒体，OK；`open_belfry` 本来就是开敞的）。
**估计**：0.5–1 天（含两城出图核对）。

---

## 2. 标准跨引擎 `.glb` 导出

### 现状（证据）
- `city.gd:_export_glb()`：`GLTFDocument.append_from_scene(geo, state)` → `write_to_filesystem`。`_roundtrip_glb()` 只数 `B_` / `LM_` 节点（11-28 加尔达讷 73 + 3 节点 PASS）。

| 检查项 | 现状 | 问题 |
|---|---|---|
| 稳定 ID | `LM_<landmark id>` 稳定；楼栋 `B_<rule id>_<序号>`（`compile_city.make_building`） | 序号按放置顺序编号：Patch 改一组房的数量或间距，后面所有楼栋的序号都会变，ID 不稳定 |
| ID 覆盖面 | 地形 = 一个 `Terrain` 网格（所有台地合并）、街道 = 一个 `Streets`、树 = 一个 `Trees`、`HillsideSkin`、`Ridges` | 台地 `T*`、街道 `S*`、植被组 `veg_*` 在模型里**没有对应节点**，无法按 architect_ir ID 选取或替换 |
| UV | 全工程 `set_uv` 出现 **0 次**（着色器用世界坐标三平面投影） | 导出网格**完全没有 UV**；在 Blender / Unreal 里无法贴图，也无法烘焙光照图（UV2） |
| 碰撞 | 碰撞体是 `StaticBody3D` 下的 `CollisionShape3D`（盒体 + 三角网格 + 街道行走面 + 桥栏），**不在 `geo` 树里** | 导出文件**不含任何碰撞几何**；街道行走面（比可见路面宽 0.12 m）也丢了 |
| 可见 / 碰撞分离 | 可见网格与碰撞体本来就分开 | 分离是对的，只是碰撞没导出 |
| 材质 | `ShaderMaterial`（painterly） | glTF 导出器只认 `BaseMaterial3D`；着色器材质导出后为空材质；顶点色 alpha 被用来编码"表面类型"，在其它引擎里会被当成透明度 |
| 杂项 | `*_Ink` 描边壳挂在 `geo` 下 | 描边壳会作为多余网格导出 |

### 缺口与做法（全部本地，$0）
| 缺口 | 做法 | 估计 |
|---|---|---|
| G4-1 层级与 ID | 按 architect_ir 对象分别提交网格：`City/terraces/T3`、`City/streets/S7`、`City/buildings/R1/B_R1_xxxx`、`City/vegetation/veg_0`、`City/landmarks/church/<part>`；`_build_terraces/_build_streets/_build_trees` 改为每个 ID 一个 `SurfaceTool`；节点 `set_meta("architect_id", ...)` 并写进 glTF `extras` | 1 天 |
| G4-2 稳定楼栋 ID | 楼栋 ID 改为由"规则 ID + 地块位置"哈希（如沿街弧长站点或网格格点四舍五入），或在 `build/id_map.json` 持久化并在重编译时按位置匹配沿用旧 ID；加回归测试：Patch 只改 R2，R1 / R3 的 ID 集合不变 | 0.5 天 |
| G4-3 UV | 生成网格时写 UV0（按面法线做盒式投影，米制 1 m = 1 UV 单位）；UV2 用 Godot 编辑器版自带的 `ArrayMesh.lightmap_unwrap()`（xatlas，无重叠）；导出前检查重叠率 = 0 | 0.5 天 |
| G4-4 碰撞 | 每个对象额外导出碰撞网格，按约定命名：`<id>-colonly`（Godot 导入识别）+ `UCX_<id>`（Unreal 识别）；街道行走面和桥栏作为独立碰撞节点；提供 `--export-collision=separate|suffix` 两种模式 | 0.5 天 |
| G4-5 材质 | 导出用一套 `StandardMaterial3D`（按表面类型：墙 / 屋顶 / 地面 / 石 / 树 / 水，纯色，roughness 1）；顶点色不导出或 alpha 置 1；删除描边壳 | 0.25 天 |
| G4-6 验证 | 扩展 `_roundtrip_glb`：ID 集合 = spec 对象集合、每个可见对象有 UV0/UV2、碰撞节点数、无 `_Ink`；可选 Blender 无头导入脚本（`blender -b --python`）做第二引擎检查 | 0.5 天 |

**估计**：2–3 天。

---

## 3. 单位成本：从每城 $2–15 降到 < $0.50，每次 Patch < $0.05

### 钱花在哪里（证据：`.evolve/ledger.json`，39 次调用共 $12.67）
| 来源 | 代码位置 | 实测 / 估计 | 说明 |
|---|---|---|---|
| 盲审 | `evolve/lib.py:claude()` 角色 `review` | 实测 33 次 $11.40，**平均 $0.35 / 次**；每城 3 次 ≈ $1.04 | Option B 已取消 |
| Architect Patch | `tools/architect_ir/patch_mode.py:run()`，`max_fix=2` | 实测 1 轮 3 次尝试 $0.874，**平均 $0.29 / 次** | 静态预检失败就把错误喂回再调一次 |
| Architect Full Mode | `architect_entry.py:run()`：草稿最多 2 次 + 反思 2 轮 | 估计 4 次会话 × $0.3–0.6 ≈ **$1.2–2.4 / 城** | 每轮重新读图、读示意图 |
| 读画写 `spec.json`（相机锚点、图解、山脊、调色） | 交互式 Claude Code 会话（coldstart skill），未进账本 | 估计 **$2–8 / 城**（未计量） | 多轮射线工具调用 + 反复看图 |
| 贴图包 | `coldstart/tools/texture_pack.py`（OpenRouter 图像模型） | 实测 $0.165 / 城 | 画法层，已冻结 |
| 外循环 | `evolve/evolve_loop.py` | 以上全部 × 轮数 | 已冻结 |

**贵的根因**：每次调用都是一个完整的 Claude Code 代理会话（`claude -p ... --max-budget-usd`）。每轮都要重发大系统提示 + 工具结果，模型自己多次读文件、看图、调工具；再叠加"失败 → 把错误喂回 → 再来一轮"的循环。输出本身（一份 IR YAML 约 2–3k token）很小。

### 最小改动：单次蓝图提取 + 确定性静态校验（零多轮 LLM 调试循环）
| 改动 | 文件 | 内容 |
|---|---|---|
| 1. 单次蓝图调用 | 新增 `tools/architect_ir/blueprint_once.py` | 直接用 Anthropic Python SDK 的 Messages API **一次请求**（不用代理会话）：输入 = 原画缩到长边 ≤ 1092 px（约 1.6k 图像 token）+ 系统块（`schema.md` + `presets.yaml` + 1 个完整示例，约 6–8k token，加 `cache_control` 缓存）；输出 = 结构化输出（`output_config.format` JSON Schema），同时包含 **构图字段**（相机像素锚点、图解轮廓、山脊）与 **architect-ir/1 结构字段** |
| 2. 合法性前移 | `blueprint_once.py` 内由 `presets.yaml` 自动生成 JSON Schema | 所有预设字段写成 `enum`、ID 写成正则、`additionalProperties: false`：模型**无法输出**未知字段或未知档位，原来导致重试的退出码 2 / 4 基本消失 |
| 3. 去掉循环 | `architect_entry.py` 反思轮数默认 0；`patch_mode.run()` `max_fix` 默认 0 | 静态预检（`compile_yaml` + `compile_city`）失败时**不再喂回模型**，改为确定性修复：档位就近夹取、悬空入口沿用现有 `autofix`、仍失败则输出失败报告给人；可选"最多 1 次低价修复调用"作为显式开关，默认关 |
| 4. 单次 Patch | 新增 `tools/architect_ir/patch_once.py` | 输入 = `summarize(spec)` 紧凑对象清单（约 2–4k token）+ 缓存的操作清单与预设；默认**不传图**；输出 = 结构化 Patch 操作（操作名、ID、档位全是 enum）；之后走现有冻结检查 + 静态预检 |
| 5. 计量与上限 | 两个新脚本 | 每次调用写 `usage`（输入 / 缓存读取 / 输出 token）与美元到 `build/api_ledger.json`；`max_tokens` 硬上限；`effort` 显式设为 `low` / `medium` |

### 成本估算（按 2026-11 牌价；缓存读取按 0.05× 输入价）
| 场景 | token 估计 | Opus 5.5（$4 / $20） | Sonnet 5.5（$2 / $10） |
|---|---|---|---|
| 单城蓝图（1 次） | 输入 ≈ 1.6k 图 + 8k 系统（缓存）+ 1k 指令；输出 ≈ 3k YAML + 3–4k 思考 | **≈ $0.15–0.18**（首次写缓存略高） | ≈ $0.08–0.09 |
| 单次 Patch（1 次） | 输入 ≈ 4k 清单 + 6k 系统（缓存）；输出 ≈ 0.8k + 1–1.5k 思考 | ≈ $0.06–0.07（`low` effort 压到约 $0.04–0.05） | **≈ $0.03** |

结论：去掉代理会话与循环后，**单城 < $0.50 在任一模型上都有余量**；**单次 Patch < $0.05 在 Opus 5.5 上是临界值**，需要 `low` effort + 严格限制输出长度，或换用 Sonnet 5.5。模型选择由你决定；上表是估算，正式数字要用小额预算各跑 3 次实测（每次 Patch 都留 `usage` 记录）。

**估计**：1.5–2 天本地开发（含由预设生成 Schema、两个脚本、测试用的假模型桩，沿用现有自测方式，$0）。实测验证另需你批准约 $1 的小额预算。

---

## 4. 可选单帧重绘探针计划（< $1，现在不执行）

### 输入
| 输入 | 来源 | 现状 |
|---|---|---|
| `clay_painting.png`（或 `painting.png`） | 第 1 项 `--clay` 输出 | 第 1 项完成后即有 |
| `depth_z.png`（16 位线性深度，原画机位） | 在 `--clay` 里加一个深度通道：同机位，unshaded 着色器输出 `线性深度 / far`，存 16 位 PNG | **缺**，约 30 行，随第 1 项一起做 |
| `painting.jpg` 原画 | `coldstart/<city>/painting.jpg` | 有 |

### 候选接口（价格以运行前当天牌价为准）
1. **深度条件图生图**（首选）：如 FLUX.1 Depth 类模型（Black Forest Labs，可经 Replicate / fal 调用）：深度图锁几何，原画作为风格参考（或 IP-Adapter 风格参考）。
2. **多图输入的通用图像模型**：仓库已有 OpenRouter 图像模型客户端（`texture_pack.py` 使用的 `CI.pick_model / CI.image_models`），可直接复用：输入"白模图 + 原画"，指令为"保持图 1 的几何，按图 2 的画风重绘"。
3. 预算规则：每次 ≤ $0.30，**最多 3 次，总计 < $1**；每次记录模型名、参数、美元。

### 通过 / 失败标准（全部可自动计算，最后加你的人工 A/B）
| 指标 | 通过 |
|---|---|
| 几何保持：重绘图与白模图的 Canny 边缘 IoU（3 px 容差） | ≥ 0.60 |
| 地标位置：地标包围盒中心偏移 | ≤ 3% 画面宽 |
| 不凭空加物体：新增大块轮廓（> 1% 画面）数量 | 0 |
| 画风接近：用现有 `visual_gate.py` 的色块占比 / 位置 / 明度检查，重绘图 FAIL 数 | 少于 `painting.png` 的 FAIL 数 |
| 人工 A/B（Shixuan）：重绘图 vs 现有 `painting.png`，哪张更像原画 | 重绘图胜 |

任一自动指标失败 → 结论"画法层继续保持可选插件，不进 M1"；全部通过 → 作为下游插件示例写进演示视频，仍不阻塞 M1。

---

*内部技术审计，无付费调用；所有建议与具体画作无关。*
