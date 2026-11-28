# 前景市场、钟楼车站与右桥 · 实机验收

布局版本 `harbor-waterfront-2`。独立只读审核员通过了三个美术节点。Windows 发布包通过正常路线及旧存档回归。返程帧时间 p95 为 33.968 ms，较 33.3 ms 目标高 0.668 ms。[审片页](index.html) · [三联总览](overview-triptych.jpg) · [桥头到侧巷 MP4](walk-2/bridge-market-alley.mp4)

## 项目入口与重现

在项目根目录运行。启动命令直接进入上一份个人存档，验证脚本另用独立存档。

```powershell
.\city.ps1 play
.\city.ps1 edit
```

不打开编辑器也可以双击 [Harbor.exe](../../.local/waterfront-build/Harbor.exe)。复制时带上同目录 Harbor.pck。可编辑总场景为 [City.tscn](../../waterfront/City.tscn)。从一个干净的新目录生成并启动同一座城：

```powershell
.\city.ps1 generate -Output HarborNew
.\city.ps1 play -Output HarborNew
```

已另行在空目录生成 A–D 全部场景，并从该输出启动自动玩家，去程 52 项通过。[全新输出记录](clean-build/generation.json) · [实跑报告](clean-check/outbound.json)

WASD 行走，鼠标环顾，E 操作，Q 保存退出。把新原图放入 `references/` 后运行 `.\city.ps1 generate`。新增输入及受影响区域写入 [reference_delta.json](../../reports/reference_delta.json)，每次的场景更新写入 [generation.json](../../waterfront/generation.json)。新增图要改变主要地标关系时，可通过同名 .ref.json 记录可见地标与对应依据。[项目说明](../../README.md)

## 画幅、原图与场景

修改前先用旧 Windows 发布包复现了 [1280 × 720 原帧](before/Overview.png)，并存档源码、配置与生成场景。截图入口从 main.tscn 进入 runtime/harbor.gd，装入 common.tscn 的 Overview 标记，由 runtime/route_test.gd 的 take_pictures 取景。对照使用原画的完整边界；前后两张均在 1080 × 720 视口直接渲染。[旧版快照](before/project.zip) · [版本、画幅及 SHA-256](baseline.json)

| 机位 | 眼点 XYZ（米） | 看向 XYZ（米） | 垂直视场 |
|---|---|---|---|
| 旧版 | −4，23，48 | −11，3，−6 | 64° |
| 本版 | −57.534，18，67 | −30.3718，2.6658，9.973 | 44.874° |

以 [01-harbor](../../harbor-five-views/01-harbor.png) 校准市场屋檐、钟顶、站房端点、两座桥台及拱顶、灯塔、岸线转折与山脊。旧机位的高视点和宽视场拉大了站前空地；纠正机位后，屋顶仍需扩大，河岸仍需改线，后排住宅也需要真实高差才能叠起。叠图里的白点是场景投影，山脊是分段轮廓，屋顶为包围盒角点。原画的透视和绝对尺度均无测量标定。[原图标点](source-landmarks.png) · [旧版偏差](before-3x2/overlay.jpg) · [灰模偏差](gray-2/overlay.jpg) · [最终实机投影](final-views/projection.json)

市场木构与遮挡参考 [03-fish-market](../../harbor-five-views/03-fish-market.png)，站房取自 [03-square](../../harbor-five-views/03-square.png) 与 [04-platform](../../harbor-five-views/04-platform.png)，桥面参考 [04-stone-bridge](../../harbor-five-views/04-stone-bridge.png)。檐底纵深、玩家可走的屋后转角属设计推断。两组局部分别按柱宽和岸石层高做近似尺度匹配，保留原图和实机取样框；水彩本身无法给出严格的像素/米比例。[六种原画材质](pigments.jpg) · [局部尺度与裁框](final-views/crop-scale.json)

## 三个节点的审核记录

