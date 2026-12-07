"""Check a v1 .blend against its v1 PNG, then upgrade through the installed UI operator."""
from pathlib import Path
import sys

import bpy
import numpy as np
from bl_ext.user_default import backdrop


def pixels(path):
    image = bpy.data.images.load(str(path), check_existing=False)
    image.colorspace_settings.name = "Non-Color"
    values = np.empty(len(image.pixels), dtype=np.float32)
    image.pixels.foreach_get(values)
    bpy.data.images.remove(image)
    return values


def save_frame(scene, path):
    scene.render.filepath = str(path)
    bpy.ops.render.render(write_still=True)
    return pixels(path)


legacy, baseline, custom, target = [Path(p).resolve() for p in sys.argv[-4:]]
target.mkdir(parents=True, exist_ok=True)
bpy.ops.wm.open_mainfile(filepath=str(legacy))
scene = bpy.context.scene
settings = scene.backdrop
assert settings.curve_key == "" and backdrop.compositor.effect_for(
    scene).node_group.get(backdrop.compositor.TAG) == 1
original = save_frame(scene, target / "legacy-open.png")
assert np.array_equal(original, pixels(baseline))
print("PASS legacy opened with identical v1 PNG pixels", flush=True)
assert bpy.ops.backdrop.apply_factory(key="blue") == {"FINISHED"}
assert settings.curve_key == "blue" and settings.factory_index == 0
new = save_frame(scene, target / "upgraded.png")
assert not np.array_equal(original, new)
settings.position = .62
assert bpy.ops.backdrop.custom_preset(action="SAVE", preset_name="Shifted curve") == {"FINISHED"}
adjusted = save_frame(scene, target / "shifted.png")
bpy.ops.backdrop.apply_factory(key="studio")
bpy.ops.backdrop.custom_preset(action="APPLY")
assert np.array_equal(adjusted, save_frame(scene, target / "restored-custom.png"))
assert bpy.ops.wm.save_as_mainfile(filepath=str(target / "shifted.blend"), compress=True) == {"FINISHED"}
bpy.ops.wm.open_mainfile(filepath=str(target / "shifted.blend"))
assert np.array_equal(adjusted, save_frame(bpy.context.scene, target / "reopened-custom.png"))
print("PASS native v2 applied, custom curve recovered pixel-exact through another preset and save/reopen", flush=True)
bpy.ops.wm.open_mainfile(filepath=str(custom))
settings = bpy.context.scene.backdrop
assert not settings.curve_key and len(settings.saved_presets) and not settings.saved_presets[0].curve_key
old = settings.saved_presets[0]
expected = {f: tuple(getattr(old, f)) for f in ("start", "middle", "end")}
assert bpy.ops.backdrop.custom_preset(action="APPLY") == {"FINISHED"}
assert all(expected[f] == tuple(getattr(settings, f)) for f in expected)
assert settings.width == old.width and settings.position == old.position
print("PASS original custom scene-linear controls recovered unchanged", old.name, flush=True)
