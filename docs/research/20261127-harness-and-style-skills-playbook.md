# 2026 Agentic 3D Harness 与水彩/吉卜力风格 Skills 深度拆解与迁移手册

> 日期：2026-11-27 · 用途：素材与方法论沉淀（遵循 `START-HERE.txt` §5：观察事实 → 解释机制 → 比较场景差异 → 最小迁移；只保存经核实的来源、干货配方、借鉴点与不适用边界，不盲目新建空壳 Skill）。
> 核实方式：双子 Agent 并行实时检索一手论文（含 Appendix）、GitHub 源码、Skills 目录与官方技术博客，并逐项对照本项目 `config/masterplan.json`、`tools/masterplan.py`、`tools/whitebox.gd`、`runtime/whitebox.gd`、`art/projection.gdshader`、`art/watercolor_surface.gdshaderinc` 及冷启动 #1（塞尚《加尔达讷村》）实测表现。

---

## 一、全局总览：12 个项目核实状态、核心机密与本项目落点

| # | 项目 / 论文 | 核实状态 | 一句话底层真相（剥除营销包装） | 对应解决本项目的哪个真痛点 | 迁移优先级 |
|---|---|---|---|---|---|
| **1** | **SceneEvolve** (`arXiv:2610.37046`, PKU) | 已核实原文（含 Appendix D） | 冻结 27B 模型，靠 `SceneAct`（`Part→Asset→Scene` + `align/distribute/support` 消灭裸坐标）+ `SceneHarness-RSI` 外层进化反超大模型 +32.3% | 塞尚冷启动“地标只是素方块（1–2 分）”；脱离手写 GDScript 特判拼复合地标 | **P0** |
| **2** | **Hy3D WorldClaw** (`arXiv:2608.05248`, 腾讯混元) | 已核实原文 | 不是端到端模型，而是 Claude Opus 4.8 + GPT-Image-2 + **SAM 3 分割拆单件** + Hunyuan3D + Blender **物-地协同形变（Co-deformation）** | 斜坡/台地建筑悬空（塞尚“台地是方块”）；从局部目标图拆独立船/树道具 | **P1** |
| **3** | **VIGA** (`Fugtemypt123/VIGA`, `2601.11109`) | 已核实源码 | 单 VLM 在 Generator（`get_scene_info`）与 Verifier（`initialize_viewpoint` + 自然语言 `investigate` 运镜 + 滑窗记忆）间乒乓迭代 | 塞尚冷启动“步行截图机位有误/钻墙”；评审看不清遮挡死角、上下文旧图污染 | **P1** |
| **4** | **3DHarnessBench** (`arXiv:2609.06535`, LIX) | 已核实原文（3,200 轨迹） | **自由转相机（S3）反而坑中弱模型**；真正让误差降一个数量级的是**固定标准多视图（S2）+ 包围盒/尺寸/距离查询 API（S4）** | 读画盲猜米制尺寸偏差大；需补 `pixel_to_world_raycast(u,v)` 与带标尺网格四视图 | **P0** |
| **5** | **Holodeck 2.0** (`2508.05899`) + **LayoutVLM** (`2412.02193`) | 已核实并纠正混用 | Holodeck 2.0 用 `GPT-o3` + DFS 离散搜索；**LayoutVLM** 才是可微梯度优化（`against_wall`/`point_towards`/`align_with` → 零重叠连续解） | 弯曲岸线与斜交桥头贪心排房留豁口；冷启动输出地标相对约束替代死坐标 | **P1** |
| **6** | **NVIDIA Agentic 3D Prep** (`ovphysx`) + **Awesome AI 3D** | 已核实原文 | “Agent 不批改自己作业”：**物理硬伤（缺碰撞/反法线/悬空）确定性自动修**，**涉及玩法意图的歧义挂起交人拍板** | 3D 挑檐/布篷压头撞胶囊体、道具悬空、阶段 6 按街区 GLB 导出独立选中门禁 | **P1** |
| **7** | **Lemo-Opuscar** (`lemomo-ai/lemo-opuscar`) | 已核实源码（纠正误传） | **不用扩散生视频**，而是用 **11 节 `STYLE.md` 美术宪法**约束 Agent 写确定性 Canvas/WebGL 代码帧（含飞白、纸色留白、边缘渐隐防接缝） | 立面贴图边缘硬切接缝、美术规则散乱易跑偏 | **P1** |
| **8** | **Blender Skills 三件套** (`arjun988` / `RobLe3` / `majidmanzarpour`) | 已核实源码 | `anime-style`（球面宏法线 + 2–4 色阶）+ `cc-blender-skill`（材质光照联动触发）+ `blender-image-to-3d`（剪影 IoU 门禁 + 空场景 `roundtrip.py` 重导校验） | `whitebox.gd` 树冠 8×5 硬棱折面球显假；阶段 6 GLB 导出未达标 | **P0** |
| **9** | **Three.js Ghibli Sky Clouds** (`nicksonthc/ghibli-threejs`) | 已核实配方 | 零 Raymarching：反向半球三段色温（钴蓝→**青蓝中继防脏绿**→暖奶油白）+ Icosphere 云泡宏法线 + FBM 碎边 + HG 迎光银边 | `street_A.png` 纯色死灰蓝天空；核显低开销实现吉卜力云天与蓬松树冠 | **P0** |
| **10** | **自测 Three.js 引擎** (`ThreeDog.js` / `penstic123-code`) | 已核实源码（修正断链） | 原生内建 CLI+MCP 调试桥，比批处理多一步**“事故现场碰撞归因 + 单点微外科探针”** | `walktest` 卡住只报坐标不报撞了哪个 `object_id`，每次改一处要重跑 900 m | **P0** |
| **11** | **World Labs Marble + Spark + Rosebud AI** | 已核实原文 | Multi-Image（20–40% 地标重叠或方位角控制）+ Chisel 灰盒锁骨架 → `.spz` 静态高斯场；Rosebud 挂碰撞汤网格，**无法单选改楼或实时水烟** | 阶段 4 画外补绘机位选点规范（必带已知地标锚点）；印证结构化多边形路线优势 | **P2** |
| **12** | **Anime Animation Production** (`calesthio/generative-media-skills`) | 已核实原文 | Settei 不可变锚点词块 + 三级镜头律（Establishing→Medium→Pillow Shot）+ 四元 Color Script（含冷色影指定 `kage`）+ **去吉卜力署名工艺转译公式** | 生图 Prompt 防黑描边污染、跨街区色温统一、100% 规避商标与版权拦截 | **P0** |

