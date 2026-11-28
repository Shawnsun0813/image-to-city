# 评审 4（买方视角）：空间决策图 SDG 有没有人买？

日期：2026-11-27 · 评审对象：`docs/research/20261127-middle-layer-v0.md`
立场：B2B 创意工具产品策略。凡是没查到出处的数字都标 **UNVERIFIED**。

---

## 0. 一句话结论

> **SDG 适合做内部管线，不适合做产品卖点。** 买家愿意付钱买的是两件小一点的东西：
> ① **来源标注**（哪里是原画可见、哪里是推断、哪里是新增设计），② **锁定后再改**（改 A 的时候 B 不动）。
> 完整的“决策图”UI 只有建筑教学这一类人会想看，可他们付费能力最低。
> **建议：先做 5 次访谈，再决定 SDG 做多深。** 在那之前，SDG 只做成一份 JSON 日志，不做编辑器。

---

## 1. 谁会看重“可见的决策层”？

| 买家 | 要完成的工作（JTBD） | 想看/改决策，还是只要结果？ | 付费意愿（粗估） | 评价 |
|---|---|---|---|---|
| **独立游戏工作室**（1–20 人） | 把概念图快速变成能走、能放进引擎的关卡初稿，然后反复改 | **只要结果 + 局部改**。不想看图谱，但很在意“改一处不要全部重来” | 工具订阅档：Meshy Pro 约 $20/月，Marble $20–35/月（Pro 档才有 GLB 网格导出）[1][2]。替代成本：自由职业环境美术约 $30–50/小时 [3] | 量大、单价低、比较功能。**可编辑性有用，决策图没人看** |
| **文旅 / 博物馆数字展团队** | 把一幅名画做成观众能“走进去”的展项，要经得起专家和甲方审核 | **想看来源，不想改图谱**。“哪部分是画里真有的、哪部分是补出来的”是审核刚需（策展人、文物专家会问） | 项目制，单个沉浸展预算没查到公开数字 → **UNVERIFIED**（推测十万到百万人民币量级）。买的是“交付 + 服务”，不是软件 | 单价最高。**来源标签是卖点**；46% 是新增设计，这既是风险，也是 SDG 的价值所在 |
| **插画师 / IP 方** | 让自己的画变成可漫游的世界，用于宣传、众筹、粉丝互动 | **只要结果，但要否决权**。在意“像不像我的画风”，不在意标高和依赖关系 | 个人 ≈ 工具订阅档（$10–35/月，参考同类，**UNVERIFIED**）；IP 方可能按项目付费 | 情感价值高，付费不稳。决策层要翻译成“这里我改了你的画，可以吗？” |
| **建筑 / 城市设计教师** | 教学生“从图像读出空间”：剖面、标高、通道是怎么推出来的 | **真心想看决策过程**——决策链本身就是教学内容 | 教育授权，金额低；没查到 Marble 有教育授权 [4] → **UNVERIFIED** | **最爱 SDG，但最穷**。适合做口碑和论文合作，不适合做收入 |
| **影视预演（previs）** | 快速搭场景、试机位、跟导演来回改 | **只要快、能改机位**。生成视频类工具（Genie、Runway）已经能满足大部分草图需求 [5][6] | 制片预算里有预演费，但他们已经有 Unreal 管线 | 要求速度，容忍度低，竞品多。**不建议首攻** |

**读法**：横向看，“想看决策”和“付得起钱”是负相关的。真正有价值的交集是 **文旅团队要的“来源可审计”**。

---

## 2. “改一处、其余不动”是真的差异点吗？（2026 年底现状）

