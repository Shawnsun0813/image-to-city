# 滨水鱼市 · 玩家眼高样板

**独立美术审核结论为返修。** 本轮只做了一组鱼市开间、一截可上下的岸阶和一艘系泊近船。两轮审图后停止复制到其他街区。已有城市的四区拓扑、两种凭证和院门继续使用。[审片页](index.html) · [最后一版实机](delivery/MarketEye.png) · [五秒行走录像](delivery/fish-market-walk.mp4)

## 打开与游玩

在项目根目录运行 `.\city.ps1 market`，每次从鱼摊外檐进入。WASD 行走，鼠标转向。沿石阶向下抵达木栈，转身即可看见柜台侧面。从摊前回到上层，顺岸往桥和站房方向走即可领票，E 操作，Q 保存退出。

可双击 [Windows 发布包](../../.local/market-build/Harbor.exe)，复制时带上相邻的 Harbor.pck。第一次运行发布包或在 [Godot 项目](../../project.godot) 中按 F5 会从市场出生，之后普通启动可恢复样板存档。强制从市场进入的命令继续保留已领状态。样板用独立的 `user://harbor/market-bay.json`；原有城市存档仍由 `.\city.ps1 play` 读取。编辑用 `.\city.ps1 edit`，离线重新生成用 `.\city.ps1 generate`。便携 Godot 4.5.1 标准版及所需工具已在本机，无新增安装或云服务。

## 锁定机位与美术依据

原项目总览由 main.tscn 加载 waterfront/common.tscn 的 Overview 标记渲染。开工前重渲了实机，该图的 **1080 × 720 全部 RGB 像素**与上一轮的 After 完全一致。原场景与源码已另存快照。[基线](baseline/Overview.png) · [比对结果与快照哈希](baseline/registration.json) · [源码／场景快照](starting-project.zip)

两台相机固定画幅 3∶2，直接出图。基线和交付版的世界位置、朝向、垂直视场、分辨率逐项相等。总览眼点为 (−57.534, 18, 67) 米，垂直视场 44.874°。檐下眼点为 (−48.3473, 1.60, 35.6504) 米，垂直视场 68°，朝桥拱与泊位方向。总览取齐既有城区，檐下和录像按游戏的正常分区加载绘制。[总览修改前／后](delivery/Overview-comparison.jpg) · [眼高修改前／后](delivery/MarketEye-comparison.jpg) · [精确参数](delivery/locked-cameras.json)

[03-fish-market 原画](../../harbor-five-views/03-fish-market.png) 提供同向的檐下、鱼筐、靠泊船、石岸与右桥关系。[01-harbor](../../harbor-five-views/01-harbor.png) 约束样板放回城中的位置。具体镜头焦距、眼点、柜台和码头之间的距离属于推断。局部比对使用原图裁片；没有把原画投影到模型上。[原画六组局部](reference-details.jpg) · [原画／交付版眼高](delivery/reference-eye.jpg)

## 做进场景的资产

- **开间。** 立柱有切角，斜撑、穿出的横梁、檐底板和椽子分开建模。柜台有支脚、围板、工作布和鱼筐。后排是工作台、托架、釉罐与叠碗。吊秤配有浅盘、卷边、吊环和吊线。红鱼、银鱼、尾鳍、鱼眼、筐的经纬蔑条均为三维几何。
- **岸线。** 逐块生成宽度和边角不同的踏石，低位岸石使用湿色。石阶鼻口的平顺碰撞面连通上层摊前和低位木栈；桩顶留出绳圈。浅水用岸线、岸底色和局部色斑过渡，亮浪集中到岸边与泊位。
- **近船。** 船体分五层舷板并有内侧厚度。肋骨、坐板、前舱、窗框、桅杆和舵桨分开制作。两根有下垂量的系泊绳连接实际船端和岸桩。背景船减少并调整朝向。[船舷局部](delivery/moored-pair.jpg) · [石阶局部](delivery/tidal-pair.jpg)
- **材质。** 原创 512² 纹理的三个通道分别描述纵向木纤维、细颗粒和颜料聚集。它由固定种子的本地脚本生成，局部坐标按构件长轴映射，分别用于木构、布、岸石和鱼体。水岸以世界坐标计算。五种并排色样保留原始截图像素，色卡为对应区域的逐通道中位数。近船舷边和梁下仍比原画规整，实机深水和远山也比原画更暗、更灰。[色样及实机局部](delivery/five-materials.jpg) · [取样坐标和中位数](delivery/sample-regions.json) · [纹理生成来源](../../tools/bake-market-grain.py)

## 独立审核

实际启动了只读子 Agent `market_eye_review`。每轮先交原画局部、玩家眼高原帧、去色图和行走取帧。它未参与制作。两轮都实际打开了八张指定图。

| 问题 | 首轮 | 同一审核员复审 |
|---|---|---|
| 最先露出程序感的细节 | 左下鱼身像带黑点的扁叶，重复方向，与篮沿连成一带。 | 鱼已高过篮沿，但两条红鱼侧腹近似，尾鳍尖细；头形和鳃盖仍不足以指明游向。 |
| 去色能否读清 | 梁架、桌形和岸水分界清楚。鱼筐同灰，亮阶面吞掉立面。 | 承重木架依然清楚，踏面可分，鱼腹仍并成宽灰带。 |
| 移动时的破绽 | 第 12–24 帧挂盘底单薄。第 60／74 帧货物藏入篮沿。 | 第 24 帧吊环和盘沿可辨，吊杆顶点与上方垂杆之间仍有缝。第 36／74 帧可见平直浅黄基底。 |
| 换角度仍成立的改善 | 立柱、斜撑、横梁和椽条的遮挡关系成立。 | 筐内有货、木架仍能读清，近船斜侧向能同时看出舷边、驾驶舱和露天甲板。 |