修改前由独立子 Agent `art_review` 打开原画与实机，指出左下市场屋面占比不足、站前空地和直河道分散视线、坡后住宅与山脊缺少层次。同一审核者持续读取每轮实际产物。主执行者负责编辑和渲染。

| 节点 | 第一次实机检查 | 返修与复审 |
|---|---|---|
| 构图与地形 | [首轮灰模](gray-1/Overview.png)。市场、站房与桥已建立前后关系，山脊锯齿和成行屋群仍突出，前景屋面偏长。 | 修短屋面，打散坡上屋群并重做山脊。第一次返修通过。[灰模](gray-2/Overview.png) · [原画／投影并排](gray-2/landmarks.jpg) |
| 可走入的市场、水岸 | [首轮檐下](material-1/eaves-pair.jpg)与[首轮水岸](material-1/tide-pair.jpg)。柱上横纹、水边硬接缝和过亮水纹最明显。 | 第一次返修改顺构件木纹，增加潮湿晕染、栈桥与桩脚接触。审核员在[第二版檐下](material-2/eaves-pair.jpg)发现椽端穿顶和曝光问题。调整椽条位置、明暗和水面后，第二次返修通过。[檐下](material-3/eaves-pair.jpg) · [石岸](material-3/tide-pair.jpg) |
| 桥头至侧巷 | [第一段路线](walk-1/sequence.jpg)。桥头树遮钟楼；第 0088 帧的坡脚见天，迎面小店只有暗窗。 | 坡脚延到海床，小店补实门窗、挑檐和摊架，吊杆、绳桩与货箱串联转向路线，调整桥头树位。第一次返修通过。[同帧返修前](walk-1/frame_0088.jpg) · [返修后](walk-2/frame_0088.jpg) |

**独立审核最终意见**

1. 结论为通过，范围限于本次重做区域。
2. 第 0000 帧可同时看见钟面、站房拱窗和桥栏，第 0088 帧右坡接地，左侧木吊架与水面指向市场。第 0306–0311 帧能区分梁架、前柱和货台。第 0414–0416、0464–0469 帧可追踪墙角笔触和窗台侧面，所查帧未见明显缺面、拉伸或笔触滑动。[桥头](walk-2/frame_0000.jpg) · [檐下连续帧](walk-2/under-eaves-continuous.jpg) · [绕角实帧](walk-2/frame_0415.jpg) · [侧巷](walk-2/side-alley-continuous.jpg)
3. 最大差距在总览左上住宅坡。树冠和屋顶轮廓重复，坡体左缘有突兀的竖直断面。街面人物衣帽的折面也比原画硬。[最终总览](final-views/Overview.png)
4. 若再细化，应从同机位看见坡缘随地势收低，近、中、远屋群疏密有变化，并保住桥头钟面、水岸吊架、檐下货台与绕角后的窗台侧面。

## 实际修改范围

- **几何和布局**：config/layout.json 与 tools/generate.gd 控制 A 区地块、两馆屋顶、站房和钟楼比例、桥拱与桥面碰撞、岸线、坡面与机位。art/waterfront.gd 生成可走入的市场、房屋侧面、摊架、桩栈、船和沿坡屋群。art/architecture.gd、art/landscape.gd、art/geometry.gd 提供塔楼、轮廓、网格绕序、木纹轴与阴影设置。
- **水彩与光照**：art/waterfront_wash.gdshader 使用物体局部坐标生成木构、屋面、墙面笔触，水岸颜色跟随世界空间的岸线与水位。runtime/harbor_light.gd 统一游戏和编辑场景的灯光。
- **运行与交付**：runtime/harbor.gd、runtime/route_test.gd、project.godot、city.ps1、export_presets.cfg 及测试脚本连接新版场景、截图和发布包。waterfront/ 保留既有 A–D 四区。旧 generated/ 和旧发布包另存。玩家和存档代码沿用原版本。近景木梁、窗框、摊位、吊杆和岸石由可编辑的 Godot 网格搭建。
- **验收工具**：tools/art_review.gd 与 tools/render-waterfront.ps1 取实机图及机位，tools/waterfront-evidence.py 和 tools/assemble-waterfront-film.py 制作对照板与影片。清单记录与旧快照逐文件比较的结果和新版发布包哈希。[文件清单](file-changes.json)

