# SDG 评审 1：先例检索（对 20261127-middle-layer-v0.md 的对抗式查新）

日期：2026-11-27　立场：默认“不新颖”，找不到足够近的先例才放行。
标注：✅ = 本次用网页检索/抓取核实过；⚠ = 只经二手（综述或搜索摘要）转引，未打开原文；UNVERIFIED = 未核实。

## 一句话结论
SDG 的五个组件，**每一个单独看都有成熟先例**，其中几个先例已有几十年历史（IBIS 1970、DSM 1981、TMS 1979、Make）。2026 年还冒出一批“LLM agent 记忆的级联失效”论文（PACMI 等），把“决策变了就沿依赖图作废下游”这件事直接搬进了 agent。**方法新颖性不成立。**能留下来的只有一个很窄的**应用层面 + 测量层面**的主张，见文末。

## 1. 最近的 12 项先例

| # | 先例（链接） | 它做什么 | 与 SDG 重叠 | 与 SDG 不同 |
|---|---|---|---|---|
| 1 | IBIS（Kunz & Rittel 1970）/ QOC ✅ [Wikipedia: Design rationale](https://en.wikipedia.org/wiki/Design_rationale) | 把设计记成“问题—立场—论据”；QOC 记成“问题—选项—评判标准” | **question / alternatives / reason 三个字段几乎一一对应** | 没有 cheap_test，不连接三维资产，不负责重算 |
| 2 | Tang，AREL 架构理据模型（博士论文）✅ [Swinburne PDF](https://researchbank.swinburne.edu.au/file/198ab8bf-fbaa-422b-bd24-2ecf7d23aa0c/1/Antony%20Tang%20Thesis.pdf) | 用因果链把“决策”和“构件”连起来，用来做**变更影响分析**和根因分析 | **决策节点 + dependents + 变更影响**，结构上就是 SDG 的骨架 | 面向软件架构，没有生成式资产，也不排序 |
| 3 | Zahedi et al. 2022，BIM 设计决策记录（ITcon 27）✅ [itcon.org/paper/2022/37](https://itcon.org/paper/2022/37) | 把设计意图、理据、空间约束做成“解释标签”，挂到 BIM 构件上 | **建筑领域里“决策挂到具体构件上”** | 没有 AI 生成，摘要里看不到自动失效与重算 |
| 4 | 设计结构矩阵 DSM（Steward 1981）✅ [dsmweb.org](https://dsmweb.org/design-structure-matrix-dsm/)、[UMD 教程](https://terpconnect.umd.edu/~austin/nsf-crcd/ds-matrices.html) | 把设计任务按信息依赖重新排序，让反馈和返工最少 | **cascade_score“先解高连锁决策”就是 DSM 排序的一种简化启发式** | 不用 LLM，不涉及画或三维 |
| 5 | 真值维护系统 TMS（Doyle 1979）/ ATMS（de Kleer 1986）✅ [IJCAI 1979](https://ijcai.org/proceedings/1979/51)、[Reason maintenance](https://www.wikipedia.com/wiki/Reason_maintenance) | 每个结论都记下“依据”；依据被推翻时自动撤回结论；ATMS 能同时保留多组假设 | **invalidation 字段的理论原型**；ATMS 还对应“深廊/浅檐两种假设并存” | 是符号推理系统，不管生成资产的成本 |
| 6 | 增量构建：Build Systems à la Carte（Mokhov 等 ICFP 2018）✅ [MSR PDF](https://www.microsoft.com/en-us/research/uploads/prod/2018/03/build-systems-a-la-carte.pdf)；Houdini PDG 的 dirty 机制 ✅ [SideFX 文档](https://www.sidefx.com/docs/houdini/tops/cooking.html)；ComfyUI 按输入缓存 ⚠ [社区文档](https://www.mintlify.com/Comfy-Org/ComfyUI/concepts/execution) | 只重做依赖变了的任务（“最小重建”）；PDG 在参数或文件变化时把下游作业标记为待重算；ComfyUI 的 AI 出图节点在输入没变时复用缓存 | **“沿依赖图只重做失效资产”在工程上是标准做法，连 AI 出图流水线也已经有** | 依赖关系按文件或参数哈希来判断，不是按“设计决策”判断；依赖由人手写，不是 agent 推出来的 |
| 7 | SceneCraft（Hu et al., ICML 2024）✅ [PMLR](https://proceedings.mlr.press/v235/hu24g.html) | LLM 先建场景图当“蓝图”，再写 Blender 代码；外层循环把常用函数沉淀成**可复用空间技能库** | **先定结构再生成；模式库**（与 SDG 第 6 步几乎相同） | 不记录备选方案和证据来源，不做改稿失效 |
| 8 | HDSL（Li et al., arXiv 2606.09738, 2026）✅ [arXiv](https://arxiv.org/abs/2606.09738) | 把室内场景写成层级程序；修改时只检索并改写相关子树，再合并回去，“更好地保住无关物体” | **局部改稿、保住不相关资产，而且有量化指标** | 依赖关系是空间包含树，不是设计决策；室内；没有理据和来源标签 |
| 9 | WorldClaw（arXiv 2608.05248, 2026）✅ [arXiv](https://arxiv.org/html/2608.05248v1) | Agent 先写结构化总规格（分区/地形/物体），再按“地形→物体”顺序生成，之后做局部修正；有一组可复用 skills | **“总图式规格先行 + 有序生成 + 局部修正”**，与 SDG 的 agent 工作顺序很像 | 不记录备选方案；抓取到的部分里没有描述“规格改了→下游资产选择性重做” |
| 10 | PACMI（Wang et al., arXiv 2610.05732, 2026）✅ [arXiv](https://arxiv.org/abs/2610.05732)；同类：arXiv 2610.25123、2608.10502、2611.02912 ⚠ | LLM agent 的记忆存成带类型依赖边的**来源图**，新证据进来时沿边级联更新有效状态 | **“provenance + 级联失效”已经是 2026 年 agent 研究的热点** | 失效对象是文字记忆，不是三维资产；不涉及空间 |
| 11 | Alexander《A Pattern Language》1977 + CGA 形状文法（Müller et al., SIGGRAPH 2006）✅ [SIGGRAPH 档案](https://history.siggraph.org/?p=113547) | 用模式和文法规则生成建筑与立面；已有研究用 Alexander 模式定程序、用 Stiny 形状文法出方案 ⚠ | **“高架下拱廊”“临水下石阶”这类模式就是 Alexander 式模式；CityEngine 是它的工程化版本** | 模式不从单张画里匹配，也不连接失效逻辑 |
| 12 | 沿街立面展开：Pano-Street（Chen et al., ISPRS 2016）✅ [ISPRS](https://isprs-archives.copernicus.org/articles/XLI-B1/537/2016/)；Projective Urban Texturing（Georgiou et al., 3DV 2021）✅ [arXiv](https://arxiv.org/abs/2201.10938)；MeSS（Chen et al., arXiv 2508.15169, 2025）✅ [arXiv](https://arxiv.org/abs/2508.15169v1) | 把街道两侧立面拼成连续长条图；沿街给城市网格做一致的纹理；沿相机路径用扩散模型补全街景 | **“沿街立面展开图”作为生成单元，三篇都覆盖了** | 输入是照片或网格，不是一张画；不挂决策依赖 |

补充（不进前 12，但同样削弱新颖性）：
- 单图多假设：Bi-Layout（CVPR 2024）✅ [arXiv 2404.09993](https://arxiv.org/abs/2404.09993)，对一张全景图同时预测两种房间布局，并给出消歧指标。“深廊 vs 浅檐”式的双假设在视觉领域早就有了。
- 建筑设计中的变更传播：BIM 跨专业变更传播图 ✅（[TUM](https://mediatum.ub.tum.de/doc/1747496/1747496.pdf)、[CMU 2025 论文](https://kilthub.cmu.edu/articles/thesis/Framework_for_Automated_Change_Propagation_from_Building_Information_Models_to_Building_Energy_Models/30309298)）。
- 综述 Advances in Agentic Computer Graphics（arXiv 2611.01860）✅ [arXiv](https://arxiv.org/html/2611.01860) 统计显示：场景生成里“局部补丁”的比例从 50% 升到 83%。它还转引了 SceneSmith（先放承托家具、再放依赖物体，类似 cascade 顺序）和 PLAYGROUND（固定已通过的组，只改当前组）⚠，这两篇未单独核实。
- Text2BIM（arXiv 2408.08054）✅：多 agent 生成可编辑 BIM，内置规则检查。重叠的只是“生成后检查”。

## 2. 逐组件新颖性判定

| 组件 | 判定 | 依据 |
|---|---|---|
| 决策节点（问题/证据/来源/备选/廉价测试/理由） | **不新颖** | IBIS/QOC 对应问题、备选和理由；AREL 和 Zahedi 2022 对应“决策挂构件”；ATMS 对应多假设并存。唯一没直接找到的是“三级来源标签（原画可见/推断/新增）+ cheap_test 这个字段组合”，但它只是字段打包，算不上方法 |
| Cascade 排序（依赖数 × 返工成本） | **不新颖** | DSM 1981 的核心目标就是排序以减少返工；SceneSmith 的“先承托后依赖”⚠；“先解约束最多的变量”是约束求解里的常规启发式 |
| AI 资产的选择性失效 | **机制不新颖；“按设计决策而不是按文件哈希判断失效”只算弱差异** | Make/Bazel/PDG/ComfyUI 已经做到最小重建；PACMI 等 2026 年论文已经按语义来源做级联失效；HDSL 已经能局部改写并量化“保住无关物体” |
| 模式库 | **不新颖** | Alexander 1977、CGA 2006、SceneCraft 技能库 2024 |
| 沿街立面展开画布 | **不新颖** | Pano-Street 2016、PUT 2021、MeSS 2025 |

组合起来看：把以上几样拼成一条“画 → 可走三维”的流水线，属于**工程集成**。目前没找到完全相同的组合，但审稿人会把它看作“理据系统 + 增量构建”的直接应用。

## 3. 唯一还站得住的最窄主张

> **在“单张画 → 可步行三维城市、细节资产由生成模型付费产出”这一流程中，如果让 agent 在生成每个高成本资产时，登记它依赖哪些空间决策（并带三级来源标签），那么在一次跨层级的脚本化改稿里（总图标高变 → 台阶/入口 → 已生成立面纹理），与“同工具 + 一句‘先定标高和通道’提示”的自由 agent 相比，重做的资产数和费用更少，而且“该重做却没重做”的资产不增加。**

为什么只剩这一条：
- 这是一个**实证主张**，不是方法主张。目前没找到有人在“画到可走城市”的场景里，同时测量**跨层级**（总图 → 构件 → AI 纹理）的返工量和**误保留率**。HDSL 测的是同一层级的“保住无关物体”，WorldClaw 没有测改稿返工。
- 它和 v0 稿 §4 的放弃条件是兼容的：如果简单提示基线就能达到 80% 的效果，这条也不成立。
- 写作时要先引 IBIS/AREL、DSM、TMS/ATMS、增量构建、PACMI、HDSL，再说“我们测的是它们在这个流程里值不值”。**不要再用“提出新的中间层”这种措辞。**

## 4. 未核实与局限
- QOC 的原始文献（MacLean 等 1991）UNVERIFIED，只经 Wikipedia 概述确认了 QOC 的定义。
- ComfyUI 的缓存行为只经社区文档和源码镜像确认，没有找到官方文档原文。
- SceneSmith、PLAYGROUND 只经综述 2611.01860 转引。
- 很多 2026 年的条目是未经同行评审的 arXiv 预印本。
- Pano-Street 是摄影测量领域的条带地图论文，与“生成式立面”只在“连续展开”这一点上重叠。
