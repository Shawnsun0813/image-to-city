# SDG 批判 3：执业建筑师 + 程序化场景视角（2026-11-27）

对象：`20261127-middle-layer-v0.md` 提出的“空间决策图”（SDG）。
依据：本项目真实文件（masterplan.json、city_design.json、facades.json、tools/masterplan.py、tools/whitebox.gd、verification/reviews 10 份、handoff 1 份、concept/A_quay/06_decisions.md、原画 01-harbor.png）。只读，未改任何产出。

## 结论先行

| 问题 | 一句话 |
|---|---|
| 已有多少 SDG？ | 约 70%。缺的不是“图”，而是**鱼市的关键尺寸写死在 whitebox.gd 常量里**，以及 reason / alternatives / depends 三个字段。 |
| 返工是 SDG 的问题吗？ | 约 22 起返工里只有 **5 起（约 1/4）** 是“高连锁空间决策没定好”。大头是几何 bug、美术打磨、评审派错人、等用户拍板。 |
| 鱼市高连锁决策有几个？ | **7 个**真正有 >5 个依赖项。够多，值得记；但不够多到需要图引擎。 |
| 写一份要多久？ | 鱼市约 **6–8 小时**（LLM 起草 + 建筑师确认 1–1.5 h + 改生成器 3–4 h）。 |
| 最小版本 | masterplan 加一个 `decisions` 块（7 条）+ 资产登记 `depends_on` 快照 + `plan` 报告“过期资产”。约半天。 |
| **判定** | **最小版现在做（并入阶段 4“城区规则”）；完整 SDG 以后再说，先用一次脚本化改稿实验证明值得。** |

---

## 1. 项目里已经隐含了多少 SDG？

把 v0 的 9 个字段逐一对到现有文件：

| SDG 字段 | 现在在哪里 | 完整度 |
|---|---|---|
| decision（已选值） | masterplan：`terrain[].y`、`edges[].width`、`lot_rules.districts.A`、`landmarks[].size`；**但鱼市细部在 whitebox.gd 常量里**：`SHOP_DEPTH := 1.4`、`SHOP_H := 3.0`、市场 `roof(..., 2.2, 2.0, ..., 1.2)`、`bays := 5/4`、柱距 1.8、石栏 0.8 m | 部分。最要紧的一层不在真相源里 |
| provenance | `districts/terrain/edges/landmarks[].provenance`、`provenance_legend` | 大致齐。**`nodes[]` 没有 provenance，也大多没有 `y`**；`lot_rules` 一句“全部为新增设计”打包 |
| evidence | `landmarks[].anchors[]`（`pixel`、`world`、`fit`）、city_design.json `basis` + `sources`、reference_evidence.json | 地标级齐全；街段/构件级没有 |
| question | 没有显式字段；06_decisions.md 的“目标图中看到的”一列近似 | 缺 |
| alternatives | 散在 handoff 文字里（R1：fov 40 vs 抬 target，各自 RMS 116 / 198 px） | 缺（只在散文里） |
| cheap_test | 已有且很强：`sections` S1/S2 的 `check`、`camera_check` 锚点 RMS、实走测试、同机位截图 | 齐，只是没挂到具体决策上 |
| reason | 只有一处：`lot_rules.height_limits[view.arcade].reason`；其余在 `note` 或 `conflicts_with_current.action` | 偶发 |
| dependents | **藏在代码里**：`generate_lots()` 把 edges/rail 当避让走廊；`build_quay_furniture()` 自动在楼梯和桥头处给石栏开口（`keep_clear`）；facades 按 `aspect` 必须匹配墙面；`layout_impact()` 对比旧 layout.json | 有，但隐式、不可查询 |
| invalidation | whitebox.gd 比对 **整个文件** 的 `source_sha256`，不一致就拒绝生成 → 全量重建 | 粗粒度，全有或全无 |

**缺的到底是什么（具体字段）：**
1. `decisions[]` 块，收纳现在写死在 whitebox.gd 的 7 个鱼市尺寸（最大缺口）。
2. 每条决策的 `reason`、`rejected[]`（值 + 被否原因 + 来源评审）、`binds[]`（它控制哪些 JSON 路径/代码常量）。
3. `nodes[].y` 与 `nodes[].provenance`。
4. 付费/手工资产（facades.json 的 variants、concept 目标图）上的 `depends_on` 快照，用来判断“过期”。

`cascade_score`、模式库、按图传播失效：本项目目前**不需要**（理由见 §2）。

---

## 2. 返工史：瓶颈在哪？

来源：reviews 10 份（12:20 → 17:45）+ handoff R1–R9。同一问题跨多轮只算 1 起，备注轮数。

