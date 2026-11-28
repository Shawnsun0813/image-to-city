# 评审小组 1：领域主席（Area Chair）视角 · 新颖性与相关工作评估

日期：2026-11-27　|　角色：按 CVPR/SIGGRAPH 领域主席的标准审视　|　用途：内部研究笔记（不是对外交付物）

> 查证说明：下文每篇论文都附链接。凡是只看到摘要或搜索摘要、没读到正文的，标 **（仅摘要）**；完全没查到的，标 **UNVERIFIED**。所有截止日期都写明是**官方公布**还是**按往年推测**。

---

## 0. 一句话结论

**三个方向里，只有方向 1（按“步行能否走到、看得多近”来分配真实度预算）有一条能发表的缝隙，而且要包装成“评测基准 + 简单基线”，不能包装成“新的生成模型”。** 方向 2、3 已经被 2025–2026 年的工作挤满，并且需要 24 GB 以上的 NVIDIA 显卡，你的笔记本跑不了。

```
           新颖度   可行度(单人/核显/零预算)   建议
方向1        ●●●○○      ●●●●○                主攻：做成 benchmark + 预算分配基线
方向2(A线)   ●●○○○      ●○○○○                放弃作为主贡献；只当相关工作讨论
方向3(B线)   ●●½○○      ●○○○○                只保留“视角不一致 → 判定要不要做几何”这个小想法，用现成 API 小规模验证
```

---

## 1. 文献地图（2023–2026）

### 1.1 单图 → 可探索的 3D 场景 / 世界

