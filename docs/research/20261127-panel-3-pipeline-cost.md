# 专家组 3 · 流程与成本：从“一张画 → 可走的城”找新方法（2026-11-27）

视角：游戏/VFX 技术总监（开放世界、程序化、Houdini、外包成本）+ 生成式 AI 管线。
依据：`WORKFLOW.md`、`verification/reviews/`（10 份评审）、`verification/handoff/art-to-builder.md`、`config/facades.json`、`verification/concept/A_quay/versions.json`、`reports/masterplan/compiled.json`、`verification/whitebox/walk.json`、`bench-720p.json`。
行业说法均附来源；查不到一手资料的标 **[未查证]**。

---

## 0. 一句话结论

- **钱不是瓶颈，回合才是。** API 累计 $0.40；但同一批问题（树、天空、屋顶）反复出现 3–8 轮评审。真正的成本是“回合数 × 每轮 30 分钟”和“等人拍板”。
- **建议主打一个新方法：“步行暴露度预算”（realism budget）+“反例工单”闭环。** 前者决定钱花在哪面墙，后者决定一个问题几轮内关掉。两者都能在这台笔记本上离线跑、能量化，也能画出一张“成本—质量”图。
- “来源标签驱动花钱”单独做不成立（现在 108 个地块全标“新增设计”）；改成 **来源标签驱动“验收方式”** 才有用。

---

## 1. 现状价值流（Value Stream）

### 1.1 一天里实际发生了什么（2026-11-26，据评审与日志时间戳）

| 时间 | 事件 | 谁做 | 花费 |
|---|---|---|---|
| 12:20 | V1 白盒评审 r1：6 项平均 2.2 分 | 评审 agent | 0 |
| 13:00 / 13:15 / 13:40 | 白盒 r2、美术 gables、art2 三轮 | 主控 + 美术 + 评审 | 0 |
| 13:50 / 14:15 | 原画投影 v1 → 修正 | 主控 + 评审 | 0 |
| 15:40 | A 码头街口“目标图”2 张 | 主控调 API（Gemini 图像模型） | $0.115 |
| 16:04 | 状态盲评 | 评审 | 0 |
| 16:23 | 单面墙立面 1 张 + 复用 1 面 | API | $0.047 |
| 16:30 / 17:00 | 补绘 r1、立面直贴 r2 | 评审 | 0 |
| 17:12–17:14 | 立面库 A_single：4 张通过 + 1 张退回 | API | $0.238 |
| 17:45 | 立面库 r3：“部分达标” | 评审 | 0 |

- **5.5 小时，10 轮评审，约 33 分钟/轮。**
- 自动部分很快：`city.ps1 whitebox`（总图编译 → Godot 生成 → 实走 938 m → 截图）日志显示约 1–2 分钟。
- **流动效率 ≈ 2 分钟机器时间 / 33 分钟一轮 ≈ 6%**。其余时间花在 agent 改代码、出图、写评审、等决定。

### 1.2 价值流图

```
 ┌────────┐  人工   ┌──────────┐ 脚本 ~1min ┌─────────┐ Godot ~1min ┌──────────┐
 │ 原画+  │───────▶│ 总图 JSON │──────────▶│ 白盒生成 │───────────▶│ 实走+截图 │
 │ 补充图 │ 阶段1-2 │ (主控)   │  plan 检查 │ whitebox │  walk 938m │ 同机位    │
 └────────┘        └──────────┘            └─────────┘   0 问题    └────┬─────┘
      ▲                 ▲  ▲                                             │
      │                 │  │ 空间请求 R1–R9（handoff 文件）               ▼
      │                 │  └──────────────┐                     ┌──────────────┐
      │       ┌─────────┴───┐  ~10-20min  │                     │ 美术 agent    │
      │       │ 主控改规则   │◀────────────┼─────────────────────│ 改色/明暗     │
      │       │ whitebox.gd │             │                     │ art_direction │
      │       └─────────────┘             │                     └──────┬───────┘
      │             ▲                     │                            │
      │             │ Top3 问题（像素坐标+色值+谁修）                    ▼
      │       ┌─────┴──────┐   5-10min   ┌──────────────┐  API $0.05/张 ┌────────┐
      │       │ 独立评审    │◀────────────│ 截图 + 目标图 │◀─────────────│ 出图    │
      │       │ 每任务一次  │             │ （投影开/关） │  12s/张       │ 立面库  │
      │       └─────┬──────┘             └──────────────┘               └────────┘
      │             │
      │   ⏸ 等用户拍板（天空带/机位：13:40 提出，至今“待用户定”）
      └─────────────┘
   ◀──── 返工环：同一问题跨 3–8 轮仍在 Top3（树冠、天空、屋顶缺面、素色块）────▶
```