| # | 返工事件 | 跨几轮 | 归类 |
|---|---|---|---|
| 1 | 铁路台地与市场同高，拱廊带看不见（台地 0→3.0→4.5，加 view.arcade 限高） | 3 | **高连锁空间决策** |
| 2 | 东北是山不是外海，城像方岛（“岛屿逻辑不对”） | 2 | **高连锁空间决策**（读画错误） |
| 3 | 市场檐口：评审建议降到 2.8 m，美术建议升到 3.6 m、前挑 2.0→1.2 | 3 | **高连锁空间决策**（方向打架，正是缺 reason/alternatives） |
| 4 | 码头石栏连续，看不到石阶、水、篷船；第 2 个开口要加石阶 | 3（未关） | **高连锁空间决策**（楼梯位置） |
| 5 | 站房东角离河岸只剩 1 m → 加过街楼 passage | 1 | **高连锁空间决策**（实走发现） |
| 6 | 原画机位无天空（拟合机位 vs 地平线） | 5 | 等用户拍板 + 评审派错（评审连续 4 轮建议抬相机，主控实测会毁掉锚点拟合） |
| 7 | 屋面单面/缺面 | 3 | 几何 bug + 评审派错（两轮派给美术） |
| 8 | 悬空梁、紫色斜杆、双层屋面板、橙色方柱 | 3–4 | 几何 bug |
| 9 | 瀑布崖灰方块 | 2 | 几何/美术 |
| 10 | 主机位穿帮：锥形树、深蓝斜板、水面黑三角、灯塔框 | 2 | 几何 bug |
| 11 | 投影离开机位后错贴、漏贴 | 2 | 渲染技术 bug |
| 12 | 验证截图相机穿模（obj_rail_line 等） | 5 | 截图工具 bug |
| 13 | 树冠折面多面体、柠檬绿方块树 | 5 | 美术打磨 |
| 14 | 立面画进了道具和檐口、角石重复 | 2 | 生成/美术 |
| 15 | 立面重复（同匾同裂纹） | 1 | 美术规则 |
| 16 | 水面平涂、远山层、整体发灰、过曝白墙 | 3 | 美术打磨 |
| 17 | 屋群稀、无马头墙 | 1 | 规则（lot_rules，低连锁，改一次就好） |
| 18 | C/D 竖直崖壁、10 m 素挡土墙 | 4（推到 V2） | 空间，但低连锁；**被推迟** |
| 19 | 灯塔岬平地（分台会影响小路坡度） | 2（推到 V2） | 空间，中连锁；被推迟 |
| 20 | 上游桥方盒、石桥太陡无栏杆 | 3 | 几何 + 一项坡度决策（limits.bridge 0.30 vs 评审 15%） |
| 21 | A 码头近景左侧素墙（最近一栋没套店屋规则） | 1 | 规则判定（`front_on_street`） |
| 22 | 街面缺小尺度道具 | 2 | 美术打磨 |

汇总：

| 类别 | 起数 | 占比 |
|---|---|---|
| 高连锁空间决策（SDG 的靶子） | 5（#1–5） | ~23% |
| 几何 / 渲染 / 截图 bug | 7 | ~32% |
| 美术打磨 | 6 | ~27% |
| 评审派错 / 等用户拍板 | 2（但 #6 一项就拖了 5 轮） | ~9% |
| 低连锁或被推迟的空间项 | 2 | ~9% |

**判断：** SDG 能命中的只有约 1/4，而且其中真正“返工浪费”的主要是 #1 和 #3（各约 2 轮）。panel-3 已测得：每轮约 33 分钟，机器只占 2 分钟，API 累计仅 $0.40。重建本身几乎免费（全城 1–2 分钟自动生成），所以 v0 主张的“只重做失效资产”能省下的**机器时间和钱很少**。真正能省的是“少吵一轮”：#3 檐口如果记着“已否 2.8 m，原因：前挑会挡住暗带”，就不会来回改。这是 `reason + rejected` 的价值，不是“依赖图”的价值。

另外 #6、#7 说明：**评审派错和等拍板比决策缺失更贵**。评审看不到决策理由（按规则只给它原画和截图），所以会反复建议已经被否的方案。一张公开的“已否方案”表可以发给主控过滤评审意见，而不违反“不给评审结论”的规则。

---

## 3. 鱼市（A.quay.* / A.loop.* / A.back.*）的高连锁决策