| 论文 | 会议/时间 | 输入 → 输出 | 能“走进去”吗？ | 与本项目的关系 |
|---|---|---|---|---|
| WonderJourney · [CVPR 2024](https://openaccess.thecvf.com/content/CVPR2024/papers/Yu_WonderJourney_Going_from_Anywhere_to_Everywhere_CVPR_2024_paper.pdf) | CVPR 2024 | 单图/文字 → 一串相连的点云场景 | 沿相机路径看，不是自由行走 | 早期“从一张图出发”的代表 |
| WonderWorld · [arXiv 2406.09394](https://arxiv.org/abs/2406.09394) | CVPR 2025 | 单图 + 文字 → 高斯面元场景，<10 秒/场景（A6000） | 作者自己承认只有正面朝向的面，视角范围有限 | 证明“离开原画机位就露馅”是公认难题 |
| WonderPlay · [arXiv 2505.18151](https://arxiv.org/abs/2505.18151) | ICCV 2025 | 单图 + 动作 → 动态物理场景 | 否，重点是物理交互 | 关系弱 |
| HunyuanWorld 1.0 · [arXiv 2507.21809](https://arxiv.org/abs/2507.21809) | 2025-07 技术报告 | 文字/图 → 360° 全景 → 分层网格，可导出网格 | 可导入游戏引擎，但没有步行测试指标 | **可当基线**（开源、出网格） |
| HunyuanWorld-Voyager · [arXiv 2506.04225](https://arxiv.org/abs/2506.04225) | 2025-06 | 单图 + 相机轨迹 → 一致的 RGB-D 视频 | 否，输出视频+点云 | 方向 3 的“深度条件多视角”近亲 |
| Matrix-3D · [arXiv 2508.08086](https://arxiv.org/abs/2508.08086) | 2025-08 | 全景视频 → 3D 重建 | 可环视，无碰撞评测 | 低显存版仍要约 12 GB |
| Lyra · [arXiv 2509.19296](https://arxiv.org/abs/2509.19296) | ICLR 2026 | 单图 → 3D 高斯 | 否 | — |
| Lyra 2.0 · [arXiv 2604.13036](https://arxiv.org/abs/2604.13036) | 2026-04 | 单图 → 长距离可探索 3D 世界 | 摘要称“可用于实时渲染与仿真”（仅摘要） | 当下最强开源“走得远”的系统之一 |
| FlashWorld · [arXiv 2510.13678](https://arxiv.org/abs/2510.13678) | ICLR 2026 Oral | 图/文 → 3D 高斯，约 9 秒 | 否 | — |
| One2Scene · [arXiv 2602.19766](https://arxiv.org/abs/2602.19766) | ICLR 2026（仅摘要） | 单图 → 可探索场景 | 未见步行评测 | — |
| WorldExplorer · [arXiv 2506.01799](https://arxiv.org/abs/2506.01799) | 2025（仅摘要） | 文字 → “可完全导航”场景 | “导航”=相机能到处飞，不是角色走 | 注意“navigable”一词在视觉圈的含义 |
| NeoWorld · [arXiv 2509.24441](https://arxiv.org/abs/2509.24441) | 2025（仅摘要） | 单图 → 可探索世界，测试了油画、动漫风 | 否 | **唯一明确测过“绘画风格输入”的探索类工作** |
| Genie 3 · [DeepMind 博客](https://deepmind.google/discover/blog/genie-3-a-new-frontier-for-world-models/) | 2025-08 | 文字 → 实时 720p 可交互视频世界，记忆约 1 分钟 | 可以“走”，但不是 3D 资产，不能导进 Godot | 有限预览，不能当可复现基线 |
| World Labs Marble · [导出文档](https://docs.worldlabs.ai/marble/export/mesh) | 商用 | 图/文 → 高斯点云 + **碰撞网格 GLB** + 可选高质量网格 | **能**：官方就提供“给游戏用的简化碰撞体” | **最接近你的“看的用一套、走的用一套”思路的商用产品** |
| **WorldGen (Meta)** · [arXiv 2511.16825](https://arxiv.org/abs/2511.16825) | 2025-11 预印本 | 文字 → 程序化白盒 → 提取 navmesh → 以 navmesh 为条件生成 3D → 导入游戏引擎 | **能**；指标是“输入/输出 navmesh 的 Chamfer 距离”；**没有**角色实走或智能体测试 | **方向 1 最危险的竞争者**，见 §2 |

### 1.2 城市 / 城镇生成

| 论文 | 会议 | 要点 | 与本项目 |
|---|---|---|---|
| CityDreamer · [arXiv 2309.00610](https://arxiv.org/abs/2309.00610) | CVPR 2024 | 无界城市，NeRF 类渲染 | 鸟瞰、写实 |
| CityDreamer4D · [arXiv 2501.08983](https://arxiv.org/abs/2501.08983) | 会议未核实 | 加交通、可风格化 | 同上 |
| InfiniCity | **UNVERIFIED**（印象中 ICCV 2023，未查证） | 无限城市 | — |
| CityCraft · [arXiv 2406.04983](https://arxiv.org/abs/2406.04983) | 2024 | 扩散布局 + LLM 规划 + Blender | “LLM 写规则 → Blender 建城”路线 |
| CityX · [arXiv 2407.17572](https://arxiv.org/abs/2407.17572) | 2024 | 多智能体写 Blender 代码 + 视觉反馈修正 | 同上 |
| UrbanWorld · [arXiv 2407.11965](https://arxiv.org/abs/2407.11965) | 2024 | OSM → 布局 → 城市多模态模型设计 | 同上 |
| CityGenAgent · [arXiv 2602.05362](https://arxiv.org/abs/2602.05362) | 2026-02（仅摘要） | **街区程序 + 建筑程序**两级程序，可语言编辑 | **方向 2 的最近邻**（但输入是文字不是图） |
| SynCity · [ICCV 2025](https://openaccess.thecvf.com/content/ICCV2025/html/Engstler_SynCity_Training-Free_Generation_of_3D_Worlds_ICCV_2025_paper.html) | ICCV 2025 | 文字 → 逐格生成并拼接 3D | 拼接一致性 |
| Yo'City · [CVPR 2026](https://openaccess.thecvf.com/content/CVPR2026/html/Lu_YoCity_Personalized_and_Boundless_3D_Realistic_City_Scene_Generation_via_CVPR_2026_paper.html) | CVPR 2026 | 城市-片区-网格三级规划 + 自我批评扩展 | 和你的“总图 → 分区 → 地块”结构很像 |
| Sat2City · [ICCV 2025](https://openaccess.thecvf.com/content/ICCV2025/html/Hua_Sat2City_3D_City_Generation_from_A_Single_Satellite_Image_with_ICCV_2025_paper.html) | ICCV 2025 | 单张卫星图 → 3D 城市，约 1 分钟 | 俯视输入 |
| 3DTown · [arXiv 2505.15765](https://arxiv.org/abs/2505.15765) | 2025（仅摘要） | 单张俯视图 → 3D 小镇，免训练 | 俯视输入 |
| **Extend3D** · [CVPR 2026](https://openaccess.thecvf.com/content/CVPR2026/html/Yoon_Extend3D_Town-Scale_3D_Generation_CVPR_2026_paper.html) | CVPR 2026 | 单图 → 城镇级 3D，重叠潜空间分块，免训练；官方推荐 **24 GB NVIDIA**（[HF README](https://huggingface.co/spaces/SW-Yoon/Extend3D/blob/main/README.md)） | 已核实；**没有步行测试**；输入是航拍类图，不是透视绘画 |

**观察**：城市生成几乎全是“鸟瞰/卫星/航拍”视角 + “看起来像”的评测。**没有一篇以“行人透视绘画”为输入、再用“角色实走”评测的。** 这是真空地带。

### 1.3 图像 → 程序（逆向程序化建模）

| 论文 | 会议 | 要点 |
|---|---|---|
| Nishida et al. · [EG 2018 PDF](https://www.cs.purdue.edu/cgvlab/www/resources/papers/Nishida-EUROGRAPHICS-2018-Procedured_Modeling_of_a_Building.pdf) | Eurographics 2018 | 单张照片 → 建筑体量 + 立面/窗语法 |
| Zhang & Aliaga · [TSAS 2020 PDF](https://www.cs.purdue.edu/homes/bbenes/papers/Zhang20TSAS.pdf) | 2020 | 卫星图 → 城区地块逆向程序 |
| **Visual-to-Executable Procedural Reconstruction of Buildings** · [arXiv 2611.03143](https://arxiv.org/abs/2611.03143) | 2026-11（NeurIPS 2026 海报列表中出现，未核实） | 单张实拍 → 可执行 CGA 程序；单栋建筑 |
| 合成数据学逆映射 · [arXiv 2501.17044](https://arxiv.org/abs/2501.17044) | 2025（仅摘要） | 用 UE5 City Sample 规则造数据，Transformer 学“图→参数” — **就是你 A 线的做法** |
| DI-PCG · [CVPR 2025 补充材料](https://openaccess.thecvf.com/content/CVPR2025/supplemental/Zhao_DI-PCG_Diffusion-based_Efficient_CVPR_2025_supplemental.pdf) | CVPR 2025 | 图 → Infinigen 生成器参数 |
| CAD-Recode · [arXiv 2412.14042](https://arxiv.org/abs/2412.14042) | ICCV 2025 | 用 **100 万条程序化合成 CAD 程序** 训练 LLM 反推代码 — A 线“合成数据”的成熟范例 |
| MeshCoder · [arXiv 2508.14879](https://arxiv.org/abs/2508.14879) | 2025 | 点云 → Blender 代码 |
| 3D-GPT · [arXiv 2310.12945](https://arxiv.org/abs/2310.12945) | 2023 | 文字 → Blender 程序 |
| SceneCraft | 会议 **UNVERIFIED**（印象中 ICML 2024） | LLM 写 Blender 脚本 + 渲染比对内外循环 |
| VIGA · [arXiv 2601.11109](https://arxiv.org/abs/2601.11109) | 2026（仅摘要） | 写代码→渲染→和输入图比→改代码；附 BlenderBench |
| SceneMotifCoder · [arXiv 2408.02211](https://arxiv.org/abs/2408.02211) | 3DV 2025 Oral | 1–3 个例子 → 可复用元程序 |
| Infinigen · [arXiv 2306.09310](https://arxiv.org/abs/2306.09310) / Indoors · [CVPR 2024](https://openaccess.thecvf.com/content/CVPR2024/html/Raistrick_Infinigen_Indoors_Photorealistic_Indoor_Scenes_using_Procedural_Generation_CVPR_2024_paper.html) | CVPR 2023/2024 | 程序化世界生成器 |
| ShapeAssembly | **UNVERIFIED**（本轮未查） | — |

### 1.4 风格化 / 绘画 → 3D

| 论文/作品 | 要点 |
|---|---|
| StyleCity · [ECCV 2024](https://ecva.net/papers/eccv_2024/papers_ECCV/html/7682_ECCV_2024_paper.php) | 给**已有**城市网格做风格化纹理，可烘焙成贴图 |
| M2StyleGS · [arXiv 2604.03773](https://arxiv.org/abs/2604.03773)；Thinking Like Van Gogh · [arXiv 2601.10075](https://arxiv.org/abs/2601.10075)；AnyStyle · [arXiv 2602.04043](https://arxiv.org/abs/2602.04043) | 高斯点云风格迁移（都是“已有场景 + 换画风”，不是“从一幅画生成世界”）（仅摘要） |
| NeoWorld · [arXiv 2509.24441](https://arxiv.org/abs/2509.24441) | 测试过油画/动漫输入的探索式生成（仅摘要） |
| ArtNeRF | **UNVERIFIED**（没搜到） |
| 《Dordogne》 · [Game Developer 访谈](https://gamedeveloper.com/design/q-a-hand-painting-the-watercolor-world-of-i-dordogne-i-)、[Automaton 访谈](https://automaton-media.com/en/interviews/20230621-19630/) | 手绘水彩**投影**到低模；先定镜头再只画需要的角度；正在做支持 360° 移动的工具 — 已核实 |

### 1.5 “能不能走”的评测（walkability / embodied evaluation）

| 工作 | 怎么量“能走” | 局限 |
|---|---|---|
| WorldGen · [arXiv 2511.16825](https://arxiv.org/abs/2511.16825) | navmesh 先生成→条件生成→再提取→Chamfer 距离 | 无角色实走、无智能体任务；文字输入；Meta 内部数据 |
| Code4Scene · [arXiv 2609.36777](https://arxiv.org/abs/2609.36777) | Unreal 场景里固定跟随者走预设路线；“具身效用”= 物体可达 + 路线完成（细节在附录，未读全） | 室内/小场景，评的是编码智能体 |
| iARCS · [arXiv 2608.06161](https://arxiv.org/abs/2608.06161) | 可走区域最大连通块占比 + 可达物体比例（来自搜索摘要，未读正文） | 室内布局 |
| PhyScene（Code4Scene 引用，**UNVERIFIED** 链接） | 碰撞 + 可达性 | 室内 |
| World-in-World · [arXiv 2510.18135](https://arxiv.org/abs/2510.18135) | 主张用“具身任务成功率”而非画质评世界模型 | 评视频世界模型 |
| WorldScore · [ICCV 2025](https://openaccess.thecvf.com/content/ICCV2025/html/Duan_WorldScore_A_Unified_Evaluation_Benchmark_for_World_Generation_ICCV_2025_paper.html) | 相机可控性、3D 一致性、风格一致性等，含风格化世界 | **完全不测碰撞/可走** |
| GDMC 我的世界聚落生成赛 · [arXiv 1803.09853](https://arxiv.org/abs/1803.09853) | 人类评委四项 0–10 分：适应地形、功能（含可通行）、叙事、美观 — 已核实 | 方块世界，人工打分 |

### 1.6 “预算分配”的老祖宗（很重要，审稿人一定会提）

| 工作 | 要点 |
|---|---|
| Sillion, Drettakis, Bodelet 1997 · [EG Digital Library](https://diglib.eg.org/handle/10.2312/8378) | **城市漫游**：近处用真 3D，远处用“贴图替身（impostor）”，替身里再嵌少量几何处理**视差和深度跳变** — 已核实。这就是你“柱子要真几何、墙面可贴图”的 1997 年版本 |
| Décoret et al. 1999 多层替身 · [PDF](https://graphics.cs.yale.edu/sites/default/files/eg99-decoret.pdf) | 分层贴图网格做远景，城市漫游演示 |
| Billboard Clouds（Décoret 2003） | **UNVERIFIED**（本轮没搜到） |
| 视点相关 LOD 文献（2001–2006） | 按屏幕误差选几何/纹理精度 |
| 关卡修复：Zhang et al. AIIDE 2020 · [arXiv 2010.06627](https://arxiv.org/abs/2010.06627)；Bazzaz & Cooper 2024 · [arXiv 2410.23101](https://arxiv.org/abs/2410.23101) | 生成关卡后用约束求解器**最小改动修到可玩** — 你的“反例驱动修规则”在游戏 PCG 里有前身 |

**结论**：“近处/有视差的用几何，远处/平的用贴图”本身是 30 年老知识，**不是新意**。新的只能是：**(a) 在“由一幅画生成的世界”里，(b) 用“行人能走到哪、离多近”自动算出这个分配，(c) 用实走失败去回改生成规则，(d) 拿数字证明省钱又不掉质量。**

---

## 2. 三个方向逐一审稿

### 方向 1：步行驱动的真实度预算分配 + 反例修复

| 项 | 内容 |
|---|---|
| 最近邻 | WorldGen（navmesh 驱动生成）；Marble（渲染/碰撞分离）；Sillion 1997（几何/替身按视差分配）；Dordogne（只画镜头需要的）；关卡修复文献 |
| 真正新的 | ① 输入是**一幅透视绘画**而非文字/航拍；② “每个构件用几何 / 共享材质 / 生成立面 / 多视角生成”这个**四选一的决策由行人可达视点自动算出**；③ 实走失败（卡台阶、柱子跟墙渍一起滑）当作**反例**回改**规则**而不是修单个网格；④ 带成本账（美元/GPU 时）的评测 |
| 已经被做掉的 | navmesh 先行 + 生成（WorldGen）；可达性指标（Code4Scene/iARCS）；视差决定替身（Sillion）；约束修复关卡（AIIDE 2020） |
| 新颖度 | **3 / 5** |
| 必须成立的一句话 | **“在相同成本下，按行人视点分配真实度，比‘全部用几何’或‘全部用生成贴图’在步行通过率与离画视角的风格保真度上同时更好（或成本降一个量级而质量不降）。”** 没有这条带数字的曲线，审稿人会说“这是工程经验”。 |
| 风险 | 只做一幅画 = 案例研究，不是论文。至少要 **10–20 幅**不同城市画；WorldGen 若开源或出正式版，会被要求对比 |

“反例驱动（CEGIS）”这个说法：**可以用，但别当成主卖点**。审稿人会追问“你的规则空间是什么、有没有收敛证明”。建议降级为“failure-driven rule repair”，用一张“失败类型 → 改了哪条规则 → 再走一次通过”的表展示即可。

### 方向 2（A 线）：程序化城市生成器造训练数据 → 单图反推建筑规则

| 项 | 内容 |
|---|---|
| 最近邻 | CityGenAgent（两级城市程序）；Visual-to-Executable Buildings（单图→CGA）；arXiv 2501.17044（UE5 规则造数据学逆映射）；CAD-Recode（百万合成程序训 LLM）；DI-PCG；SceneMotifCoder；VIGA |
| 真正新的 | 只剩“**扰动地形后规则是否还能迁移**”这一个评测角度，以及“滨水坡地城镇”这个领域 |
| 新颖度 | **2 / 5** |
| 必须成立的一句话 | “从一张透视图反推的规则，换一块地形后重新编译，比直接生成几何的方法更保持原画特征（量化）。” |
| 可行性 | **很低**：需要训练/微调模型、成千上万张合成渲染图、NVIDIA GPU。你的核显 + 零预算做不了训练；只靠调用大模型 API 做“零样本”反推，则和 CityX/VIGA 的贡献重叠 |
| 建议 | 不做主贡献。把“地形扰动下的规则迁移”作为方向 1 基准里的**一个附加测试**（你已有 `masterplan.json` + `layout_impact`，扰动标高再编译几乎免费） |

### 方向 3（B 线）：世界/多视角生成模型在行人视点作画，用跨视角一致性决定“烘焙 / 做几何 / 退回规则”

| 项 | 内容 |
|---|---|
| 最近邻 | MVPaint（[CVPR 2025](https://cvpr.thecvf.com/virtual/2025/poster/33227)，多视角同步给网格上色）；WorldGen 第二阶段；Voyager/Lyra 2.0（深度条件、世界缓存）；StyleCity（城市网格风格化烘焙）；HunyuanWorld 1.0（前景物体单独成网格） |
| 真正新的 | **“视角之间画得不一致 = 这里需要真几何”** 这个**路由信号**。我没找到有人把多视角不一致度当成“几何还是贴图”的判据 |
| 新颖度 | **2.5 / 5**（信号新，管线不新） |
| 必须成立的一句话 | “跨视角不一致度能预测哪里会出现视差穿帮（与人工标注的穿帮位置显著相关），按它分配几何后穿帮率下降。” |
| 可行性 | **低**：多视角/视频生成模型本地跑不动；云端调用按张计费，几十个视点 × 101 个地块会超预算 |
| 建议 | 把这个“不一致度 → 要不要做几何”当作方向 1 中**四选一决策的一个输入特征**，在 1–2 个街区小规模验证即可 |

---

## 3. 最锋利的发表包装

### 标题（建议）

**Walk-In Fidelity: Benchmarking Painting-to-World Generation from a Pedestrian's Point of View**
（中文：《走进画里：从行人视角评测“由画生成世界”》）

### 一句话贡献

我们提出第一个以**角色实走**为核心的“单幅城市绘画 → 可行走 3D 世界”评测基准，并给出一个**按步行视点分配真实度预算**的简单基线，证明它在可达性与离画视角风格保真上，以约 1/10 成本达到或超过现有世界生成系统。

### 主表（Table 1）长这样

| 方法 | 可达率↑ | 卡住次数/100 m↓ | 地标回望识别率↑ | 原机位风格相似度↑ | 离画视角风格一致↑ | 视差穿帮率↓ | 成本（美元 / GPU 时 / 显存）↓ |
|---|---|---|---|---|---|---|---|
| HunyuanWorld 1.0（开源，出网格） | | | | | | | |
| Marble（商用，带碰撞网格） | | | | | | | |
| Extend3D（GLB） | | | | | | | |
| Lyra 2.0 / FlashWorld（高斯 → 提网格） | | | | | | | |
| 本文：总图白盒 + 全几何 | | | | | | | |
| 本文：总图白盒 + 全生成贴图 | | | | | | | |
| **本文：步行驱动预算分配** | | | | | | | |

### 主图（Figure 1）

```
 质量(walk-in fidelity 综合分)
   ▲                    ● 全几何（贵）
   │          ★ 预算分配（本文）
   │      ● Marble
   │  ● HunyuanWorld
   │● 全贴图（便宜但穿帮）
   └────────────────────────────▶ 成本（美元，对数轴）
```
左边放原画，中间放同机位还原，右边放“过桥后回头看”的行人截图 —— 一图说清“能走进去 + 回头认得出”。

### 基准与指标提案（Walk-In Fidelity Benchmark）

| 维度 | 指标 | 怎么测（尽量自动） |
|---|---|---|
| 可达性 | 可达率：总图中标为“可走”的目标点，被胶囊角色真正走到的比例 | Godot 自动寻路 + 胶囊碰撞（你已有 `--walktest`） |
| 顺畅度 | 每 100 m 卡住次数；台阶/坡度违规数 | 走测日志 |
| 结构忠实 | 原画中“可见”的地标/桥/水岸在 3D 里位置误差 | 用原画机位投影比对（你已有 compare.png 流程） |
| 回望可识别 | 过桥后回头，人/VLM 能否认出 3 个地标 | 固定机位截图 + 人工或多模态模型问答 |
| 风格保真 | 原机位：与原画的风格距离；离画视角：与原画风格的一致度 | 风格特征距离 + 小规模人评（2AFC） |
| 视差穿帮 | 横移时“贴图上的柱子跟着墙一起动”的比例 | 横移视频，人工或光流标注 |
| 来源诚实度 | 每个构件带“原画可见 / 推断 / 新增设计”标签的覆盖率 | 你已有 provenance 标签，这是**别人都没有的独特点** |
| 成本 | 美元、GPU 时、峰值显存 | 记账 |

数据集：**15–30 幅公有领域或授权的城镇绘画**（水彩、油画、版画；港口、山城、平原），每幅附人工标注的“必须能走到的点”和“必须认得出的地标”。规模小，但审稿人看重的是**协议**而不是数量（WorldScore 也是从协议出发）。

---

## 4. 投稿去向与现实胜率（单人、非工程背景、核显、近零预算）

### 4.1 截止日期（截至 2026-11-27）

| 会议 | 截止 | 状态 | 来源 |
|---|---|---|---|
| CVPR 2027 主会 | 2026-11-16 | **已过** | [官方日程](https://cvpr.thecvf.com/Conferences/2027/Dates) |
| CVPR 2027 研讨会（workshop） | 各研讨会自定；研讨会名单 2026-12-23 公布；往年论文截止多在 3 月中下旬（如 2026 年 AI4CC 是 3 月 23 日） | **推测 2027 年 3 月** | [官方日程](https://cvpr.thecvf.com/Conferences/2027/Dates)、[AI4CC](https://ai-for-content-creation.github.io/)、[AI4VA](https://ai4va-cvpr.github.io/) |
| CVPR 2027 会议 | 2027-06-20 至 24 | — | 同上 |
| SIGGRAPH 2027 技术论文 | 未公布；2026 年是 1 月 22 日 | **推测 2027 年 1 月下旬** | [跟踪站](https://www.getpaperpilot.com/deadlines/siggraph-2027.html)、[SIGGRAPH 2026](https://s2026.siggraph.org/program/technical-papers/) |
| SIGGRAPH Asia 2027 | 未公布；2026 年是 5 月 13 日 | **推测 2027 年 5 月** | [SA 2026](https://asia.siggraph.org/2026/submissions/) |
| 3DV 2027 | 2026-08-28 | **已过** | [官方 CFP](https://3dvconf.github.io/2027/call-for-papers) |
| Eurographics 2027 全文 | 2026-10-02 | **已过**；短文 2027 年未公布（2026 年短文截止在 4 月中） | [EG 2027](https://eg2027.isti.cnr.it/) |
| CHI 2027 全文 | 2026-09-10 | **已过** | [CHI 2027](https://chi2027.acm.org/) |
| **CHI 2027 海报（Posters）** | **2027-01-21 AoE**，4 页；会议 5 月 10–14 日匹兹堡 | 开放（页面写“已过”，疑似模板错误，请再核） | [CHI 2027 Posters](https://chi2027.acm.org/authors/posters/) |
| IEEE CoG 2027 | 未公布；2026 年全文 3 月 17 日 | **推测 2027 年 3 月中** | [CoG 2026 CFP](https://cog2026.fdi.ucm.es/cfp.html) |
| FDG 2027 | 未公布；2026 年全文 2025-12-15、短文 2026-03-30 | **推测全文 2026 年 12 月中、短文 3 月底** | [FDG 2026 CFP](https://digra.org/foundations-of-digital-games-2026-call-for-papers/) |
| NeurIPS 2027 数据集与基准 | 未公布 | **推测 2027 年 5 月** | UNVERIFIED |
| UIST 2027 | 未查 | **推测 2027 年 4 月** | UNVERIFIED |

### 4.2 胜率估计（领域主席的直觉，不是统计）

| 去向 | 适配度 | 胜率 | 理由 |
|---|---|---|---|
| CVPR 主会 / SIGGRAPH 技术论文 | 中 | **<5%** | 需要 10+ 幅画、多个重基线（要 24 GB 显卡）、强消融；单人且无 GPU 几乎不可能 |
| **CVPR 2027 研讨会 4 页扩展摘要**（AI4CC、AI for Visual Arts、3D 世界生成类） | **高** | **40–60%** | 非存档短文接受率高；“走进画里”的演示视频很抓眼；只需 3–5 幅画 + 自家管线 + 1–2 个可用 API 的基线 |
| **CHI 2027 海报** | 高（设计流程 + 人评） | **40–50%** | 建筑背景 + 来源标签 + “回头认得出地标”的人评，天然是 HCI 故事 |
| IEEE CoG / FDG 短文 | 高（游戏 PCG 社区懂“可玩性”） | **30–45%** | GDMC 社区就是评“能不能用、贴不贴地形”的；但需要 2027 年 CFP 确认 |
| SIGGRAPH 2027 海报 / Talks | 中 | 30–40% | 截止通常在 4 月前后（未核实） |
| Eurographics 2027 短文 | 中 | 15–25% | 需要更硬的技术点 |
| NeurIPS 数据集与基准 | 中（如果做成基准） | 10–15% | 要求数据规模、许可证、维护承诺 |
| 3DV / SIGGRAPH Asia 主会 | 中 | <10% | 同主会问题 |

---

## 5. 领域主席的建议路线

1. **主线 = 方向 1，包装成“基准 + 基线”。** 不要声称造了新生成模型。
2. **2027-01-21 前**：投 CHI 2027 海报（4 页）。内容：1 幅水彩港城 + 2–3 幅其他城镇画、步行评测协议、来源标签、10–15 人的“回头认地标”小人评。
3. **2027 年 3 月**：同一材料加上 1–2 个基线（Marble 用商用额度、HunyuanWorld 1.0 用 HF 在线演示或借卡），投 CVPR 2027 研讨会扩展摘要；同时看 CoG 2027。
4. **方向 2、3 的可保留部分**：地形扰动迁移测试、跨视角不一致度，都作为基准里的**附加指标**，不单独成文。
5. **必须补的短板**：Godot 自动走测要能对“别人的 GLB/碰撞网格”同样跑（把你的 `--walktest` 变成通用评测器 —— 这是论文真正的工具贡献）。

---

## 6. 本轮未能核实的项目

- InfiniCity、ShapeAssembly、ArtNeRF、Billboard Clouds、PhyScene 的链接与会议：**UNVERIFIED**
- SceneCraft 的会议（ICML 2024）：**UNVERIFIED**
- WorldGen 是否已被某会议接收：未见会议信息（预印本）
- Code4Scene 的具身效用指标细节在附录，未读全
- iARCS 的可走性定义来自搜索摘要，未读正文
- Lyra 2.0 是否提供碰撞网格/智能体测试：摘要未提，未核实
- SIGGRAPH 2027、CoG 2027、FDG 2027、NeurIPS 2027、UIST 2027 截止日期均为**推测**
