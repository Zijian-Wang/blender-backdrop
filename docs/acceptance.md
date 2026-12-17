# Backdrop 1.0 验收

1.1 的最新实测包括两引擎、2K / 4K / 8K、真实相机 GUI 及十二条显示曲线，请见[新版验证记录](display-curves.md)。

## 当前渐变照明验收

在 Blender 5.3.0 上，`tools/check_gradient_lighting.py` 用 65 × 65 镜面球检查三色反射、禁用中间色、旋转相机、角度、位置与宽度、Light Field 切换及空 World 恢复。以下命令使用本地源码。测试已安装的扩展时可增加 `--addons bl_ext.user_default.backdrop`。

```bash
blender -b --factory-startup --python-exit-code 1 -P tools/check_gradient_lighting.py -- ../evidence/lighting
```

下方的 `cycles` 和 `eevee` 脚本现比较默认背景、同色渐变照明和切换照明预设。用全透明区验证背景稳定，用不透明的银扣和瓶身验证真实照明变化。旧版 HDRI 数据仅供历史对照。

## 1.0 云端实测

官方 Linux Blender 5.3.0，构建 `02f0899d78e3`。先校验官方发行包 SHA-256，再用 Cycles CPU 渲染原厂启动场景。扩展验收使用同一版本和固定视角的银扣与哑光瓶。EEVEE 离屏测试使用 Mesa 软件 OpenGL。图像比较在同一引擎内进行。

| 项目 | 实测结果 |
|---|---|
| 仅背景，Cycles | 1280 × 960。292,398 个不透明产品像素逐值相同。8,444 个半透明边缘像素符合线性预乘 Alpha Over。 |
| 仅背景，EEVEE | 640 × 480。71,407 个不透明产品像素逐值相同。5,902 个半透明边缘像素符合线性预乘 Alpha Over。 |
| 背景 + HDRI | 两个引擎都验证了打开 HDRI、选择不同贴图、旋转、强度。银扣与哑光瓶的像素分别测得变化，全透明背景区域的渐变保持相同。 |
| 恢复 | 两个引擎都恢复了仅背景和启用前的原输出。另测了不透明合成链的保留、独立输出和精确恢复。 |
| 分辨率与角度 | Cycles 在 100% 输出 2048 × 1152、2160 × 3840、8192 × 4608 的 16 位 RGBA PNG。三个文件的水平与竖直等距采样在 8 位显示值上完全一致。另以 2:1 非方形像素验证栅格 X/Y 斜率比为 2.000034。 |
| 色彩 | 十二张内置缩略图是无产品的 Blender AgX 原生合成渲染。Ice Mist 同设置重渲 RGB 完全一致。视频目标、实渲结果及偏差见 [对色记录](preset-calibration.md)。 |
| 相机画框 | 工厂默认全画幅。实际 Cycles 相机预览在横竖画幅、缩放和平移前后与原生渲染对齐。五个 UV 位置最大单通道差 1 个 8 位码值。手动缩短宽度仍按控件意图保留停色。详见 [相机画框验证](camera-frame.md)。 |
| 预设与状态 | 自定义保存、改名、应用、删除；原生撤销及重做；保存重开后保留预设和打包 HDRI；复制场景独立编辑、独立恢复，用户 World 和共享合成节点组保留。 |

三组样片按「仅背景换色」「同渐变切换 HDRI」「同渐变旋转／强度／贴图」排列。比较使用线性 EXR、各组 PNG 和验收日志。完整 2K / 4K / 8K PNG 保留实际输出分辨率。云端离屏文件可以审核画面和像素，Windows 视口的速度、画面及前景缓存状态仍需下列实测。2K / 4K / 8K 完整矩阵由 Cycles 验证，EEVEE 的离屏证据覆盖固定场景 640 × 480。EEVEE 的环境光和反射表现受该场景的光线追踪与探针设置影响。

## ARK-PC 的 Windows GPU 验收

云端无可用交互 GPU。以下项目均未测，包括预设点击和参数拖动的中位数/P95、相机画面与 PNG 的并排观察，以及两引擎的视口前景复用。每项用演示文件的副本复测。