---

## 二、上半场深度拆解：6 个 Agentic 3D Harness 与空间推理项目（1–6）

### 1. SceneEvolve（`arXiv:2610.37046`，2026.10，北京大学 Yao et al.）
- **核心架构**：
  1. **内层固定接口 `SceneAct`**：
     - **参数化原语**：`Box`、`Cylinder`、`Curve`，统一暴露 `center / extent / support / anchor / boundary` 几何描述符；
     - **三级组合层级**：`Scene` → `Asset`（独立语义对象，`add_part`）→ `Part`（局部子构件），严禁扁平堆砌；
     - **语义关系算子**：`align(part_a.anchor, part_b.anchor)`、`distribute(items, along=edge, spacing=...)`、`support(base, target)`、`facing(target)`，彻底消灭模型心算全局三维浮点坐标。
  2. **外层进化循环 `SceneHarness-RSI`**：冻结学生模型（`Qwen3.8-27B`）与 `SceneAct`，由强教师模型在 dev set 上做失败归因，迭代外层 Harness 代码与 Prompt，仅保留验证集指标净正增长（Mean DINOv2-S `0.198 → 0.392`，反超 `GPT-5.6-Sol` `+32.3%`，耗时 `-47%`，成本 `-59.8%`）。
- **Appendix D 初版 $H_0$ vs 进化后终版 Harness 核心差异**：
  - **$H_0$（单轮直出）**：`"You are an expert in reconstructing indoor scenes from reference images using Blender Python. Return only complete, executable Python code... Do not use the input image as a background... Explicitly set the active scene camera..."`
  - **进化版四大改造**：
    1. **三阶段流水线拆解**：Stage 1（相机透视与外包边界锁定）→ Stage 2（去重后的参数化 `Asset-Part` 清单）→ Stage 3（纯关系算子组装代码）；
    2. **Pre-Action AST 静态守卫**：运行前拦截漏设相机、背景图作弊、尺寸数量级异常（如 50 m 高的椅子）；
    3. **数值化反馈摘要**：执行后回填每个 `Asset` 的真实世界 AABB、悬空高度 `z_min - support_z`、两两穿透体积与视锥可见占比；
    4. **局部补丁恢复（Targeted Patch Recovery）**：报错或偏差时严禁整篇重写，只修偏差最大的单个 `Asset`。
