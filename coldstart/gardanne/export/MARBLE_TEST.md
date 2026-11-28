# Marble Chisel 实测：加尔达讷两块相邻街区

## 文件（都在本文件夹）
| 文件 | 内容 | 尺寸 |
|---|---|---|
| `gardanne_A_middle_town.glb` | A 中城：坡脚之上的中台、柏树列、上城街南段 | x −55…45，z −20…45 m，约 2.7 千面，0.5 MB |
| `gardanne_B_church_hill.glb` | B 教堂山：上城街北段、教堂与钟楼、东侧大房 | x −55…45，z −85…−20 m，约 2.2 千面，0.4 MB |
| `gardanne_full_city.glb` | 整城（含远山地面，备用） | 2.2 MB |
| `reference_A_middle_town.jpg` / `reference_B_church_hill.jpg` | 原画中对应这两块的裁切（按拟合机位投影算出） | — |
| `reference_full_painting.jpg` | 原画全图 | — |

- 两块在 z = −20 m 处相接：A 的北边就是 B 的南边。步行路线从 A 穿过这条线进入 B。
- 单位为米，Y 轴向上。
- 骑在边界上的房子只归中心所在的那一块，所以边界两侧会差几米。
- 白模没有贴图，只带颜色。Chisel 只用它的形体。

## 操作步骤（需要你的账号；上传等于对外发布，塞尚画是公版，可以传）
1. 打开 Marble，进入 Chisel（灰模 / 参考几何）模式。
2. 上传 `gardanne_A_middle_town.glb`，摆好位置和比例（单位是米）。
3. 风格参考用 `reference_A_middle_town.jpg`；如果只允许传一张图，就用 `reference_full_painting.jpg`。
4. 提示词（英文）：
   `Paul Cézanne oil sketch of a Provençal hill village, Gardanne 1885: ochre and cream walls, terracotta roofs, dark green cypresses, olive trees, loose visible brushstrokes, unfinished canvas showing through, soft afternoon light`
5. 生成。B 块重复一遍，**提示词和风格图保持完全相同**，这样才能看出接缝。
6. 每块截 4 张图：
   - 尽量接近原画的角度
   - 站在街上平视
   - 绕过一个转角
   - 在两块交界处，分别从 A 看 B、从 B 看 A
7. 记下：生成时间、用了多少额度、能不能导出（免费版不能导出）。

## 打分表（1–5，填好后交给独立评审核对）
| 项 | A | B | 说明 |
|---|---|---|---|
| 原画机位像不像塞尚这张画 | | | |
| 走近 / 转角的画质 | | | |
| 几何是否忠于白模（台阶、台地高差、教堂位置） | | | |
| 能不能走（碰撞是否贴合） | | | |
| **两块之间的接缝**（色温、笔触、光线是否连续） | — | — | |

对照组：同机位的我们自己的白模截图在 `../build/shots/`。我们的水彩皮肤还没做，所以本次只比“Marble 皮肤 vs 无皮肤”，以及 Marble 能否忠于骨架。