1. 安装官方 Blender 5.3.0 与扩展 ZIP。记录 Blender 构建、Windows 版本、GPU/驱动、引擎、GPU 后端、显示刷新率、实际相机矩形像素、输出尺寸、渲染设备和采样。以 2048 × 1536、100%、1:1 像素开始，关闭 Render Region、叠加层和录屏滤镜。Cycles 把 Viewport Pixel Size 设为 **1×**。若使用 GPU 合成，可为颜色比对选 **Full** 精度。确认 AgX、sRGB、Look None、Exposure 0、Gamma 1。
2. 打开 **Backdrop Studio.blend**，再按 **Open Rendered Camera Preview**。等待产品收敛。对 Cool Mist、Saffron 和 Deep Sea 各录制一次从面板到相机画面再到 F12 PNG 的对照。按画幅归一坐标对齐至少五处空白区域，比较颜色和方向；另观察银扣边缘、瓶盖与标签。把截图、原 PNG、显示色彩及可见差异一并保存。若使用 EEVEE，分别记录启用的探针和光追设置。
3. 用带输入事件标记的 120 fps 或以上录屏。每引擎至少记录 30 次预设点击和 30 次角度、位置、宽度拖动。固定相机、缩放和取样点。每次从点击或第一个产生变化的鼠标移动帧开始，至相机中两个背景观察区域之一首次变化为止。以帧差除以录屏帧率，记录单次毫秒值、帧量化间隔、中位数及最近秩 P95（升序第 `ceil(0.95 × n)` 项）。输出 4K、8K 时重复并记录实际视口像素；缩放窗口会改变预览面积。
4. 分开录制「仅背景调节」和阳性对照「勾选渐变照明后调整角度／移动产品」。Cycles 先等视口样本达到上限。保存样本叠加和调试日志并根据录屏时间定位两个区间，核对仅背景段是否有场景同步、内核采样或样本计数重置，阳性对照应出现相应活动。若日志不包含可观测的视口提交，用兼容后端的 GPU 帧捕获检查待机、仅背景更新、阳性对照三类帧是否有前景绘制/采样调用；记下图形后端及相关事件，再判定是否复用前景。只看离屏渲染操作或后台秒数无法核对此项。
5. 在同一测试副本上用 Ctrl+Z 和 Ctrl+Shift+Z 核对预设、颜色拖动和恢复。切换渐变照明，保存重开。确认取消勾选后原 World 恢复，并用复制场景独立调整角度和渐变色。

可从 PowerShell 记录日志，预设和拖动的录屏需同时保留。

```powershell
& $Blender --debug-cycles --log "render,cycles,draw" --log-level 3 --log-file "$PWD\backdrop-ark.log" "$PWD\Backdrop Studio.blend"
```

## 离屏复现

从仓库根目录运行。最后一个参数是保存对应输出的文件夹。

```bash
blender -b --factory-startup -t 6 --python-exit-code 1 -P tools/acceptance.py -- cycles ../evidence/cycles
blender -b --factory-startup -t 6 --python-exit-code 1 -P tools/acceptance.py -- sizes ../evidence/sizes
blender -b --factory-startup -t 6 --python-exit-code 1 -P tools/acceptance.py -- state ../evidence/state
blender -b --factory-startup -t 6 --python-exit-code 1 -P tools/acceptance.py -- undo ../evidence/undo
blender -b --factory-startup -t 6 --python-exit-code 1 -P tools/acceptance.py -- thumbnails ../evidence/thumbnails
LIBGL_ALWAYS_SOFTWARE=1 EGL_PLATFORM=surfaceless MESA_GL_VERSION_OVERRIDE=4.5 blender -b --gpu-backend opengl --factory-startup -t 4 --python-exit-code 1 -P tools/acceptance.py -- eevee ../evidence/eevee
python tools/check_pngs.py ../evidence
```

生成演示文件时创建输出目录后运行 `blender -b --factory-startup --python-exit-code 1 -P tools/studio.py -- ../dist`。演示文件默认保留场景原有 World。PNG 检查脚本使用 Pillow。