- **本项目迁移落点 vs 禁区**：
  - **抄**：把 `masterplan.json` 的裸 `box/cylinder` 地标扩展为 6–8 个建筑 `Part` 组合原语（`GableBody / ArcadeBase / BellTower / SteppedPlinth / ArchSpan` + `align/distribute`），直接解决冷启动地标退化成素色方盒；用 3–5 幅画做 dev set 迭代读画总图 Harness。
  - **不抄**：不让 LLM 直接吐整城 GDScript，保留 `JSON → masterplan.py → whitebox.gd` 确定性编译链。

---

### 2. Hy3D WorldClaw（`arXiv:2608.05248`，2026.08，腾讯混元 Guo et al.）
- **核心架构（6 Skills 四阶段编排）**：
  1. **全局蓝图 Skill（Claude Opus 4.8）**：输出分区、高程带、水系与道路走廊、资产池规范；
  2. **连续地形与水路基底 Skill（GPT-Image-2 + Blender 节点）**：语义布局图转**全局连续区域感知高度场**（杜绝分块接缝），河道下切、道路走廊横向削平；
  3. **局部条件构图 + SAM 3 拆件 + Hunyuan3D 资产重建 Skill**：在重点街区渲染局部灰模/深度，生 2D 构图稿，用 **Meta SAM 3 / SAM3D** 逐个分割独立实例（拒绝粘连体块）转独立网格；
  4. **Blender 多视角巡检 + 物-地协同形变（Object-Terrain Co-deformation）**：巡检悬空/陷地/穿模/斜坡悬挑；斜坡房屋不只改 `y`，而是在底座范围局部垫平护坡或生成自适应台基裙边（Skirt Blending）。
- **本项目迁移落点 vs 禁区**：
  - **抄**：① 在 `whitebox.gd` 给跨坡地的建筑自动生成贴合地面高差的**石砌台基（Plinth）+ 门口踏步**，消灭斜坡方块悬空；② 阶段 4 目标图需要独立前景异形道具（篷船、古树卡片）时，用分割抠出独立透明图元而非整图投影回街道。
  - **不抄**：绝不对全城 100+ 栋民居逐栋调 Hunyuan3D 生高模（毁核显帧率、碎 UV、破水彩统一感）。

---

### 3. VIGA（`Fugtemypt123/VIGA`，`arXiv:2601.11109`，UC Berkeley / CMU / MPI）
- **核心架构**：
  - **Generator 工具集**：`make_plan`、`get_scene_info`（导出位置/旋转/尺寸数值表）、`get_better_assets`、`execute_code`、`end_process`。
  - **Verifier 只读工具集**：`initialize_viewpoint`（按目标联合 AABB 自动出标准正/侧/俯/参考机位基准图）、`investigate("rotate left 30 deg" | "zoom in on X")`（自然语言转确定性球面运镜，绕开四元数幻觉）、`set_visibility`（临时隐藏遮挡墙/树查内部穿模）。
  - **Evolving Context Memory**：滑窗（$L=12\text{–}24$）只保留最新 Plan + 历史代码 Diff + 最新 `get_scene_info` + 本轮渲染图，立即淘汰旧废图防止修早已修好的旧 Bug。
- **Verifier 结构化几何挑刺四问模板**：
  1. 相机地平线与地标屏幕像素框对齐度；
  2. 对照 `get_scene_info` 点名缺失/多余 `object_id` 及精确尺寸比例差；
  3. 顶/侧视图查悬空（`z_min > support_z`）与遮挡顺序反转；
  4. 最多输出 Top-3 可执行几何处方：`[Object ID] -> [Current Numeric State] -> [Target Change]`。
