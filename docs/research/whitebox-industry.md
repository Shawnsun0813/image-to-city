# 白盒（blockout）行业做法调研 · 2026-11-26

用途：内部笔记，指导 V1–V2 生成器。来源均为公开资料；标“未查证”的为经验值。

## 采用了什么、对应到项目哪里

| 行业做法 | 来源 | 本项目实现 |
|---|---|---|
| 先定度量表，再搭体块 | The Level Design Book · https://book.leveldesignbook.com/process/blockout/metrics | 台阶 0.17 m 级高（`whitebox.gd` 自动分级），坡度上限在 `masterplan.json → limits`；胶囊 0.3 m 半径 / 1.72 m 高 / 眼高 1.55 m（沿用现有 `walker.gd`） |
| 尽早放进角色实走；每区放人形比例尺 | Radiator · https://www.blog.radiator.debacle.us/2017/09/how-to-graybox-blockout-3d-video-game.html | `--walktest` 自动实走 909 m；每个街口一个 1.8 m 红色比例尺（R 键开关） |
| 每块灰盒写明“意图” | 同上 | 每个节点带 `role / object_id / district / provenance` 元数据 |
| 路网 → 地块 → 体块，固定种子可复现 | CityEngine 地块细分 · https://doc.arcgis.com/en/cityengine/latest/help/help-layers-block-parameters.htm ；Insomniac / Epic City Sample（Houdini） | `masterplan.py → generate_lots`：沿街临街地块 + 背街填充，CRC 种子，地块 ID 稳定 |
| 道路随地形重算 | Ubisoft《幽灵行动：荒野》· https://80.lv/articles/procedural-technology-in-ghost-recon-wildlands/ | 改台地标高后，路面坡度、楼梯梯段、剖面一起重算并检查 |
| Layout 先定机位再搭景，按镜头对照 | Disney Animation layout · https://disneyanimation.com/process/layout/ | 原画机位拟合 + 叠图；V1 截图并排对照（`verification/whitebox/v1/compare.png`） |
| 明暗（notan）眯眼检查 | https://drawpaintacademy.com/notan/（用于白盒属推断） | 待做：灰度 3 级对比脚本 |

## 道路与地形（读源码所得）

- Godot Road Generator（MIT）：同一节点处两段共享截面，避免接缝；碰撞直接用可见网格做 trimesh；本身不做地形吸附。→ 我们让**地形实体承担全部地面碰撞**，路面只是贴在上面的色带，接缝处加圆盘；桥面用自身网格做 trimesh。
- Terrain3D：高度图 1 px = 1 m、海平面为 0；单层高度图表达不了“桥面下还有通道”。→ 台地用多边形挤出，桥、高架、楼梯单独建网格，暂不引入插件。

## 未查证

小巷宽度、街道坡度上限为经验值；Embark / Remedy / 刺客信条无公开白盒资料；Insomniac 细节在付费墙后。