| 产品 | 编辑能力 | 引擎导出 | 能否“抬高码头但保留市场入口”？ |
|---|---|---|---|
| **World Labs Marble** | Chisel：先摆白模/体块再生成，也能雕、挤、改现有几何；局部编辑是“重生成选中区域，周边当锚点”（第三方说法）[7][8] | 有：splat（SPZ/PLY）、全景、碰撞网格；Pro 档有带贴图 GLB 网格；API 导出网格约 $2.8/次 [1] | **部分能**。可以重生成一个区域，但没有“依赖关系”概念：它不知道码头标高变了，台阶和入口也得跟着改 |
| **腾讯 HY-World 2.0**（2026-04） | 宣称输出“可编辑的 3D 世界”，可移动物体、换贴图（二手来源）[9] | mesh / 3DGS / 点云，可导入 Unity/Unreal；完整生成代码截至查询时**尚未全部开源** [10] | **不能**（没有结构化约束层） |
| **HY-World 1.5（WorldPlay）** | 实时交互视频流 | 无网格导出 [11] | 不适用 |
| **Google Genie 3 / Genie 4（Project Genie）** | “世界重混（Remix）”；会话 1–3 分钟 | **只能下载视频**，不能导出到 Unity/Unreal [6][12] | 不适用 |
| 学术界 2026 | 有论文明确指出 Marble 这类输出是“整块静态资产，物体不能单独选、移、换” [8] | — | 说明**结构化可编辑**目前确实是空白 |

**判断：**
- **是差异点，但窗口很短。** 世界模型的局部编辑是“像素/区域级”，不是“语义/约束级”。“码头 +0.6 m，入口、台阶跟着变，招牌和立面纹理保留”这种**带因果的改稿**，目前没有一家提供。
- **但买家不一定为“因果”付钱，他们付钱买的是“改稿轮数少”。** Marble 已经有“先白模、后细节”（Chisel），跟 SDG 第 2 节“先定高连锁决策、再花钱出细节”是同一个思路。World Labs 加上“锁定区域 / 约束”，大概只要一两个版本（推测，**UNVERIFIED**）。
- **真正比较难抄的**是：①输出是**引擎原生、分好物体、带碰撞、能走**的场景（Godot 节点，不是一整块 splat）；②**画作忠实度 + 来源审计**。SDG 是做到这两点的内部手段，本身不是护城河。

---

## 3. SDG 放在 UI 里、只做管线，还是都不要？

**建议：做管线，UI 上只露三个“薄”功能。**

```
 用户看到的（UI）                          背后（SDG 管线）
┌─────────────────────────────┐        ┌──────────────────────────┐
│ ① 来源图层：三色叠加             │ ◄──── │ provenance 字段           │
│   原画可见 / 推断 / 新增设计       │        │                          │
│ ② 锁定：点一下“别动这个”          │ ────► │ 把节点标为 pinned          │
│ ③ 改稿预览：“这次会重做 7 件，     │ ◄──── │ dependents + invalidation │
│   保留 41 件”[确认]              │        │                          │
└─────────────────────────────┘        └──────────────────────────┘
 不做：图谱编辑器、alternatives 面板、cascade_score
（教育版 / 文旅审计报告可以导出一份“决策说明书”PDF）
```

| 选项 | 好处 | 坏处 | 结论 |
|---|---|---|---|
| 完整图谱做进 UI | 透明、利于教学 | 对 4/5 类买家是认知负担；像 Grasshopper，劝退非专业用户 | ✗ |
| **只做管线 + 三个薄功能** | 买家只感受到“改得少、可审计”；同时保留研究数据 | 研究“方法新颖性”要另外证明 | **✓ 推荐** |
| 都不要 | 最省事 | 丢掉“改稿成本”这个唯一能和世界模型拉开差距的点；也丢了文旅的审计需求 | ✗ |

另外：现在的 `masterplan.json` + 三类来源标签，已经是 SDG 的六七成。**先补 `dependents` 和 `pinned` 两个字段，花几天就够；不要先建一个新系统。**

---

## 4. 五次买家访谈设计（Mom Test 风格）

### 4.1 找谁、怎么便宜地找到