- **本项目迁移落点 vs 禁区**：
  - **抄**：给诊断/截图脚本补 `initialize_viewpoint(object_id)`（按 `compiled.json` 包围盒自动算无遮挡 45° 轴测机位，根治塞尚冷启动截图钻墙/拍偏）与 `hide_layer` 开关；对话上下文严守滑窗淘汰旧图。
  - **不抄**：保留本项目的**双会话物理隔离盲审（`city-reviewer`）**，不退化为同上下文左手审右手。

---

### 4. 3DHarnessBench（`arXiv:2609.06535`，2026.09，École Polytechnique Liu et al.）
- **3,200 次对照实验的核心定律（S1 → S4）**：
  - **S1 单图被动**：对称 Chamfer Distance 最差（`0.012–0.028`），厚度与纵深全靠猜；
  - **S2 固定标准多视图**：所有模型普惠大幅提升；
  - **S3 主动自由相机操控**：**反直觉陷阱！** 除极少数最强前沿模型外，中弱模型甚至部分大模型因迷失世界轴向、乱刷几十张未对齐截图塞爆上下文，误差停滞甚至倒退；
  - **S4 几何数值查询 API（`get_scene_info` + `get_object_info` 世界包围盒/长宽高/净距）**：**误差断崖下降一个数量级至 `~0.002`！** 证明 VLM 最缺的是像素到米制的精确度量锚定（Metric Grounding）。
- **本项目迁移落点 vs 禁区**：
  - **抄**：① 给 `plan.png` 与 `section-*.png` 加上清晰的 10 m 坐标网格尺；② 在 `masterplan.py` 暴露 `pixel_to_world_raycast(u, v)`（用拟合相机向地形打射线直接返回原画像素对应的真实米制坐标与高度）和 `get_object_info(id)`（返回 AABB、邻栋净距、原画投影像素框与遮挡关系）。
  - **不抄**：绝不给子 Agent 做“在 Godot 里自由 WASD 乱逛找 Bug”的 S3 工具。

---

### 5. Holodeck 2.0（`arXiv:2508.05899`）与 LayoutVLM（`arXiv:2412.02193`）
- **关键学术勘误**：
  - `Holodeck 2.0`（UPenn/Cornell, 2025.08）从室内扩展到开放地形与多画风生成资产，其求解器为 **`GPT-o3` 推理四类空间关系 + DFS 离散回溯搜索**；
  - `LayoutVLM`（Stanford, CVPR 2025, `sunfanyun/LayoutVLM`）才是**有向符号约束 DSL → 旋转包围盒可微损失函数 → 梯度下降连续求解**。
- **LayoutVLM 核心有向约束算子（参数顺序固定：`subject` 在前，`reference` 在后）**：
  - `against_wall(asset, edge, offset=0.0)`：背贴边线或退界 `offset`，正面朝内法向；
  - `point_towards(asset_a, asset_b, angle_deg=0.0)`：控制朝向；
  - `align_with(asset_a, asset_b, angle_deg=0.0)`：共线/垂直对齐；
  - `distance_constraint(a, b, min_d, max_d)` & `on_top_of(upper, lower)`；
  - 叠加自动防穿透项 $\sum \max(0, \text{IoU}_{\text{rot}}(B_i, B_j))$ 与越界惩罚项。
- **本项目迁移落点 vs 禁区**：
  - **抄**：① 在 `masterplan.py → generate_lots()` 的贪心撒点后加 80 行 `numpy/scipy` 2D 软约束松弛，消除弯曲岸线和斜街口的房屋豁口；② 冷启动读画时让 VLM 输出相对拓扑关系（`along_shore`、`on_terrace`、`occlusion_order`），由 Python 联立像素锚点解坐标。
  - **不抄**：不在 Godot 运行时跑优化，编译期一次性固化进 `compiled.json`。

---

