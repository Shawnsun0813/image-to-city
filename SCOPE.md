# 项目范围定义（SCOPE.md）

> **版本**：v2.0 · 2026-11-30
> **状态**：已批准生效（Shixuan 2026-11-30 批准两阶段 Image-to-City 范围），取代 v1.0（v1.0 原文见 git 提交 `c026a25`）。已同步 `WORKFLOW.md`（v2.1）与 `README.md`。
> **检查点**：`c026a25`（六类建筑原语，重定位前最后一次提交）。

---

## 0. 终极愿景：Image-to-City

**一张参考图 → 空间正确、可行走、可按 ID 修改、并且画面忠实于原图的三维城市。**

分两个先后阶段交付：

| 阶段 | 内容 | 状态 |
|---|---|---|
| **M1 建筑师骨架与工具核心**（核心护城河） | 结构层 + 构图层；标准 `.glb` 白模 + `cameras.json` 交接包；单城 < $0.50、单次 Patch < $0.05；5–10 位真实用户测试 | **主线推进** |
| **M2 视觉皮肤插件**（下一阶段，已用探针启动） | 画法外观作为插件：单帧重绘探针 → 多视角 UV 烘焙，或外部神经渲染器（如 Atlas Chisel）；输入是 M1 的 `whitebox.glb` + `cameras.json` | **探针阶段** |

M2 只消费 M1 的输出，不回头改结构；M1 的门禁不依赖 M2。

## 1. Product Definition and Target Users

**M1 产品**：AI 建筑师工具。输入一张参考图，输出空间正确、可行走、可按 ID 局部修改的三维城市白模（标准 `.glb`）及机位交接包。

| 主要用户 | 用它做什么 | 现在的替代做法 |
|---|---|---|
| 独立 / AA 游戏关卡设计师（Unreal、Unity、Blender、Godot） | 概念图 → 可走的灰盒关卡，再按 ID 改路宽、楼高、台地 | 手工搭灰盒，1–3 天 |
| 影视预演与概念团队 | 参考图 → 可摆机位的空间骨架 | 手工建模或 2.5D 拼贴 |
| 做早期体量研究的建筑师 | 参考图 → 地形 + 街道 + 体量方案，快速改参数 | SketchUp / Rhino 手推 |

**相对 World Labs Atlas 的核心价值**：神经世界模型输出的是视觉高斯点云，干净地走路、按 ID 局部修改都很难。我们拥有确定性、物理上可走、可用 Patch 修改的空间骨架；M2 再把画面皮肤贴到这副骨架上。

## 2. Layer Ownership

| 层 | 阶段 | 状态 | 包含内容（现有代码） |
|---|---|---|---|
| **第 1 层 结构层** | M1 核心护城河 | 主线推进 | Architect IR（`tools/architect_ir/`：Full Mode、字节冻结的 Patch Mode、编译器静态预检、单次结构化调用）、确定性城市编译器（`coldstart/tools/compile_city.py`）、六类建筑原语、行走碰撞体 |
| **第 2 层 构图层** | M1 核心 | 主线推进 | 原画机位对齐（移轴拟合）、视线 / 围合筛选的步行机位、建筑师诊断视图（`--clay` 三视图）、`cameras.json` |
| **第 3 层 画法层** | M2 插件 | 探针阶段；Godot 着色器调参冻结 | 单帧重绘探针 → 多视角 UV 烘焙到 `whitebox.glb`，或外部神经渲染器；不阻塞 M1 |

## 3. Explicit Non-Goals (Frozen)

- 不跑外循环自进化（`evolve/`、r02），不做多轮 LLM 调试循环。
- 不再迭代 Godot 画法着色器与贴图包（`painterly.gdshader` 笔触、`texture_pack.py`、描边微调）。M2 走插件路线。
- 取消「像原画 ≥ 3.5」的 VLM 盲审门禁。
- M1 外部用户验证通过前，不跑 T1–T4 留存画基准。
- 交付不再绑定 Godot：以标准 `.glb` 为准。

## 4. M1 Acceptance Criteria (Five Measurable Gates)

| 门禁 | 衡量什么 | 通过标准 |
|---|---|---|
| **G1 空间正确（三视图白模审查）** | `--clay` 输出的哑光白模（无贴图、无高光）与输入图对照 | (a) `clay_painting.png`：地形轮廓、体量层级、地标位置吻合；(b) `clay_section.png`：连续坡面、勒脚落地、没有无来由的高挡墙；(c) `clay_nolli.png`：街道虚空间清楚、肌理不是兵营式排房 |
| **G2 物理可走** | 确定性实走测试 | PASS；可走路线 100% 连通；人体尺度正确；街道入口悬空 0 处 |
| **G3 Patch 可改** | 在加尔达讷上做 3 个真实局部修改（改一条街宽；调一组房的高度 / 退线；改一块台地或一组树） | 未点名对象 100% 字节冻结；静态预检 PASS；实走 PASS；每次重建 < 15 秒 |
| **G4 跨引擎导出** | `export/<city>/whitebox.glb` + `cameras.json` + 深度图 | 节点 ID 直接来自 architect_ir ID 且稳定；地形 / 街道 / 楼栋 / 地标 / 植被各自成节点；UV 无重叠；碰撞网格以 `_col` 后缀单独导出；标准哑光材质；无描边壳；可导入 Blender、Unreal、Unity、Godot、Atlas Chisel |
| **G5 单位成本 + 外部用户验证** | 成本与真实需求 | 单城生成 API < $0.50（目标 < $0.10，默认 Sonnet 5.5），单次 Patch < $0.05；录 60 秒端到端 Patch 演示；5–10 位目标用户用自己的参考图试用，测节省时间与付费意愿（$29 / 10 城，或工作室定制试点） |

**M2 进入条件**：单帧重绘探针（≤ $1）在几何保持、地标位置、不凭空加物体三项自动指标通过，且 Shixuan 人工对比认可，才开始多视角 UV 烘焙。

## 5. Sync Rule

本文件 v2.0 已由 Shixuan 批准。`WORKFLOW.md`、`README.md` 跟随本文件；以后修改范围，先改本文件并经 Shixuan 确认，再同步另外两份。

---

*Drafted by Claude (Anthropic), based on the direction of Shixuan Sun.*