首轮之后重做了鱼体、尾柄、鱼篮层次和帆布；加厚并连接秤盘；为岸阶补灰浆垫层；转动近船并重接两根缆绳。美术复审对应 final/ 下的实帧。此后为性能缩减远处小件距离及阴影范围，远山住区树冠组数减半，并用索引复用色块网格的顶点，delivery/ 下是与交付包对应的复拍。[首轮移动](review1/movement.jpg) · [复审移动](final/movement.jpg) · [交付版同帧回望](delivery/frame_060.jpg)

**剩余最大瓶颈是鱼体的近景轮廓、受光和接触阴影。** 最值得单独制作的是一只红鲷篮，用筐沿可见的四分之三近景把一尾鱼的头形、鳃盖、亮腹和尾柄做对，再用第二尾压住它。最后回到第 60 帧检验侧面能否一眼辨认朝向。现有原画已足够指导这项工作。若补局部，最有价值的是鱼头和前侧篮沿在同一画面的斜侧特写。[原画／檐下／回望鱼篮](delivery/fish-veto.jpg)

## 玩法回归

可见发布包使用真实碰撞胶囊从市场出生，下至木栈，转身看柜台，沿同一条石阶返回摊前，再走到 A 售票机领取并保存。五秒短片由 75 个连续的 1080 × 720 游戏帧组成，以 15 FPS 编码。角色位移 5.35 米，75 帧均接触地面。影片帧率只用来规定播放节奏。[路线及逐帧机位](delivery/walk.json) · [发布包路线报告](perf-delivery/market.json)

原行走领票套件也实际运行：A→B 正常路线 52 项通过，卸载 A 后保存，新进程返回 A 的 13 项通过，两种物品各一份，院门状态恢复。移动普通街后 34 项通过；人为复制对象 ID 和堵住操作位的两例均触发预期失败。[去程](regression-final/outbound.json) · [读档返程](regression-final/return.json) · [移动普通街](regression-final/regenerated.json) · [重复 ID](regression-final/negative-duplicate/outbound.json) · [堵住操作位](regression-final/negative-railing/outbound.json)


另外从旧发布版的 B 区存档副本启动当前项目并走回 A，13 项恢复检查通过。真实个人存档未用于测试。[旧存档兼容回归](legacy/return.json)

## 目标电脑性能

在 SHIXUAN_SUN 上以 1280 × 720 可见窗口单独运行导出的 Windows 发布版。Windows build 26200，AMD Radeon(TM) Graphics，OpenGL 3.3 Compatibility，专用显存 1 GiB，物理内存 14.78 GiB。画质截图、固定帧率录像与视频编码均在性能测试前完成。市场段从外檐静看开始，包括下阶、在木栈回望和返回上层。全程还包括约 62 米的步行及领票、保存。

| 版本和趟次 | 启动时系统内存占用 | 市场段平均 FPS | 市场段 p95 / p99 | 全程平均 FPS | 首次可操作 | 峰值工作集 |
|---|---:|---:|---:|---:|---:|---:|
| [美术复审版](performance/market-process.json) | 97% | 38.4 | 38.5 / 42.1 ms | 45.2 | 7.29 s | 354.8 MiB |
| [削减远处小件和阴影](perf-shipping/market-process.json) | 99% | 15.1 | 108.5 / 330.5 ms | 20.2 | 8.99 s | 292.0 MiB |
| [同包复测](perf-repeat/market-process.json) | 98% | 8.8 | 373.9 / 490.5 ms | 6.7 | 8.48 s | 304.4 MiB |
| [交付包，稀疏远树和索引网格](perf-delivery/market-process.json) | 97% | 6.5 | 419.3 / 587.9 ms | 5.5 | 9.43 s | 296.4 MiB |

**性能未达目标。** 第一趟市场段均值超过 30 FPS，尾部帧时间已经超标。后续各趟都更慢。交付包把远处山坡树冠组数减半，小件在远处停止绘制，远景停止投影，合批网格复用重复顶点。发布包数据由 17,710,640 字节降至 13,208,544 字节。实测没有证实这些调整能消除慢帧。样板材质均为不透明表面，没有可进一步撤掉的透明叠层。

最后一趟开始时系统内存占用 97%，可用 445 MiB，已开机约 30.6 天。高内存压力与慢帧同现；没有重启后的对照，无法单独归因为内存、GPU 或某一项渲染调整。回归报告的 passed 代表路线功能通过。重启后的空闲基线和发布包帧时间仍待验证。下次正常重启后可运行以下两条命令复测：[实际机器读数](perf-delivery/start-memory.json) · [交付包原始采样](perf-delivery/market-process.json)

```powershell
.\city.ps1 baseline
.\tools\benchmark.ps1 -Market
```

## 改动与复现

近景几何在 [market_bay.gd](../../art/market_bay.gd)，两台机位的檐下姿态在 [market_view.gd](../../art/market_view.gd)，近景材质在 [market_pigment.gdshader](../../art/market_pigment.gdshader)。[market_capture.gd](../../tools/market_capture.gd) 复拍双机位、驱动物理玩家并逐帧记录；[market-plates.py](../../tools/market-plates.py) 生成不调色的局部／样色对照。完整清单含源码修改、生成场景及发布包 SHA-256。[实际文件清单](changes.json)