| # | 决策 | 现值 / 位置 | 来源 | 依赖项（估） | 依赖数 |
|---|---|---|---|---|---|
| D1 | 码头面高出水面（水位基准） | `water.level −3.5`，`A.lowtown y 0` | 根据原画推断 | A.quay.steps 梯段级数、A.landing y −1.5、石栏高、篷船吃水、海岸礁石带、石桥净空（min 3.0）、S1 剖面、市场基座、桥头标高、原画锚点拟合 | ~10 |
| D2 | 铁路台地高 | `A.rail_terrace y 4.5` | 根据原画推断（已改两次） | rail.line y、拱券墙高与拱数、A.terrace.stair 梯段、A.terrace.cross、A.terrace.hill 到 H.s1（+1.5）、view.arcade 限高 4.0、A.arcade.forecourt、站台雨棚、列车锚点、lot 避让 3.0 | ~10 |
| D3 | 市场厅檐口高 + 临水前挑 + 进深 | 3.6 / 1.2 / 6.35（**在 whitebox.gd**） | 原画可见（推断尺寸） | 原画机位暗带像素、柜台/摊位位置、开间数 5/4、地面阴影面、与 view.arcade 的遮挡、与码头街 2.3 m 的余宽、市场锚点 | ~8 |
| D4 | 店屋檐廊进深 + 底层高 | `SHOP_DEPTH 1.4`、`SHOP_H 3.0`（**在 whitebox.gd**） | 新增设计（目标图 G1） | 柱、柜台、货架、布篷 G2、二层挑出 G3、匾 G4、碰撞、A 地块进深规则 5–7 m、**立面模板 template_m 5.39×4.0 与 4 张已付费立面图** | ~9 |
| D5 | 开间 / 柱距模块 | 柱距 1.6–2.0（代码 `w/1.8`），A 地块宽 4–6 m | 新增设计 | 立面 aspect 1.347 / 1.298（必须匹配）、柱数、灯笼隔户、立面轮换与镜像、地块数量 | ~6 |
| D6 | 码头下水石阶位置与数量 | 只有 `A.quay.steps` 在 A.quay.4 | 原画可见 | 石栏开口（代码自动）、木栈 A.landing、篷船停靠、系船桩、市场正面摊位、原画石阶锚点 | ~6 |
| D7 | 码头街宽 | `A.quay.* width 2.3` | 原画可见（宽度推断） | 地块避让、市场退界、石栏位置、行人/推车通行、实走、原画中码头宽带的比例（原画比 2.3 m 宽得多） | ~6 |
| D8 | 背街 A.loop 线位 | A.loop.1–4，宽 2.4 | 新增设计 | 第二排地块 back_gap、A.loop.terrace 接楼梯、A.loop.f 接码头 | ~4 |
| D9 | 站房背街 + 上山梯 | A.back.*，A.back.hill | 新增设计 | 过街楼 passage、H.s1.30 标高、AD.link | ~4 |
| D10 | 站房过街楼净高 | clear_height 3.2 | 新增设计 | A.river.b、实走 | ~2 |

**> 5 个依赖的有 7 个（D1–D7）。** 列表够长，值得记录；但只有 7 行，一张表就装得下，不需要图数据库或 cascade_score 排序算法——建筑师一眼就能排出 D1 > D2 > D4 > D3。

建筑师补充：D7 是我最担心的。原画码头是一条很宽的卸货带（推车、箩筐、人群），2.3 m 是“走廊”不是“码头”。它一旦放宽，D3（市场退界）、D6（石阶）和所有地块都要动。**这条应该在花更多钱做立面之前先定。**

---

## 4. 写一份 SDG 要多少成本？谁来写？

| 工作 | 谁 | 时长 |
|---|---|---|
| 从原画 + 现有 masterplan + 06_decisions + handoff 起草决策表（question、现值、证据裁片、2 个备选） | LLM Agent | 约 30 分钟机器时间 |
| 依赖项：从代码静态扫描“谁读了这个值” | LLM Agent（比读画可靠得多） | 约 1 小时 |
| 确认哪些是真高连锁、定 reason、删掉凭空编的备选 | **建筑师** | 1–1.5 小时 |
| 把 whitebox.gd 常量搬进 masterplan、加过期检查 | 主控 Agent | 3–4 小时 |
| **合计（鱼市）** | | **约 6–8 小时，其中人 1–1.5 小时** |

LLM 能做什么、不能做什么：
- **能：** 列出候选决策。证据：06_decisions.md 的 G1–G8 就是 Agent 从目标图自动提取的，质量够用。
- **不太能：** 判断哪个尺寸真重要、往哪个方向改。证据：同一件事（檐口），评审说降、美术说升；评审连续 4 轮建议抬相机，没意识到会毁掉锚点拟合。
- **必须建筑师：** 排序与取舍（D7 码头宽度这种“原画比例 vs 可走性”的判断），以及给出“否掉的理由”。

---

## 5. 最小版本（拿 80% 的价值）

