# Backdrop for Blender 1.1

在 Blender 相机侧栏为产品添加程序化渐变。十二张纯渐变卡点图即应用，也可以保存、改名和删除当前场景的自定义预设。仅背景模式保留产品的 World 布光与反射。背景 + HDRI 可以独立选择、旋转和调节环境贴图。

## 安装与使用

1. 在 Blender 5.3.0 的 **Preferences → Get Extensions → Install from Disk** 选择发行 ZIP。开启 Backdrop。
2. 打开 **Backdrop Studio.blend**，或在产品场景中进入相机视图，按 **N** 选 **Backdrop**。新场景点击 **Enable Backdrop**。点击 **Open Rendered Camera Preview** 进入实时合成。
3. 直接点击渐变图应用预设。当前参数与工厂预设一致时会选中对应卡片，手动调离后清除选中。可以编辑两端颜色、中间色、角度、位置与过渡宽度。展开 **Custom Presets**，用 **Save As** 把当前渐变保存到这个场景，**Apply**、铅笔和垃圾桶分别应用、改名和删除。常规 Blender 撤销和重做可用于控制与操作。
4. 需要改变环境高光或照明时选 **Background + HDRI**。演示场景内有两张已打包的 HDRI，可以用图像选择器切换。也可载入本地 .hdr 或 .exr；要随 .blend 携带外部贴图，可在 Blender 里打包资源。
5. 在 **Output Properties** 设置实际分辨率和百分比。用 **Disable and Restore** 恢复原来的输出与 World。

启用时，Backdrop 增加一个独立的原生 Scene Effect，并开启透明胶片。在已有合成的场景里，**After Existing Effects** 以原合成的 RGBA 输出为前景。若上游输出不透明，可改用 **Independent Backdrop Output** 暂时旁路前面的效果。已有节点组与共享数据均由 Blender 保留，禁用 Backdrop 时恢复原有工作流。使用背景平面或不透明的预合成时，先提供实际的透明产品前景。若活动视频序列覆盖相机输出，请从相机场景渲染。

渐变按相机幅面与像素宽高比求值。0° 向右，90° 向上。位置是过渡中心，宽度是渐变轴投影跨度的比例。十二个工厂预设默认以 −90°、位置 0.5、宽度 1.0 覆盖整个相机画框。最终渲染按实际输出像素求值，相机预览由 Blender 在当前视口像素上求值。组件共用 Scene Effect 节点、参数和颜色管理。预设缩略图固定用 AgX / sRGB 制作，场景使用自己的视图设置。内置色标记录线性 Rec.709，并由 Blender 的 OCIO 配置转换到工作空间。自定义端点记录本场景的线性工作色值。

HDRI 模式会暂时换用当前场景专用的 World，可能改变照明与反射。实体灯和原有 World 数据保留。屏幕渐变不会出现在实际的玻璃折射光路里；需要该效果时请在场景中布置真实背景。

## Light Field 原型

在 **Backdrop → Background Only → Light Field** 设置底色和亮度。用 **Local** 加入局部源，用 **Ramp** 加入有方向的单向线性过渡，选中列表项后可以删除。只有底色时，画框为纯色。

点击 **Edit in Camera Frame** 启动渲染相机预览和画框手柄。拖中心移动，拖边或角分别改变宽高，拖外侧手柄旋转。方向源箭头指向权重增大的方向，两侧手柄控制过渡宽度。按 **Esc** 可取消当前拖动，再按一次关闭画框工具。侧栏也可直接编辑所有参数。中心坐标从画框左下角起算，宽高用画框短边作单位。改变横竖画幅时，等宽高的椭圆仍为圆。

合成在场景线性 RGB 中求值。所有源的权重相同时对源色取等量混合。低于一的权重总和让底色补足覆盖度，高于一时将局部源权重归一化。亮度只缩放该源的 RGB。光场随 .blend 保存，切回 **Gradient** 可继续使用原来的渐变和预设。

新建局部源默认使用 **Soft Wash**。画框手柄标示源形状与尺寸，灯光从源中心向外连续衰减，柔边可扩展到手柄之外。想让内核完整铺满源的轮廓，可选 **Outer Feather**。**Gaussian** 用实体遮罩和原生模糊作为试验对照。圆度为 1 时源的轮廓为真正的椭圆，亮度分别控制。已有光场源沿用保存的边缘方式。

离屏验证可用 Blender 5.3 运行 `blender -b --factory-startup --python-exit-code 1 -P tools/check_light_field.py -- /path/to/output`，在输出目录查看纯色、双源、多源及换序、换画幅和重开的线性 EXR。

## 验证与构建

- [产品规格](docs/idea-spec.md)
- [1.1 全画框显示曲线、色域与 GUI 实测](docs/display-curves.md)
- [离屏验证记录及 ARK-PC 交互验收](docs/acceptance.md)
- [视频采样、AgX 对色与实渲结果](docs/preset-calibration.md)
- [相机画框 UV、缩放和平移验证](docs/camera-frame.md)

从仓库根目录运行官方 Blender 5.3.0 的扩展工具。

```bash
blender -b --command extension build --source-dir extension
blender -b --command extension validate backdrop-1.1.0.zip
```

扩展源代码采用 GPL-3.0-or-later。
