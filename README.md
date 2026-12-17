# Backdrop 1.3.1 for Blender 5.3

在 Blender 的相机视图里给产品做背景渐变。新场景用一套 **Ramp** 控件；默认保留原有的 World 布光和反射。

## 安装与使用

1. 在 Blender 5.3 的 **Preferences → Get Extensions → Install from Disk** 选择发行 ZIP，并启用 Backdrop。
2. 在 3D 视图按 **N → Backdrop**，点击 **Enable Backdrop → Camera Preview**。
3. 点 **Ramp Presets** 下方缩略图的名称应用预设。调整 **Start / Middle Stop / End / Angle / Position / Width**；关闭 Middle Stop 时会保留中间颜色的原值。
4. 有改动时，**Save Preset As** 可另存到当前场景。在 **Ramp Presets** 里切换，**Restore Preset** 恢复当前选中的预设，不会关闭 Backdrop 或改变光照开关。
5. **Effect Object** 默认关闭。开启后，同一个 Ramp 也会用于 World 光照和反射。Paper White 会保留明亮的背景，用较柔和的 World 光照来保留物体细节。旧场景保留原来的 Paper White，重新点击预设名称即可应用新版。关闭该开关可恢复原 World；**Disable Backdrop** 可撤下 Backdrop 并恢复原场景设置。

如果透明胶片、合成或 Backdrop 效果被关掉，点 **Restore Background** 恢复预览和渲染。此操作不会改动 World 或其他合成效果。

**Ramp Presets** 同时包含内建和当前场景保存的预设。默认大图网格可翻页；在 **Preferences → Add-ons → Backdrop → Preset Browser** 选 **List** 可滚动浏览。自定义预设可用垃圾桶删除，内建预设不可删除。**Ramp Settings** 标题里的 `[*]` 表示已偏离选中的预设。

启用时，Backdrop 增加一个独立的原生 Scene Effect，并开启透明胶片。在已有合成的场景里，**After Existing Effects** 以原合成的 RGBA 输出为前景。若上游输出不透明，可改用 **Independent Backdrop Output** 暂时旁路前面的效果。已有节点组与共享数据均由 Blender 保留，禁用 Backdrop 时恢复原有工作流。使用背景平面或不透明的预合成时，先提供实际的透明产品前景。若活动视频序列覆盖相机输出，请从相机场景渲染。

渐变按相机幅面与像素宽高比求值。0° 向右，90° 向上。位置是过渡中心，宽度是渐变轴投影跨度的比例。十二个工厂预设默认以 −90°、位置 0.5、宽度 1.0 覆盖整个相机画框。最终渲染按实际输出像素求值，相机预览由 Blender 在当前视口像素上求值。组件共用 Scene Effect 节点、参数和颜色管理。预设缩略图固定用 AgX / sRGB 制作，场景使用自己的视图设置。内置色标记录线性 Rec.709，并由 Blender 的 OCIO 配置转换到工作空间。自定义端点记录本场景的线性工作色值。

### 渐变照明

勾选后，当前场景暂时换用专属 World，场景中的灯具继续工作。取消勾选、切换到 **Light Field** 或点击 **Disable Backdrop** 都会恢复原 World（旧版面板仍显示 **Disable and Restore**）。切回 **Gradient** 时沿用此前的勾选状态。保存重开会保留该设置和原 World 引用。旧文件若启用了 Backdrop 的 HDRI 覆盖，打开时会恢复原 World，保留原有图像，渐变照明默认关闭。

相机背景仍由合成器按画框坐标生成。World 使用相机坐标系中的单位射线方向，把它投影到角度指定的轴上。0° 从左到右，90° 从下到上。投影范围 −1 到 1 对应渐变范围 0 到 1，再按位置和宽度调整。旋转相机时照明方向随之旋转，画幅、焦距与相机平移不会改变环境分布。World 在场景线性空间内按两色或三色插值，保留大于 1 的亮度。工厂预设的 AgX 显示补偿只用于画框背景。物体反射取决于表面法线和材质，玻璃折射也按真实光路求值。

