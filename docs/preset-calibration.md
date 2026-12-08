# 十二张工厂渐变的显示色校准

此页记录 1.0。1.1 的逐段校准、实渲与相机截图结果见[全画框显示曲线](display-curves.md)。

采用用户从原视频文件取得的 00:02.00 帧。原始帧为 1080 × 1920，BT.709。各卡自上而下取三个干净的小方块，使用每块 RGB 中位数作为显示色目标。原始采样及顺序记录在 [reference_samples.json](../tools/reference_samples.json)。这些数值来自视频帧。补充记录中的 00:13.00 青色是视频显示色，00:10.50 的 `#00E3FF` 来自 C4D 取色器的 sRGB 输入，两者各自保留。工厂面板采用批准的十二张卡。

官方 Blender 5.3.0（`02f0899d78e3`）使用 stock OCIO、sRGB 设备、AgX、Look None、曝光 0、Gamma 1。校准脚本在非负线性 Rec.709 中求解，通过 Blender 的 16 位 AgX 导出，最小化目标和实渲的 RGB 平方误差。由 Blender 转换到当前场景工作空间，用户场景保留其显示变换、曝光和 Look。预设用 −90°、位置 0.5、宽度 1.0，把三处色标映射到相机画框顶端、中线和底端。下表的实渲色标来自在 Blender 中直接求值的校准色图。160 × 129 的工厂图在首行和末行像素中心求值，各与理论边沿相差半个像素，明暗变化快的预设会因此出现少量 RGB 差异。横向各行逐像素一致，缩略图只有渐变。

| 卡片 | 视频目标，上 / 中 / 下 | Blender AgX 色标，上 / 中 / 下 |
|---|---|---|
| 蓝调时刻 | 121A33 / 004AFD / BDCDD9 | 121A33 / 1055D0 / BDCDD9 |
| 淡紫雾 | E6E8E4 / D3D7D9 / A5A5C3 | E6E8E4 / D3D7D9 / A5A5C3 |
| 日光房 | E7E2BF / E6C992 / DC9944 | E7E2BF / E6C992 / D5944B |
| 摄影棚灰 | 595456 / A8A79B / BEC1B5 | 595456 / A8A79B / BEC1B5 |
| 纸白 | E9EBE6 / E1E3E0 / D3DAD0 | E9EBE6 / E1E3E0 / D3DAD0 |
| 板岩 | 262735 / 8091A0 / 8B9CAD | 262735 / 8091A0 / 8B9CAD |
| 深海 | 1D1B29 / 012CC4 / 9CBFE3 | 1D1B29 / 0643B9 / 9CBFE3 |
| 蜜桃 | E1CEA9 / E2BF96 / E2B488 | E1CEA9 / E2BF96 / E2B488 |
| 鼠尾草 | DAE2DA / BACBB3 / A7BC9B | DAE2DA / BACBB3 / A7BC9B |
| 藏红花 | EEB800 / EBA800 / E89500 | C08B29 / C18B29 / C0791A |
| 柔粉 | E0DDD8 / D5CECA / CEADB2 | E0DDD8 / D5CECA / CEADB2 |
| 冰雾 | DBE2DC / CDDBD7 / A9C9D4 | DBE2DC / CDDBD7 / A9C9D4 |

36 个点中 30 个精确到 8 位 RGB。蓝调时刻中间、深海中间、日光房末端和藏红花三点在当前 AgX、非负源色约束下得到近似值。六点拟合均触到源色的零分量边界，最大单通道偏差 46。蓝调时刻和深海的中间色分别为 `#1055D0` 与 `#0643B9`。保留这些偏差和用户自己的 OCIO 设置。参考视频及原始截图未打包。

复现可运行官方 Blender 的 `-b --factory-startup --python-exit-code 1 -P tools/calibrate_presets.py -- ../fit`，输出本次拟合数据和逐点误差。发布卡图通过 `tools/acceptance.py` 的 `thumbnails` 模式渲染。
