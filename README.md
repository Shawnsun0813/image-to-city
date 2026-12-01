# Image-to-City（当前范围：`SCOPE.md` v2.0）

一张参考图 → 空间正确、可行走、可按 ID 修改、画面忠实的三维城市。两阶段交付：**M1 建筑师骨架与工具核心**（当前主线）→ **M2 视觉皮肤插件**（探针阶段）。下面是 M1 的工作命令；Godot 用 `.local/godot/Godot_v4.5.1-stable_win64.exe`，路径含空格时给 `--walktest=` / `--bundle=` 整体加引号。

| 步骤 | 命令 | 产出 |
|---|---|---|
| 编译 | `python coldstart/tools/compile_city.py coldstart/<city>` | `build/layout.json`、`checks.json`（含主街 D/H、对景检查） |
| 实走测试 | `Godot --headless --path . res://coldstart/tools/city.tscn -- --city=res://coldstart/<city> "--walktest=<abs>/walk.json"` | PASS / FAIL |
| 交接包 | `Godot --path . res://coldstart/tools/city.tscn -- --city=res://coldstart/<city> "--bundle=<abs>/export/<city>"` | `clay_painting.png`、`clay_section.png`、`clay_nolli.png`、`whitebox.glb`、`cameras.json`、`depth_<camera>.exr / _16.png / .png` |
| `.glb` 校验 | `python verification/tools/glb_check.py coldstart/<city> export/<city>/whitebox.glb` | ID 覆盖、UV 无重叠、`_col` 碰撞、无描边壳 |
| 局部修改（手写） | `python tools/architect_ir/patch_mode.py <patch.yaml> --city coldstart/<city>` | 冻结检查 + 静态预检后写入 `spec.json` |
| 局部修改（单次模型调用） | `python tools/architect_ir/llm_once.py patch coldstart/<city> "任务描述" [--model opus]` | 一次请求（默认 Sonnet 5.5），结果走同一套冻结与预检；费用记入 `architect/api_ledger.json` |
| 结构蓝图（单次模型调用） | `python tools/architect_ir/llm_once.py blueprint coldstart/<city> [--model opus] [--write]` | 扁平蓝图 → architect-ir/1 → 确定性编译 + 静态预检 |
| M2 单帧探针（花钱，需批准） | `python verification/tools/restyle_probe.py coldstart/<city> export/<city>` | `restyle_probe_sheet.png` |
| M2 逐机位重绘（花钱，需批准） | `python tools/m2_skin/restyle_views.py coldstart/<city> export/<city> [--max-usd 1.0]` | `export/<city>/skin/restyle_<camera>.png`（原画机位作风格锚） |
| M2 投影烘焙（$0） | `python tools/m2_skin/bake_skin.py export/<city>` | `skin/whitebox_skinned.glb`（每节点一张贴图、unlit）+ `skin_report.json`（观测 / 斜视兜底 / 平滑填充覆盖率、跨视角一致性）；v1：72° 掠射剔除（无正视样本时 85° 兜底）、cos⁶ + 像素分辨率加权、频率分离融合、逐对象腐蚀掩膜 + 深度边缘余量、推拉平滑填充；`--legacy` = v0 |
| M2 留出机位 | `python tools/m2_skin/novel_cams.py export/<city>` | `skin/cameras_novel.json`（不参与烘焙的环绕俯视 + 街上前移步行机位） |
| 冷启动蓝图 | `python tools/architect_ir/llm_once.py blueprint coldstart/<city> --init --write [--backend cli]` | 只有画作时自动写最小底稿，同一次调用给出场地尺寸与画家站位；`--recompile <raw.json/ir.yaml>` 零调用重新修复 + 编译 |
| 任意 `.glb` 按机位渲染 | `Godot --path . res://coldstart/tools/city.tscn -- "--glbview=<glb>" "--cams=<cameras.json>" "--out=<dir>"` | 每个机位一张 PNG（消费端检查交接包） |
| M2 对比图 + 指标 | `python tools/m2_skin/compare_sheet.py coldstart/<city> export/<city>/` | `skin/m2_sheet.png`、`skin_report.json → render_vs_restyle` |
| M2 精选机位 | `python tools/m2_skin/showcase.py export/<city>` → `Godot ... -- "--showcase=<export/<city> 绝对路径>"` → `showcase.py export/<city> --sheet` | `skin/showcase_sheet.png`（原画机位 + 3 个 45° 沙盘 + 最佳街景） |

以下为早期水彩港城（第一、二代）的说明，保留备查。

# 水彩港城

在 Windows PowerShell 或 PowerShell 7 中进入项目根目录。当前工作副本包含便携 Godot 4.5.1 标准版。引擎、导出模板和启动器均使用项目内的 `.local/`，游戏采用 GDScript 和 OpenGL Compatibility。