### 6. NVIDIA Agentic 3D Prep（`ovphysx`）+ `Frank-ZY-Dou/awesome-ai-3d-modeling-robotics`
- **NVIDIA 仿真质检二分法铁律**：
  1. **确定性硬伤外部自动修（SimReady Gatekeeper）**：漏碰撞体、法线朝内、单位百倍错位、微小悬空/初始穿模 → 物理引擎查询直接修到绿灯，绝不靠视觉模型看图猜物理；
  2. **玩法/设计意图歧义强制挂起（Escalate to Human）**：挑檐/拱洞/布篷/院门究竟是阻挡实墙、可穿过通道还是可开关铰链，严禁 AI 擅自堵死或删掉，挂起交人拍板并记入决策账本。
- **本项目迁移落点 vs 禁区**：
  - **抄**：在 Godot 验证脚本里用原生 `PhysicsDirectSpaceState3D` 加 30 行 **沿街 3D 胶囊体净空扫掠（`cast_motion` 查 `0.3–2.1 m` 高度压头挑檐/台阶唇口）** 与 **道具四角向下射线贴地检测**。
  - **不抄**：不引入重型 OpenUSD / Omniverse / Isaac Sim 依赖。

---

## 三、下半场深度拆解：6 组水彩 / 吉卜力 / 动漫风 Skills 与工作流（7–12）

### 7. Lemo-Opuscar（`lemomo-ai/lemo-opuscar`）
- **底层真相纠偏**：不用任何扩散视频模型，而是靠 **99+ 份 11 节结构化 `STYLE.md` 美术宪法** 驱动 Agent 编写确定性 Canvas/WebGL 逐帧渲染代码。
- **11 节 `STYLE.md` 标准骨架**：`01 Essence & what it is not（负向禁令）` · `02 Materials & rendering` · `03 Colour logic` · `04 Type` · `05 Motion` · `06 Camera grammar` · `07 Sound` · `08 Native moves` · `09 Pitfalls of the medium（媒介翻车坑与工程修复）` · `10 Engine` · `11 Variation space（可变槽位 vs 冻结不变量）`。
- **`styles/watercolor/STYLE.md` 四条水彩铁律**：
  1. **零矢量黑框线（Zero vector outlines）**：建筑与门窗转折靠深色水渍硬边（wet-edge pooling）交代，严禁画均匀黑描边；
  2. **纸色负空间留白（Paper-colored negative space）**：高光和亮框靠不涂颜料露出暖棉浆纸底色；
  3. **湿画叠色加深 + 高速收笔飞白（Flying white）**；
  4. **超画幅预绘 + 边缘渐隐入底色**：防止 UV 拼贴或摇镜头露出硬切截断线。
- **本项目迁移落点 vs 禁区**：
  - **抄**：把四条水彩铁律写进 `facade_image.py` 的正视立面生成 Prompt（四边向暖灰白墙底色渐隐，彻底消除单面墙拼贴硬缝），并在 `art_direction.json` 补齐“负向禁令 + 允许微调参数槽位”。
  - **不抄**：严禁抄绘本风的逐帧重绘抖动（boil），遵守 `WORKFLOW.md`“笔触不能随镜头游动”。

---

### 8. Blender 开源 Skills 三件套（`arjun988` + `RobLe3` + `majidmanzarpour`）
- **三套精华提炼**：
  1. **`arjun988/blender-skills` (`anime-style/SKILL.md`)**：每种材质严控 **2–4 个明度阶梯**；树冠/灌木用**球面外扩宏法线（Custom Spherical Normals：`normalize(vertex - cluster_center)`）**替代三角面叉乘硬法线，彻底消灭低模多面体水晶棱角感；
  2. **`RobLe3/cc-blender-skill`**：模块化链式触发，强制**材质与光照伴随加载**（调材质必联动检查环境光/主光比）；
  3. **`majidmanzarpour/blender-game-skills` (`blender-image-to-3d`)**：**No Detail Before Silhouette**——灰模阶段强制算参考机位**世界对齐剪影 IoU**；单图不可见的侧背面强制打 `inferred` 标签；导出 `.glb` 后强制跑 **`roundtrip.py`（在全新空场景重导入校验独立节点、变换归零、贴图与碰撞体齐全）**。