| # | 对象 | 便宜的招募渠道 | 想验证什么 |
|---|---|---|---|
| 1 | 独立游戏工作室的环境美术 / 技术美术，**最近 6 个月用过 Marble、Meshy 或 HY-World 的** | Godot / Unreal 中文 Discord、独立游戏 QQ/微信群、itch.io 开发日志留言；附上港城 30 秒视频当“敲门砖” | 局部改稿是否是真痛点 |
| 2 | 文旅 / 博物馆数字展**制作方的项目经理**（不找馆方领导） | 建筑系校友（很多去了展陈设计公司）；MBA 同学人脉；小红书搜“沉浸式展 制作” | 来源审计是否是验收环节；预算和决策链 |
| 3 | 有自己 IP 的插画师（有众筹或周边经验） | 小红书 / 站酷 / ArtStation 私信，送一张免费“画→可走场景”试做 | 是否在意“新增设计”；愿不愿意为否决权付钱 |
| 4 | 建筑 / 城市设计课程老师 | 本科 / 研究生母校老师、AI PM 课的同学引荐 | 决策链作为教学内容的价值；采购方式 |
| 5 | 影视预演 / 虚拟制片美术 | LinkedIn、B 站虚拟制片 UP 主、Unreal 线下 meetup | 是否已经被 Genie / Runway 满足 |

成本：每人 30–45 分钟，线上；礼品卡或免费试做一张。**两周内做完。**

### 4.2 问题（不提 SDG，不提“决策图”，只问过去发生过的事）

1. 上一次你把一张概念图 / 画变成 3D 场景，是什么项目？从拿到图到能用，大概花了多久、多少人？
2. 那次过程中，**哪一轮改动最痛**？具体改了什么、返工了哪些东西？
3. 改稿的要求通常来自谁？他们怎么描述要改的地方？（看客户的原话是不是“改一处、其余别动”这种）
4. 你现在用什么工具或办法，避免“改一处、牵动全身”？（Houdini、分图层、手动记录、还是干脆重做？）
5. 交付时，有没有人问过“这部分是原图有的，还是你们加的”？那次是怎么回答的？后果是什么？
6. 你最近一次为这类工具或外包付钱，是什么、多少钱、谁批的？
7. 如果有人给你看“这次修改会重做哪 7 件、保留哪 41 件”的清单，你上一个项目里**那一刻**会怎么用？（只在问完 1–6 之后才问）
8. 还有谁也碰到这个问题，我应该去问？（找下一位访谈对象）

### 4.3 什么回答会“杀掉”或“确认”这个方向

| 信号 | 确认（继续投入 SDG / 可编辑性） | 杀掉（降级为内部习惯） |
|---|---|---|
| 改稿痛点 | ≥3/5 人能**主动**说出一次具体的“牵一发动全身”返工，而且有工时 | 大家说“反正 AI 便宜，直接重生成就行” |
| 现有替代 | 他们在用笨办法（手动记录、Houdini 依赖、拆文件）补这个洞 | 已经用 Marble 的 Chisel / 区域重生成解决了，觉得够用 |
| 来源审计 | 文旅 / IP 方说出被问过“这是原画的吗”，而且影响过验收 | 没人问过，甲方只看效果 |
| 付费 | 有人愿意约第二次、给真实素材试做，或者说出明确预算 | 只有“挺酷的”“有了告诉我”（Mom Test 里的客套话） |
| 想看决策 | 除了老师，还有 ≥1 类付费买家想看“为什么这么改” | 只有老师想看 → UI 不做图谱 |

**硬性放弃线（事先写好）**：5 人里能讲出具体返工故事的少于 2 人，**并且**没有人提到来源审计 → SDG 只保留为研究假设，产品侧不再投入。

---

## 5. 结论：产品理由让 SDG 的研究理由变强还是变弱？

| 维度 | 影响 | 理由 |
|---|---|---|
| “方法新颖”这个说法 | **变弱** | 买家不在乎决策图；Marble 的“先白模、后细节”已经覆盖了一半思路；而且之前的新颖性主张已经大部分被收回 |
| “改稿成本更低”这个可证伪主张 | **变强（有条件）** | 这是世界模型目前真正的空白，也是唯一一个能把研究指标（重做资产数、人时）直接翻译成买家价值（改稿轮数、交付周期）的地方 |
| “来源可审计” | **新增的理由** | 原稿只把它当字段，但在买方视角它可能是**最值钱的部分**（文旅、IP 方）。建议在研究里加一个指标：审核者能不能正确指出哪里是新增设计 |
| 先后顺序 | **要纠正** | 现在是“先建方法，再找买家”，违反了项目自己的精益规则。研究可以继续，但**研究的价值不能拿“产品需要它”来背书**，除非访谈确认了 |