三处改动，约半天：

1. **masterplan.json 加 `decisions[]`**：只收 D1–D7。已有家的值（如 `terrain A.rail_terrace.y`）用 `binds` 指过去，不复制；whitebox.gd 里的常量改为从这里读。
2. **资产登记 `depends_on` 快照**：facades.json 每个 variant、concept 目标图记下生成时依赖的决策值。
3. **`city.ps1 plan` 报“过期资产”**：在现有 `layout_impact` 旁边加一节，比较快照与当前值，列出需要重画的立面/目标图。程序化部分照旧全量重建（反正只要 1–2 分钟）。

```json
"decisions": [
  {
    "id": "D.A.rail_terrace_y",
    "question": "铁路台地比码头高多少，才能让拱廊带在原画机位露出来？",
    "value": 4.5, "unit": "m",
    "provenance": "根据原画推断",
    "evidence": { "image": "harbor-five-views/01-harbor.png", "px_box": [200, 470, 660, 600],
                  "seen": "列车高于市场屋面，下有约 8 个拱" },
    "binds": ["terrain[A.rail_terrace].y", "landmarks[rail.line].y", "landmarks[rail.arcade_wall].y"],
    "rejected": [
      { "value": 0.0, "why": "火车与屋面同高，拱廊不可见", "by": "review 20261126-1220" },
      { "value": 3.0, "why": "拱廊仍被市场屋顶遮住", "by": "review 20261126-1300" }
    ],
    "reason": "4.5 m 时拱廊带落在 y≈480–600，且与 view.arcade 限高 4.0 配合",
    "check": ["section:S1", "camera:painting", "walk"],
    "status": "locked", "decided_by": "主控 2026-11-26"
  },
  {
    "id": "D.A.shop_arcade",
    "question": "临水店屋底层是浅檐还是可穿行的深廊？",
    "value": { "depth": 1.4, "ground_h": 3.0, "bay": [1.6, 2.0] },
    "provenance": "新增设计",
    "evidence": { "image": "verification/concept/A_quay/04_target_google-gemini-nano-banana-2-1_0.png", "rule": "G1" },
    "binds": ["code:whitebox.gd SHOP_DEPTH", "code:whitebox.gd SHOP_H", "lot_rules.districts.A.depth"],
    "rejected": [ { "value": { "depth": 0.0 }, "why": "近景读成素墙", "by": "review 20261126-1630" } ],
    "reason": "容纳柜台 + 柱后 0.5 m，横移时柱挡柜台产生视差",
    "status": "open"
  }
],
```

facades.json 里每个 variant 加一行：

```json
"depends_on": { "D.A.shop_arcade.ground_h": 3.0, "D.A.shop_arcade.bay": [1.6, 2.0], "template_m": [5.39, 4.0] }
```

`masterplan.py` 新增检查（伪代码）：

```
for asset in facades.library.*.variants + concept targets:
    for key, snap in asset.depends_on:
        if current(key) != snap: stale.append(asset, key, snap → current)
checks.json → "stale_assets": [...]   # 和 layout_impact 一起显示在 reports/masterplan/index.html
```

**不做的部分**（留到证明有用再说）：cascade_score 自动排序、跨决策的传播图、模式库、`invalidation` 规则语言。

额外一条零成本的收益：主控收到评审意见时，先对照 `decisions[].rejected` 过滤，“已否方案”直接回复不改。这能直接打掉 #3、#6 这类来回拉扯，而且不违反“评审不看制作者结论”的规则（过滤发生在评审之后）。

---

## 判定

| 版本 | 判定 | 理由 |
|---|---|---|
| 最小版（decisions 7 条 + depends_on + 过期报告） | **现在做** | 阶段 4“城区规则”本来就要求写出市场的开间、出檐、前柱、柜台规则；把 whitebox.gd 的硬编码尺寸搬进真相源是该做的欠账。半天成本，能防“改回已否方案”和“立面图默默过期”。 |
| 完整 SDG（图引擎、cascade_score、按图选择性重建、模式库） | **以后** | 只覆盖约 1/4 的返工；程序化重建只要 1–2 分钟，付费资产累计 $0.40，选择性失效省不出钱。先跑 v0 第 3 节的脚本化改稿实验（“码头抬高 0.6 m”）：如果最小版已达到 80% 效果，按 v0 第 4 节放弃条件，不主张方法新颖。 |
| 当前真正的瓶颈 | 另行处理 | 几何 bug 回归测试（反例工单）、评审问题归属（空间/画面）的准确率、给用户的待拍板清单（天空机位已拖 5 轮）。 |

---
Drafted by Claude (Anthropic), based on the direction of Shixuan Sun.