- **本项目迁移落点 vs 禁区**：
  - **抄**：① 立刻把 `whitebox.gd` 的 `blob()` 树冠法线改为球面外扩平滑宏法线（零性能损耗消灭折面绿球硬棱！）；② 给审阅台补核心地标剪影 IoU 数值；③ 阶段 6 如需导出 GLB 直接用 `roundtrip` 空场景重加载脚本验收。
  - **不抄**：不用 Blender 专属 `ShaderToRGB`（导不出 GLB），也不做全城双倍网格反法线描边壳（核显 Overdraw 翻倍）。

---

### 9. Three.js Ghibli Sky Clouds Skill（`nicksonthc/ghibli-threejs`）
- **GLSL ES 3.0 零 Raymarching 实时天空与积云配方（100% 兼容 Godot `gl_compatibility`）**：
  1. **反向内球穹顶三段非线性色温梯度**（核心秘诀：天顶钴蓝 `#5B84B1` 与地平线暖奶油白 `#FFF1D0` 之间**必须插一段粉青绿松石中继色 `#6FBCDB`**，否则 RGB 线性混合会在半空混出脏灰绿！地平线再按 `exp(-max(h,0)*9.0)` 融进全局 `fog` 色）：
     ```glsl
     float midMask = smoothstep(0.0, 0.38, pow(h, 0.65));
     float zenMask = smoothstep(0.28, 0.92, pow(h, 0.85));
     vec3 sky = mix(uHorizonColor, uMidColor, midMask);
     sky = mix(sky, uZenithColor, zenMask);
     sky = mix(sky, uFogColor, exp(-max(h, 0.0) * 9.0) * 0.65);
     ```
  2. **云泡/树冠三阶水粉色带 + HG 迎光银边**：漫反射混合高度因子 `y_norm` 与 FBM 笔触噪声 `n`，用两道窄 `smoothstep` 切出**暖白亮顶 / 天青中腰 / 冷紫灰暗腹（`#8E99B0`）**三阶笔触块，逆光边缘叠加 Henyey–Greenstein 前向散射（$g \approx 0.65$）镶暖金亮边。
- **本项目迁移落点 vs 禁区**：
  - **抄**：直接替换 `runtime/whitebox.gd:78` 的纯色死天空 `BG_COLOR`（原画机位让位给 `MatteCard`，转身进街巷无缝切换三段水彩天空穹顶），并把三阶笔触色带迁入 `watercolor_surface.gdshaderinc` 的植被 `kind == 7.0`。
  - **不抄**：不做大面积多层半透明云泡叠印，保住核显填充率。

---

### 10. 可自测 Three.js 游戏引擎（`ThreeDog.js` / `penstic123-code/Threedog.js-Game-Engine`）
- **核实说明**：原帖短链后缀 `1xurvif` 失效，经跨板块核实锁定真实开源仓库为 `penstic123-code/Threedog.js-Game-Engine`（配套 `@threedog/tools` CLI + MCP）。
- **对比本项目 `whitebox` 找出的唯一关键短板**：
  - 我们现有批处理每次重跑全城 900 m，且 `_walk_to()` 卡住时只报 `"卡住 (x,y,z)"`，不报撞了谁；
  - **直接抄这 3 个微探针**：
    1. `_walk_to()` 卡死/落水瞬间读取 `get_slide_collision()` 写入肇事碰撞体 `object_id` + 法线，并自动存一张 `walk_fail_<edge>.png`；
    2. 新增 `--walkleg=fromNode,toNode` 单路段 1 秒快测开关；
    3. `--shot` 截图时顺带打九宫格 9 条射线输出画面各区域对应的 `object_id` 与距离 JSON。
- **禁区**：不换引擎，也不允许通过运行态内存热改绕过 `masterplan.json` 的 SHA256 真相源锁。

---

### 11. World Labs Marble 多图升维 + Spark + Rosebud AI
- **核心机制与真实边界**：
  - **Multi-Image 双模式**：Auto Layout 要求相邻 2D 图保留 **20%–40% 共同地标重叠**；Direction Control 显式指定 `0°/90°/180°/270°` 方位角；配合 **Chisel** 粗模锁死几何再由世界模型长外观，导出 `.spz` 压缩高斯场交 `Spark` 渲染。
  - **真实短板**：① 导出的碰撞 `.glb` 是一体化三角面汤（Soup Mesh），无法单选建筑或联动改路宽；② 光照烤死且贴脸 1–2 m 拉丝雾化；③ 炊烟/水流靠离线视频重绘（100 credits/秒 MP4），实时自由漫游里是静止的。