## 玩法回归

| 用例 | 实跑结果 | 证据 |
|---|---|---|
| 站前绕市场、A 领票、过桥、B 领凭条、卸载 A、院门碰撞／开合、保存退出 | 52 项通过，约 195.0 米；两种物品各一份，重复按键、隔墙和超距获取均受阻 | [去程](gameplay-final/outbound.json) |
| 新进程恢复 B、回 A 原售票机 | 13 项通过，约 48.6 米，门和两份凭证状态恢复 | [返程](gameplay-final/return.json) |
| 移动普通街并重新生成后，验证入口、操作点和已领身份 | 34 项通过 | [重新生成](gameplay-final/regenerated.json) |
| 旧发布版存档副本读入当前版本，再走回 A | 13 项通过，保留 city.station.ticket、city.market.slip 和院门状态 | [旧存档回归](legacy-final/return.json) |
| 故意复制持久 ID；故意在操作位加栏杆 | 两个故障均被检测。前者报重复 ID，后者在 B 凭条的操作提示断言失败 | [重复身份](gameplay-final/negative-duplicate/outbound.json) · [堵住入口](gameplay-final/negative-railing/outbound.json) |
| 原有 C、D 区通路与新进程恢复 | 23 项和 14 项通过 | [原有街区](gameplay-final/expansion.json) · [恢复](gameplay-final/expansion-resume.json) |

街面录像沿物理胶囊的实际路线取景。镜头依次跟随桥头、市场入口、梁下、侧墙和转角；场景分区随玩家移动而加载。Godot 每四个 60 Hz 物理步取一帧，编码为 1080 × 720、15 FPS 的 H.264 影片，时长 32.267 秒。该采样率只用于审片。[路线完成记录](walk-2/walk.json) · [484 帧位置与朝向](walk-2/cameras.json)

## 单独发布版性能

在目标机 SHIXUAN_SUN 上用独立进程运行最终 Windows 发布版，窗口可见，1280 × 720，Godot 4.5.1 Standard，Compatibility，OpenGL 3.3，AMD Radeon(TM) Graphics。Windows build 26200，物理内存 14.78 GiB，驱动报告专用显存 1 GiB。采样时生成、渲染取证和视频编码均已结束。

| 进程 | 启动至可操作 | 帧时间 p95 | 帧时间 p99 | 跨区最大帧 | 进程峰值工作集 |
|---|---:|---:|---:|---:|---:|
| A → B | 4.392 s | 25.124 ms | 29.545 ms | 38.598 ms | 286.9 MiB |
| B 读档 → A | 3.949 s | 33.968 ms | 42.783 ms | 77.145 ms | 281.1 MiB |

桥头静止 119 帧的 p95 为 18.012 ms。较长的跨区帧出现在返程装入 A 时，场景处理本身占 52.1 ms。两程跨区均低于 100 ms。先前的采样促使我们把阴影贴图限制在 2048，并减少绳索、窗格等细件投影；最终采样仍有 0.668 ms 的返程 p95 缺口。两次采样系统内存负载不同，无法把整段帧率差异归于这一项调整。[上线前采样](perf-1/outbound-process.json) · [最终去程](perf-final/outbound-process.json) · [最终返程](perf-final/return-process.json)

**待目标机补测**：重启后的空闲基线。此次系统已运行约 30.6 天，采样开始时内存使用率 91%，可用 1.23 GiB。未重启用户电脑。下次正常重启后可从项目根目录运行 `.\city.ps1 baseline`，再运行 `.\city.ps1 benchmark` 复测同一路线。[本次系统读数](perf-final/start-memory.json)