### 1.3 返工证据：问题“半衰期”

| 问题 | 首次出现 | 最后一次仍未修 | 跨越轮数 | 卡在哪 |
|---|---|---|---|---|
| 树冠是折面/方块 | 12:20 r1（“树是立方体”） | 17:45 r3 | **≈8 轮** | 每轮都被更大的问题挤出 Top3，没人“拥有”它 |
| 原画机位没天空/瀑布 | 12:20 | 状态表“待用户定” | ≈5 轮 | 是**人的决定**（拟合误差 22.9→116 px 的取舍），不是技术问题 |
| 屋顶只剩一条斜线 | 13:00 | 14:15 | 4 轮 | **派错人**：评审写“画面/美术修”，实为几何（单面/法线） |
| 大面积素墙/崖壁 | 12:20 | 14:15（R6 推到 V2） | 4 轮 | 规则级问题被当实例修 |
| 悬空梁、紫色斜杆 | 17:00 | 17:45 | 2 轮 | 几何 bug，未进回归 |

- 评审写得已经很具体（像素坐标、色值、谁修），**但它的单位是“截图上的区域”，不是“生成规则”**。修完一个机位，相邻机位又冒出来。
- “谁修”分派有错（屋顶），说明评审只看图时分不清“空间 vs 画面”。

### 1.4 成本与产出（截至 2026-11-26）

| 项 | 数 |
|---|---|
| API 累计 | **$0.40**（目标图 2 张 $0.115；立面 6 次调用 $0.285，含 1 次退回） |
| 单张图 | $0.047–0.059，11–20 秒 |
| 出图一次通过率 | 5 张立面里 3 张直接可用，1 张退回（门窗尺寸错），1 张需后处理（照抄模板灰带）→ **60%** |
| 复用 | A_single 立面库 4 张 → 自动铺 **23 面墙**，≈ **5.8 面墙/张，≈$0.01/面墙** |
| 地块 | 108 个；**来源标签 100% 是“新增设计”** |
| 可走 | 938 m，6 区，11 段，0 问题 |
| 性能 | 720p 54.6–59.9 fps，p95 18–24 ms，draw call 103–142（有余量） |
| 街面水彩闸门 | 仅“单层临水屋”**部分达标**；6 区中 0 区完整达标 |
| **未记录** | agent token/订阅成本、人工介入次数、人工等待时长（WORKFLOW v1.4 要求记，但还没有数） |

**瓶颈判断**：① 回合延迟和问题回流；② 人的决定排队（天空带）；③ 没有“哪面墙值得花钱”的客观依据，只能靠评审一张张截图指出来。API 钱远不是约束。

---

## 2. 行业怎么做：谁花大钱、谁走便宜路