**总判断：整体上变弱，但收窄后变强。**
宽版本（“决策图是一种新的 AI 空间设计方法，用户会用它”）——变弱。
窄版本（“结构化约束 + 来源标注，让改稿返工少 ≥30%、并能被审计”）——变强，而且和产品方向一致。
**下一步：先访谈 → 只给 masterplan.json 加 `dependents` / `pinned` 两个字段 → 跑 v0 第 3 节那个脚本化改稿实验 → 再决定要不要写论文。**

---

## 参考来源

1. World Labs 定价与导出文档：https://docs.worldlabs.ai/api/pricing.md ；https://docs.worldlabs.ai/marble/export/gaussian-splat.md ；价格汇总 https://www.withorb.com/pricing-atlas/worldlabs （各档具体数量来源不一致，以官网为准）
2. 独立开发 AI 工具清单（Meshy $20/月）：https://www.summerengine.com/blog/ai-tools-for-indie-game-developers ；https://resources.rework.com/tools/ai-tools/best-ai-tools-for-game-development-2026
3. 环境美术时薪：https://workwithindies.com/careers/overfull-games-3d-environment-artist ；https://www.salary.com/research/salary/hiring/freelance-3d-artist-salary ；https://fiverr.com/resources/guides/costs/3d-artist
4. World Labs 建筑案例：https://www.worldlabs.ai/case-studies/2-architecture-design ；哈佛 GSD 课程 https://www.gsd.harvard.edu/course/ai-and-the-physical-imaginary-spring-2026/
5. AI 预演：https://runway.com/resources/ai-previs ；https://www.postmagazine.com/Publications/Post-Magazine/2025/November-December-2025/Outlook-The-future-of-AI-in-virtual-production.aspx
6. Genie 4 / Project Genie：https://blog.google/innovation-and-ai/models-and-research/google-deepmind/genie-4-now-available-project-genie/ ；https://support.google.com/labs/answer/16875695?hl=en
7. Chisel 文档：https://docs.worldlabs.ai/marble/create/chisel-tools/chisel-basics.md ；https://www.deeplearning.ai/the-batch/world-labs-makes-its-marble-generative-world-model-public-adds-chisel-editing-tool
8. 区域重生成（第三方）：https://skywork.ai/blog/?p=40992 ；“整块资产、物体不可单独编辑”：https://arxiv.org/html/2605.15843v1
9. HY-World 2.0 报道：https://kr-asia.com/tencents-hy-world-2-0-moves-ai-beyond-video-into-editable-3d-worlds ；https://gigazine.net/gsc_news/en/20260417-tencent-hy-world-2
10. HY-World 2.0 仓库（开源计划）：https://github.com/Tencent-Hunyuan/HY-World-2.0 ；https://huggingface.co/tencent/HY-World-2.0
11. HY-World 1.5 技术报告：https://3d-models.hunyuan.tencent.com/world/world1_5/HYWorld_1.5_Tech_Report.pdf
12. Project Genie 上线：https://the-decoder.com/google-deepmind-opens-project-genie-to-us-subscribers-for-real-time-ai-world-generation/
13. GDC 2026 行业调查（36–40% 使用生成式 AI，52% 认为有负面影响）：https://www.gamedeveloper.com/business/layoffs-ai-and-next-gen-what-2-600-game-professionals-told-gdc-this-year ；https://gdconf.com/article/gdc-2026-state-of-the-game-industry-reveals-impact-of-layoffs-generative-ai-and-more/

**UNVERIFIED 汇总**：文旅沉浸展单项目预算；插画师个人付费区间；World Labs 加入约束 / 锁定功能所需时间；Marble 教育授权；Marble 局部编辑机制（只有第三方来源）。