- **本项目迁移落点**：
  - 阶段 4 选“画外街景目标图”机位时严守 **45°–75° 偏角 + 必框入至少 1 个已知总图地标做尺度/色温锚点**；同时在 Godot 给水面 `kind == 6.0` 加双层慢速噪声水纹与烟囱纸片粒子，用零成本实时动态反超静态 3DGS。

---

### 12. Anime Animation Production Skill（`calesthio/generative-media-skills`）
- **四大工业制片规范**：
  1. **Settei 不可变锚点词块（Anchor Token Block）**：同一座城所有生图调用共享完全一致的媒介与结构词块，只换机位与局部构件词，杜绝跨街风格漂移；
  2. **三级镜头尺度律**：`Establishing（总览抓大剪影与暗带）` → `Medium（街口抓檐廊遮挡与高差）` → `Pillow Shot / 枕镜头（2m 近景抓青苔、水渍、木纹静物呼吸感）`；
  3. **四元色彩脚本（Color Script & `kage` 影指定）**：显式锁定 `dominant_key（暖砂白 45%）` / `shadow_kage（冷青蓝灰暗部 30%，禁纯黑灰）` / `atmospheric_wash（海雾淡青 20%）` / `accent_pop（朱红点缀 ≤5%）`；
  4. **去 IP 署名工艺转译公式（规避吉卜力/CODA 拦截且防赛璐璐黑线串味）**：
     - 禁用：`Studio Ghibli style, Hayao Miyazaki anime`（既触发合规拦截，又常把人物赛璐璐黑描边混进建筑背景）；
     - 标准替代词块：`hand-painted architectural background illustration, Nicker poster color and transparent watercolor washes on cold-press cotton paper, visible wet-in-wet pigment blooms and dry-brush paper tooth, lineless architectural edges defined by warm sunlit ochre vs continuous cool slate-blue eave shadows, layered aerial perspective fading distant ridges into pale celadon mist`。

---

## 四、合成总配方：升级版「Architect-Native 图生水彩城」四层武器库

把上述 12 个项目的精华直接对准本项目刚暴露的两大现场问题（**港城 `street_A.png` 近景白模感** + **塞尚《加尔达讷村》冷启动 1–2 分**），无需大拆大建，只需植入 4 组确定性机制：

1. **读画与总图编译器升级（#1 `SceneAct` + #4 `3DHarnessBench` + #5 `LayoutVLM`）**
   - 读画前先拟合并暴露 `pixel_to_world_raycast(u, v)` 度量锚定工具；
   - 地标从裸 `box` 升级为 `Part` 组合原语，岸线/台地升级为相对折线 + `against_edge` 软松弛，斜坡建筑自动长 `WorldClaw` 式石砌台基（#2）。
2. **近景水彩渲染三件套补齐（#8 `anime-style` + #9 `Ghibli Sky` + #12 `Color Script`）**
   - `whitebox.gd` 树冠改**球面外扩平滑宏法线** + 三阶水粉色带与水彩树冠插片；
   - `runtime/whitebox.gd` 纯色天空换**三段非线性色温穹顶**（钴蓝→粉青中继→暖奶油白+海雾融山）；
   - `projection.gdshader` 补齐水彩冷暖 `void light()`（暗部冷青灰 `kage` 影指定，禁纯黑乘算）并把 `Facade_*` 纳入统一纸纹与远景投影。
3. **立面与插片生图防跑偏模板（#7 `Lemo-Opuscar` + #11 `Marble` + #12 `Craft Block`）**
   - 锁死去署名水彩工艺词块 + 零矢量黑框线 + 四边底色渐隐防 UV 接缝 + 补绘机位必带已知地标锚点。
4. **毫秒级自测微探针与物理门禁（#6 `NVIDIA Prep` + #8 `roundtrip` + #10 `ThreeDog.js`）**
   - 实走失败自动报碰撞 `object_id` 与现场截图，新增 `--walkleg` 单段快测与沿街 3D 挑檐净空 `cast_motion` 扫掠，日常迭代免去冗长多 Agent 空谈。