| 案例 | 做法 | 决定“贵/便宜”的规则 | 来源 |
|---|---|---|---|
| **Dordogne**（Un Je Ne Sais Quoi） | 纸上水彩 → 相机投影到低模；光影画在画里 | **先定镜头运动，再决定画什么**；简单场景 2–3 次投影，大场景 5–7 次 + 少量贴图道具 | [Automaton 访谈](https://automaton-media.com/en/interviews/20230621-19630/)、[Game Developer Q&A](https://gamedeveloper.com/design/q-a-hand-painting-the-watercolor-world-of-i-dordogne-i-) |
| **Sable**（Shedworks，2 人） | 线描 + 平涂后处理 | **画风本身就是省钱决定**：选“快做、快改、风格统一”的外观；远处描边淡出 | [Game Developer GDC22](https://www.gamedeveloper.com/marketing/how-shedworks-refined-the-art-of-sable-in-pursuit-of-readability)、[GDC Vault](https://gdcvault.com/play/1027721/The-Art-of-Sable-Imperfection) |
| **Tchia**（Awaceb，小团队） | 饱和卡通 | **少数几种纹理形状反复用，只改颜色明度** | [Unreal 访谈](https://www.unrealengine.com/en-US/developer-interviews/tchia-is-a-beautiful-ambitious-undertaking-from-a-small-indie-studio) |
| **Townscaper** | 不规则网格 + 规则拼块（WFC 类），确定性优先级 | 少量手做模块，**规则在角点上**，一次点击改 8 块 | [Game Developer](https://www.gamedeveloper.com/game-platforms/how-townscaper-works-a-story-four-games-in-the-making)；对偶网格细节 **[未查证一手资料]** |
| **Horizon Zero Dawn**（Guerrilla） | 密度图 → 抖动离散为点云；ecotope 决定资产类型 | 美术画**规则和密度**，不摆实例；要求确定性、局部稳定（改一处不牵动全图） | [GDC17 幻灯片](https://www.guerrilla-games.com/media/News/Files/GDC2017_VanMuijden_GPUBasedProceduralPlacementInHorizonZeroDawn.pdf) |
| **AC Unity / Syndicate**（Ubisoft） | 重复模块搭楼；大部分建筑缩到 1/2–1/3，**巴黎圣母院接近 1:1** | **地标 = 天际线识别 → 真尺度、专做**；普通楼模块化；约 1/4 建筑有室内（可进入 = 贵） | [Pinault 访谈](https://www.pinaultcollection.com/en/node/56)、[Game Informer](https://gameinformer.com/games/assassins_creed_unity/b/xboxone/archive/2014/06/10/ten-things-you-need-to-know-about-assassin-s-creed-unity.aspx)；Syndicate 程序化工具细节 **[未查证，GDC Vault 付费]** |
| **Matrix Awakens / City Sample**（Epic） | Houdini + 规则处理器生成城市 | 22–24 套模块化套件、2000+ 网格覆盖整城 | [CG Channel](https://www.cgchannel.com/2022/04/download-epic-games-free-city-sample-assets-for-ue5)、[Epic 文档](https://dev.epicgames.com/documentation/unreal-engine/city-sample-quick-start-for-generating-a-city-and-freeway-using-houdini) |
| **Sunset Overdrive**（Insomniac） | Trim sheet + UV 脚本 + 专用 shader | 小环境组撑开放世界：**一张贴图条带服务很多网格** | [GDC Vault](https://gdcvault.com/play/1022323/The-Ultimate-Trim-Texturing-Techniques) |
| **Fortnite / UE HLOD** | 远处用 HLOD + 八面体 impostor | **屏幕占比/距离**决定换成贴片 | [Epic Impostor Baker](https://dev.epicgames.com/documentation/en-us/unreal-engine/impostor-baker-plugin-in-unreal-engine)、[HLOD 文档](https://dev.epicgames.com/documentation/en-us/unreal-engine/world-partition---hierarchical-level-of-detail-in-unreal-engine) |
| **CryEngine 贴图密度规范** | 按 texel/m 分配 | “玩家永远到不了的远崖、远楼不值得花 texel；常在近处的才加” | [CryEngine 文档](https://www.cryengine.com/docs/static/engines/cryengine-5/categories/23756816/pages/25535458) |
| **外包价格** | 按件或按时 | 3D 道具 $500–2,500；3D 环境 $1,500–12,000；3D 时薪 $25–150；另加 20–30% 隐性成本 | [Pixune](https://pixune.com/blog/game-art-outsourcing-price/)、[RocketBrush](https://rocketbrush.com/blog/game-art-outsourcing-prices-complete-pricing-breakdown)（**卖方博客，仅作量级**；单栋建筑价无公开数据 **[未查证]**） |

### 行业“英雄 vs 便宜”的五条经验法则

1. **到达性**：玩家到不了的 → 背景（贴图/投影/impostor）。
2. **距离 + 屏幕占比**：LOD、HLOD、texel 密度都按它切。
3. **识别性**：天际线上的地标专做、接近真尺度（圣母院）。
4. **交互性**：能爬、能进、能拿的东西才做几何和室内。
5. **画风兜底**：选一种“便宜也好看”的画风（Sable、Tchia），让大部分表面能共享材质。

**关键观察**：这五条在行业里**都是人工判断**——美术总监和关卡设计师凭经验在关卡图上画圈。CryEngine 规范是“写给人看的指南”，不是自动系统。研究里有按可见度自动分配纹理容量的例子（[4DGS 纹理容量分配](https://arxiv.org/pdf/2609.29963)、Sony 等“最优纹理内存分配”专利），但**用玩家可走路径 + 横移视差来决定“做几何还是贴图还是生成图”**，我没找到先例 **[检索有限，不能断言完全没有]**。

---

## 3. 新方法候选：逐个判断

评分：新颖性（相对行业 + 相对通用“agent 造世界”）/ 可测量 / 本机可做。★ 越多越好。

| # | 候选 | 新颖 | 可测 | 本机 | 结论 |
|---|---|---|---|---|---|
| A | 步行暴露度预算分配器 | ★★★ | ★★★ | ★★★ | **主打** |
| B | 反例工单 → 规则修复闭环 | ★★ | ★★★ | ★★★ | **主打（与 A 配套）** |
| C | 来源标签决定“验收方式”（而非花钱多少） | ★★ | ★★ | ★★★ | 采用，改写原提议 |
| D | 复用台账 + 同视野去重 | ★ | ★★★ | ★★★ | 作为 KPI，不算新方法 |
| E | 三角色分工 + 分层评审 | ★ | ★★ | ★★★ | 保留分工，**砍掉一半 LLM 评审** |
| F | 每区成本—质量 Pareto 曲线 | ★★ | ★★★ | ★★★ | 作为实验产出（第 5 节） |
| G | “每区人工介入次数”作主 KPI | ★★ | ★★★ | ★★★ | 采用，并加“决策等待时长” |

### A. 步行暴露度预算（Walk-Exposure Budget）— 主打

**想法**：WORKFLOW 里已有一句好规则——“想象玩家向旁边走一步，被挡住的东西会不会露出来？”现在这句话靠人和评审去想。把它**自动化成一个探针**：

```
可走网络（walk.json 的 11 段 + 街口）
   │  每 2 m 撒一个人眼点（眼高 1.55 m），每点 8 个朝向
   ▼
对每个表面（墙/屋面/构件，按 object_id + face）记录：
   d_min   最近距离
   A_max   最大屏幕占比
   P       横移 1 m 时，前后遮挡关系变化的像素比例（视差）
   T       在多少个采样点可见（曝光次数）
   ▼
分档（每档对应一种做法和单价）
```

| 档 | 判据（初值，实验校准） | 做法 | 单价 |
|---|---|---|---|
| T0 背景 | 不可达，或 d_min > 60 m | 原画投影 / 远景绘景 / 共享材质 | ≈$0 |
| T1 共享 | A_max < 3%，P 低 | 共享水彩材质（木、灰泥、瓦） | ≈$0 |
| T2 库立面 | A_max 3–25%，P 低 | 立面库变体直贴 UV | ≈$0.01/面墙（复用摊薄） |
| T3 专属立面 | A_max > 25% 且曝光次数高 | 单面墙专属生成 | ≈$0.05/面 |
| T4 几何 | **P 高**（柱、深檐、柜台、转角） | 拆成真实几何 | 0 API，但耗 agent 回合 |
| T5 多视角 | 地标 + P 高 + 曝光极高 | 多视角补绘（预留） | 未定 |

- **新在哪**：行业按“距离/屏幕占比”分 LOD，但**不按视差决定“该做几何还是贴图”**，也不连到“生成一张图花多少钱”。这里把三件事接在一个数上。
- **为什么适合本项目**：Godot 已有胶囊实走和对象 ID 渲染（`03_ids.png`），探针只是多跑一遍离线射线/ID 统计，CPU 即可，不靠显卡。
- **怎么证明有用**：①同样的钱，按分档花 vs 平均花，盲评分谁高；②分档预测“显平”的表面，与评审实际指出“像贴纸/显平”的区域重合率（命中率）。
- **风险**：视差阈值要校准；树冠这类“半透明体积”需要单独一档（它是目前最大的问题，见 1.3）。

### B. 反例工单闭环（Counterexample-Guided Rule Repair）

**想法**：把评审的每条问题从“截图坐标”变成**机器可重放的反例**：

```
反例工单 = { 机位(eye/target/fov), object_id(由 ids 图自动反查), 失败类型, 归属规则, 期望 }
例: { cam:"street_A", obj:"lot.A.quay.*.roof", type:"屋面缺面", rule:"whitebox.gd roof()", expect:"人视点可见屋面" }
```

- 修复改的是**规则**（`lot_rules`/`whitebox.gd` 函数），不是那一栋。
- 每张工单变成**永久回归机位**；规则改完，所有历史反例 + 3 个随机新机位都要过，才算关单。
- 失败类型用固定词表（缺面/穿模/显平/重复/素色块/色偏/遮挡错），自动决定“空间 or 画面”，**修掉“派错人”问题**（屋顶案例）。
- 树冠这类“一直被挤出 Top3”的问题，因为是工单不是 Top3 列表，不会消失。
- **新在哪**：游戏行业有截图回归测试和 bug 单，但单子挂在“实例/关卡”上；程序化行业改规则但靠人复查。**把盲评反例绑定到生成规则 + 自动回归**，对“agent 造世界”是新的流程环节（形式上借用 CEGIS 反例引导合成的思路）。
- **量什么**：问题半衰期（轮）、复发率、派错率、每张工单平均修复回合。

### C. 来源标签：决定“怎么验”，不是“花多少”

- 原提议是“原画可见 → 多花，新增设计 → 少花”。**现状不支持**：108 个地块全标“新增设计”；而且原画可见的地方反而**最便宜**（可直接投影/取色）。
- 改法：

| 来源 | 生成怎么做 | 验收怎么做 |
|---|---|---|
| 原画可见 | 投影或从原画取样，便宜 | **严格对比原画**（像素差、轮廓、遮挡），LLM 评审重点看这里 |
| 根据原画推断 | 规则 + 库立面 | 与原画**同类元素一致**（色板、开间节奏）——可自动 |
| 新增设计 | 库立面、生成图 | 只验**风格一致 + 无重复 + 不显平**，基本可自动 |

- 好处：LLM/人工评审只花在“原画可见”那一小块；其余交给自动检查。前提是先把标签从地块级细到**面级**（某栋楼正面可见、背面新增）。

### D. 复用台账（作为 KPI）

- 已有雏形：`facades.json` 记了每张图的钱、秒、模型、退回原因。补两列：**覆盖了几面墙**、**同一视野是否出现重复**。
- 行业 trim sheet / 模块套件早就这么干，**不算新方法**；但“每张生成图覆盖 N 面墙 × 同视野零重复”是一个好报告指标。

### E. 三角色分工：值不值？

- **值的部分**：`art-to-builder.md` 里 R1–R9 写得清楚、带验收标准，R3/R4/R7/R8 当轮完成；R1 被主控用数据（拟合误差 22.9→116 px）挡回并转交用户——这是分工的价值：**权限边界让问题不被颜色掩盖**。
- **贵的部分**：每轮都跑一次完整 LLM 评审，Top3 常重复上一轮未修项；10 轮里至少 5 轮的 Top3 有“同上轮”。
- **建议**：
  - 每次构建：只跑**自动闸门**（原画机位像素差 9.3% 这类、三阶明暗、重复检测、反例回归、实走）——0 token。
  - 每个“街道类型”收尾：跑一次 LLM 盲评（保持项目规则“每任务一次”，但把“任务”定义为一个街道类型，而不是每次改动）。**此条需用户确认，属于 WORKFLOW 修订。**
  - 人：只处理“决策队列”（品味、机位、画风），每条带两张对比图和推荐，限时回复。

### G. 人工介入作主 KPI

- 行业外包按“件”计价；本项目的真实稀缺资源是**Shixuan 的注意力**。
- 记两个数：**每区人工介入次数**（挑图、标点、拍板、手修）和**决策等待时长**（天空带从 13:40 等到现在）。这是 pitch 里最有说服力的数：“一个人 + agent，N 次介入做完一个区”。

---

## 4. 成本模型与 KPI

### 4.1 成本模型

```
每区成本 C = API$ + Agent$ + 人工分钟 × 时薪 + 墙钟时间(机会成本)

API$    = Σ 生成次数 × 单价 / 通过率             (现状: $0.05 / 0.6 ≈ $0.08 每张可用图)
Agent$  = Σ 每轮 token × 单价                   (现状: 未记录 → 必须先补)
人工     = 介入次数 × 平均分钟                    (现状: 未记录)
```

- 现状估：API 只占总成本的零头。**下一步第一件事是给每轮记 token**，否则成本图会低估 1–2 个数量级 **[推断，未测]**。
- 对照外包量级：一栋手绘风格建筑外包 ≈ 一个 3D 道具到一个小环境，$500–2,500 **[卖方博客，量级参考]**；本项目一面库立面墙 ≈ $0.01 API。**不能直接比**——外包交付的是终稿，这里是“部分达标”。pitch 只能说“边际出图成本”，不能说“总成本便宜 10 万倍”。

### 4.2 KPI 表（论文/路演可报）

| KPI | 定义 | 现状 | 目标（2 周后） |
|---|---|---|---|
| **$/区 @ 盲评 ≥3.5** | 达到质量线时的 API+token 成本 | 无区达标 | A 区给出一个数 |
| **分钟/区 @ 盲评 ≥3.5** | 墙钟时间 | — | 同上 |
| $/可走米 | 成本 ÷ 实走里程（938 m 全城） | $0.40 / 938 m（不含 token） | 分区报 |
| 复用比 | 被覆盖墙面数 ÷ 生成图数 | 23/4 ≈ 5.8 | ≥10 且同视野 0 重复 |
| 生成一次通过率 | 直接可用张数 ÷ 调用次数 | 60% | ≥80%（模板改进） |
| 几何面比例 | T4 档面积 ÷ 可见面积 | 未测 | 由探针给出（预计 <15%）**[推断]** |
| 问题半衰期 | 一个问题从出现到关闭的轮数 | 2–8 轮 | ≤2 轮 |
| 复发率 | 已关问题再出现的比例 | 未测 | <10% |
| 派错率 | “空间/画面”分错的比例 | ≥1 例/10 轮 | 0（词表自动派） |
| 人工介入/区 | 拍板、挑图、手修次数 | 未测 | 记录并下降 |
| 决策等待时长 | 从提请到用户答复 | 天空带 >1 天 | <4 小时 |
| 720p 帧率 | 本机实测 | 54.6–59.9 fps | 保持 ≥30（有余量花在几何上） |

**质量分怎么定才可信**：
- 机位：从可走网络**随机抽 30 个没参与生成的机位**（固定种子）+ 每个机位横移 1 m 一对。
- 打分：2 个互不知情的评审 agent 各打 1–5 分（6 项），**每张打两遍测噪声**；Shixuan 抽 10 对做“二选一”校准。
- 报均值 + 置信区间；两评审分差 >1 的机位单列。

---

## 5. 两周实验：做出一张“成本—质量”图

**要回答的问题**：同样的钱，按“步行暴露度”分配，比平均分配好多少？

**目标图**：

```
盲评分
 4.0 ┤                         ●───● 暴露度分配
     │                  ●─────╱
 3.5 ┤ ─ ─ ─ ─ ─ ─ ─ ─╱─ ─ ─ ─ ─ ─ ─ ─ ─  质量线
     │          ●───╱          ○───○ 平均分配
 3.0 ┤        ╱          ○────╱
     │   ●──╱      ○───╱
 2.5 ┤ ○●     ○──╱
     └──┬──────┬──────┬──────┬──────▶ 成本（API + token，$）
       $0    $0.25  $0.75  $1.5   $3
   读法：两条线在质量线上的横向距离 = 省下的钱
```

**设计**

- 场地：A 区（24 地块，滨水店屋）做主实验；H 区（35 地块，坡地老街）做复现，**中途不调参**。
- 组别：同 4 个预算档（$0、$0.25、$0.75、$1.5）× 2 种分配（暴露度分档 / 平均：每栋同等待遇）。$0 档 = 只有共享材质。
- 几何升级不花 API，但记 agent token，计入成本。
- 总 API 预计 **≤ $3**（约 50 张图 × $0.05 + 退回）。

**日程**

| 天 | 做什么 | 产出 |
|---|---|---|
| 1 | 记账：每轮 token、人工介入、决策等待写进 `facades.json`/一个 ledger | 成本台账 |
| 2 | 随机机位抽样器（从 walk 图，固定种子，30 机位 × 横移对） | 盲评机位集 |
| 3–4 | 暴露度探针（Godot 离线：ids 渲染 + 横移差分 → 每面 d_min/A_max/P/T） | `exposure.json` + 分档热力图 |
| 5 | $0 基线截图 + 盲评；同时把现有评审问题转成反例工单 | 基线点、工单库 |
| 6–8 | 出立面库变体（A 区约 30 张），做几何升级（柱、檐、柜台、**树冠插片**） | 资产 |
| 9–10 | 跑 8 组（4 预算 × 2 分配），每组截图 | 8 套截图 |
| 11 | 盲评（打乱顺序、无标签，每张两遍）+ Shixuan 10 对校准（约 20 分钟） | 分数表 |
| 12 | H 区复现（同阈值、同库，只换地块） | 泛化点 |
| 13 | 画图；统计探针命中率、工单半衰期 | 图 + 表 |
| 14 | 写结论与局限 | 一页摘要 |

**怎样算成功**

- 暴露度分配在质量线上**省 ≥40% 成本**，或同成本高 ≥0.4 分，且两评审一致。
- 探针标为 T4（该做几何）的面，与评审指出“显平/贴纸”的区域**重合 ≥70%**。
- H 区复现方向一致。
- 不成功也有价值：说明视差阈值不对，或“树/水”才是主瓶颈（不在墙上）。

**已知风险**

- LLM 评审分噪声大 → 每张两遍 + 人工校准。
- 树和水是目前最大破绽，不归“墙面预算”管 → 两组都做同样的树/水处理，作为控制变量。
- 本机显卡弱 → 探针只用 CPU 射线和低分辨率 ids 图，不跑本地扩散模型。

---

## 6. 建议的下一步（按优先级）

1. **先补账**：token 和人工介入不记，成本图就不成立（半天）。
2. **做暴露度探针**：把 WORKFLOW 的“向旁边走一步”变成数（2 天）。
3. **评审改成反例工单**：先把现有 10 份评审里的问题转进去，树冠和天空带会立刻显出“半衰期”最长（半天）。
4. **请 Shixuan 处理决策队列**：天空带/机位（已等一天多），以及“LLM 评审频率按街道类型”这条 WORKFLOW 修订是否同意。

---

## 来源

- Dordogne：[Automaton](https://automaton-media.com/en/interviews/20230621-19630/) · [Game Developer](https://gamedeveloper.com/design/q-a-hand-painting-the-watercolor-world-of-i-dordogne-i-) · [CNC](https://cnc.fr/web/en/news/dordogne-the-story-behind-a-watercolour-video-game_1905450)
- Sable：[Game Developer](https://www.gamedeveloper.com/marketing/how-shedworks-refined-the-art-of-sable-in-pursuit-of-readability) · [GDC Vault](https://gdcvault.com/play/1027721/The-Art-of-Sable-Imperfection)
- Tchia：[Unreal Engine 访谈](https://www.unrealengine.com/en-US/developer-interviews/tchia-is-a-beautiful-ambitious-undertaking-from-a-small-indie-studio)
- Townscaper：[Game Developer](https://www.gamedeveloper.com/game-platforms/how-townscaper-works-a-story-four-games-in-the-making) · [Editable WFC](https://www.boristhebrave.com/2022/04/25/editable-wfc/)
- Horizon Zero Dawn：[GDC17 幻灯片](https://www.guerrilla-games.com/media/News/Files/GDC2017_VanMuijden_GPUBasedProceduralPlacementInHorizonZeroDawn.pdf)
- Ubisoft：[Pinault Collection](https://www.pinaultcollection.com/en/node/56) · [Game Informer](https://gameinformer.com/games/assassins_creed_unity/b/xboxone/archive/2014/06/10/ten-things-you-need-to-know-about-assassin-s-creed-unity.aspx) · [Syndicate GDC](https://gdcvault.com/play/1023305/-Assassin-s-Creed-Syndicate) · [Syndicate 工业建筑套件](https://polycount.com/discussion/comment/2386999/)
- Houdini/模块：[The Finals Building Creator](https://www.sidefx.com/community/making-the-procedural-buildings-of-the-finals-using-houdini/) · [City Sample](https://www.cgchannel.com/2022/04/download-epic-games-free-city-sample-assets-for-ue5) · [Epic City Sample 文档](https://dev.epicgames.com/documentation/unreal-engine/city-sample-quick-start-for-generating-a-city-and-freeway-using-houdini)
- Trim：[Sunset Overdrive GDC](https://gdcvault.com/play/1022323/The-Ultimate-Trim-Texturing-Techniques)
- LOD/Impostor：[Epic Impostor Baker](https://dev.epicgames.com/documentation/en-us/unreal-engine/impostor-baker-plugin-in-unreal-engine) · [WP HLOD](https://dev.epicgames.com/documentation/en-us/unreal-engine/world-partition---hierarchical-level-of-detail-in-unreal-engine) · [CryEngine Texels Per Meter](https://www.cryengine.com/docs/static/engines/cryengine-5/categories/23756816/pages/25535458)
- 可见度驱动分配（研究侧）：[ADATEX4D](https://arxiv.org/pdf/2609.29963)
- 单图生成城市（研究侧）：[3DTown](https://arxiv.org/html/2505.15765v1) · [One2Scene](https://one2scene5406.github.io)
- 外包价：[Pixune](https://pixune.com/blog/game-art-outsourcing-price/) · [RocketBrush](https://rocketbrush.com/blog/game-art-outsourcing-prices-complete-pricing-breakdown)

---

Drafted by Claude (Anthropic), based on the direction of Shixuan Sun.
