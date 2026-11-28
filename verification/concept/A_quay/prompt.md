# A 码头街口 · 画外设计目标图（输入包与指令）

状态：**等待图像生成**。本机没有配置任何图像生成接口，生成方式待用户决定。生成结果属于“新增设计”。

## 输入图（按顺序上传）
1. `01_painting.png`：主水彩原画
2. `02a_market_timber_stalls.png`、`02b_houses_walls_doors.png`、`02c_willow_cherry_canopy.png`、`02d_quay_edge_steps_boats.png`、`02e_fish_market_eye_level.png`：原画中的市场、民居、树冠、码头细节，以及鱼市的人眼高度视角
3. `03_clay.png`：A 码头街口的行人机位灰模（眼高 1.6 m，视场角 62°，1536×1024）
4. `03_ids.png`：同一机位的对象分区，每种颜色代表一个对象；`03_depth.png`：同机位深度，白近黑远，0–45 m

参考用（不必上传）：`03_current.png` 是当前游戏实拍，`versions.json` 记录了场景和材质版本。

## 指令（中文，可直接粘贴）
图 1 是这座海湾小城的主水彩原画；图 2 是原画中市场、木屋和树冠的细节参考；图 3 是 A 码头街口的行人机位灰模；图 4 是同机位的对象分区。请为图 3 生成一张可供 3D 环境美术制作的街景水彩目标图。保持相机、道路边界、屋脊高度、建筑占地和码头入口。重点设计左侧住宅临街面的开间、门窗、出檐与店面陈列，让前柱、柜台、背墙有清楚的遮挡层次；右侧按原画画出有透光空隙的树冠，并交代墙脚、铺地和驳岸如何相接。沿用图 1 的暖墙、深木构、冷暖树色与远近层次。画外细节允许原创。直接输出同机位的完整画面。

## English version (for models that follow English better)
Image 1 is the main watercolor painting of this bay town; image 2 shows detail references from it (market timber stalls, houses, tree canopies, quay). Image 3 is a grey clay render of the "A quay street corner" from pedestrian eye height; image 4 is the object-ID segmentation from the same camera (and a depth map, white near / black far). Produce a watercolor street-view target image for 3D environment art from exactly the camera of image 3. Keep the camera, road edges, ridge heights, building footprints and the quay entrance. Design the left houses' street frontage: bays, doors and windows, eaves overhang and shop displays, with clear occlusion layers (front posts → counter → back wall). On the right, paint a tree canopy with gaps of sky as in the painting, and show how wall bases, paving and the quay edge meet. Keep image 1's warm walls, dark timber, warm/cool foliage and depth layering. Details outside the painting may be invented. Output the full frame from the same camera, 1536×1024.

## 生成后怎么用（不把整张图投回街道）
1. 存成 `04_target.png`，在 `versions.json` 里标注“新增设计”和所用模型
2. 从目标图里提取可建造的决定，写成“构件规则”。例如：
   - 左侧改成三个木构开间，前柱后退形成檐廊，柜台放在柱后
   - 右侧树冠露出天空，树后能看见驳岸

   开间、檐柱、柜台、树冠轮廓 → 主控把它们写进资产生成规则（几何）；木纹、墙面晕染、石缝 → 美术处理（纹理）
3. 验收时三张图并排：当前实拍、AI 目标图、修改后的 Godot 实拍。再从 `09_adjacent_current.png` 那个相邻机位横移和转身，确认不是只有目标机位好看