## 已有 Light Field 场景

以前保存的 Light Field 场景仍按原模式打开。新 Ramp 界面不显示 Light Field 控件，不会删除已有场景的数据。可在旧场景的 **Backdrop → Light Field** 设置底色和亮度。用 **Local** 加入局部源，用 **Ramp** 加入有方向的单向线性过渡，选中列表项后可以删除。只有底色时，画框为纯色。

点击 **Edit in Camera Frame** 启动渲染相机预览和画框手柄。拖中心移动，拖边或角分别改变宽高，拖外侧手柄旋转。方向源箭头指向权重增大的方向，两侧手柄控制过渡宽度。按 **Esc** 可取消当前拖动，再按一次关闭画框工具。侧栏也可直接编辑所有参数。中心坐标从画框左下角起算，宽高用画框短边作单位。改变横竖画幅时，等宽高的椭圆仍为圆。

合成在场景线性 RGB 中求值。所有源的权重相同时对源色取等量混合。低于一的权重总和让底色补足覆盖度，高于一时将局部源权重归一化。亮度只缩放该源的 RGB。光场随 .blend 保存，切回 **Gradient** 可继续使用原来的渐变和预设。

新建局部源默认使用 **Soft Wash**。画框手柄标示源形状与尺寸，灯光从源中心向外连续衰减，柔边可扩展到手柄之外。旧文件里已保存的 Outer Feather、Gaussian 等原有边缘效果原样保留。圆度为 1 时源的轮廓为真正的椭圆，亮度分别控制。已有光场源沿用保存的边缘方式。

离屏验证可用 Blender 5.3 运行 `blender -b --factory-startup --python-exit-code 1 -P tools/check_light_field.py -- /path/to/output`，在输出目录查看纯色、双源、多源及换序、换画幅和重开的线性 EXR。

在 **Light Field** 的色源列表右侧，用上下箭头移动当前选中的 Local 或 Ramp。排序只改变列表和画框编号，不改变颜色混合。新建 Local 色源只用 **Soft Wash**；老场景保留原有边缘效果，不需要迁移。

## 验证与构建

- [产品规格](docs/idea-spec.md)
- [1.1 全画框显示曲线、色域与 GUI 实测](docs/display-curves.md)
- [离屏验证记录及 ARK-PC 交互验收](docs/acceptance.md)
- [视频采样、AgX 对色与实渲结果](docs/preset-calibration.md)
- [相机画框 UV、缩放和平移验证](docs/camera-frame.md)

从仓库根目录运行官方 Blender 5.3.0 的扩展工具。

```bash
blender -b --command extension build --source-dir extension
blender -b --command extension validate backdrop-1.3.1.zip
```

扩展源代码采用 GPL-3.0-or-later。

### Mac 测试发行

在 Mac 的开发目录检出仓库，提交想试的插件改动后，先保存并退出 Blender。用一条命令构建、验证并安装该提交的 ZIP：

```bash
python3 tools/mac_preview_release.py
```

要同步 GitHub 测试包，先把该提交推到仓库，再运行：

```bash
python3 tools/mac_preview_release.py --publish
```

脚本只更新 GitHub 的公开 `backdrop-mac-preview` 预发行，不碰正式版。发布包只来自该提交中被 Git 跟踪的 `extension/`，不包含本地工程。只发布、不安装时可用 `--publish-only`。新 ZIP 按提交命名；会先重新下载并核对 SHA-256，再标为当前测试版并安装。历史 ZIP 保留供回退。若装了多个 Blender，可以加 `--blender /path/to/Blender.app`。脚本不会自行退出、重启或升级 Blender；安装后重新打开即可。只想验证流程、不动日常 Blender 设置时，用 `--isolated`。