本版的可走入样板是滨水鱼摊、石阶和一艘系泊近船。用 `.\city.ps1 market` 直接从外檐进入，或双击 [.local/market-build/Harbor.exe](.local/market-build/Harbor.exe)。第一次运行发布包或在编辑器按 F5 会从市场出生，此后可以恢复样板存档。市场命令可重复从固定出生点进入，保留已领物品。原城市存档由 `.\city.ps1 play` 打开。[样板实拍与独立审核](verification/market-bay/index.html) · [实测报告](verification/market-bay/report.md) · [上一版三机位对照](verification/waterfront/index.html)

## 生成与游玩

```powershell
.\city.ps1 generate
.\city.ps1 play
```

第一条命令清点原图、编译规划并在无窗口进程里生成 Godot 场景，结束后再执行第二条。要验证从全新目录生成，可指定一个尚不存在的目录名。两条命令使用同一个名称即可。

```powershell
.\city.ps1 generate -Output HarborNew
.\city.ps1 play -Output HarborNew
```

只生成最初的一桥两区样板可用 `.\city.ps1 generate -Sample -Output TwoBanks`。使用 `.\city.ps1 edit` 打开可编辑场景，Godot 的 F6 运行当前场景，F5 运行完整游戏。区域内建筑、檐口、路面、碰撞体和操作点可以在场景树中选取。

如果 Windows 禁止直接运行本地 ps1，可在同一目录使用 `powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\city.ps1 generate`，再将末尾的 `generate` 换成 `play`。该选项只应用于这一进程。

### 操作

WASD 或方向键行走，移动鼠标环顾。对准车站售票机或对岸的市场摊位，在提示出现时按 E 领取。院门用 E 开合。F5 写入存档，Q 保存并退出，Esc 释放鼠标，点击窗口继续环顾。领取和开门状态也会立即保存。

原城市模式首次从 A 区钟楼车站出发。绕过市场厅，沿岸走到桥台，穿过石桥进入 B 区。北部两个扩展街区可经两岸的联络道到达。存档随玩家账号写入 Godot 的 `user://harbor/save.json`，物品绑定持久对象 ID，且保留上一份备份。测试运行使用独立存档。

### Windows 发布包

```powershell
.\city.ps1 export
& .\.local\market-build\Harbor.exe
```

复制发布版时一起复制 `.local/market-build/Harbor.exe` 和同目录的 `Harbor.pck`。在只含项目源码的新机器上，运行 `.\tools\prepare.ps1` 下载编辑器；需要导出时运行 `.\tools\prepare.ps1 -Templates`。脚本验证官方发行包 SHA-512 并只提取匹配的 Windows x86_64 模板。普通游玩、生成和测试都可以离线运行。[Godot 官方发行页](https://godotengine.org/download/archive/4.5.1-stable/)

## 追加一张水彩到同一座城

1. 将 PNG、JPEG 或 BMP 放进 `references/`，保留此前的原图。第一批十张图沿用原有的 `harbor-five-views/` 目录。可使用中文文件名。
2. 运行 `.\city.ps1 generate`。打开 `references_manifest.json` 查图像身份、用途、视角判断和置信度，查看 `reports/reference_delta.json` 查此次变动。
3. 打开 `city.plan.json` 查地标依据、冲突裁决、材质参数、留出图和未知区域。`waterfront/generation.json` 给出此次重建的分区。更新后继续用 `.\city.ps1 play` 进入原存档。

首批地标关系已经依据提供的水彩逐张判读。新增图片的像素证据、调色和已知视角匹配可以离线处理。若新图揭示了原先不可见的空间关系，可以通过同名 `.ref.json` 补充它与持久地标的对应。几何尺度、操作位置和北岸扩展的尺寸属于可编辑设计值。要补拍，目前最有价值的是距车站临水外墙约两米、能同时看见正立面转角和侧窗的一张画。

### 修改规则与美术

| 文件 | 修改内容 |
|---|---|
| `config/layout.json` | A 区专属建筑、A/B 地块边界、岸线禁建区、街道、种子、扩展区、机位 |
| `config/reference_evidence.json` | 初始十张原图的证据记录 |
| `config/city_design.json` | 统一规划的地标、参数、来源、人工裁决 |
| `tools/generate.gd`，`art/` | 两区共用的生成器、建筑与水岸规则、附着表面的水彩着色 |
| `runtime/` | 玩家、射线检查、跨区加载、物品与院门存档、路线验证 |

长期设计调整优先改配置。需要在编辑器里手工改造建筑时，可将分区场景另存为独立的 `.tscn`，或在单独的场景中实例化并覆盖属性。

## 复测

```powershell
.\tools\test-runtime.ps1 -Generated res://waterfront -Expanded
.\city.ps1 export
.\city.ps1 benchmark
```

物理测试包含往返、移动普通街、两类故障和扩展区读档。性能测试单独启动发布版的两个可见窗口进程，固定分辨率 1280×720，记录操作系统侧工作集峰值、启动至可操作时间、完整路线 p95/p99、桥头静止帧和跨区停顿。当次结果存入带时间戳的 `verification/visible-*/`。

重启后，在开启其他大型应用前运行 `.\city.ps1 baseline`，再执行 `.\city.ps1 benchmark`。基线记录采样时间、开机时长、物理内存和 GPU。性能测试使用现成发布包，测量期间不用启动编辑器或生成器。
