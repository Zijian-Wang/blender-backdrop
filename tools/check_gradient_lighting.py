"""Blender -b --factory-startup --python-exit-code 1 -P tools/check_gradient_lighting.py -- OUTPUT."""

import math
from pathlib import Path
import sys

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from acceptance import exr
from studio import extension, material, render, set_size


def check(scene, out):
    out.mkdir(parents=True, exist_ok=True)
    scene.render.engine = "CYCLES"
    scene.render.compositor_device = "CPU"
    scene.cycles.samples = 8
    scene.cycles.use_denoising = False
    set_size(scene, 65, 65)
    scene.camera.location = (0, 0, 4)
    scene.camera.rotation_euler = (0, 0, 0)
    for obj in scene.objects:
        if obj.type != "CAMERA":
            obj.hide_render = True
    bpy.ops.mesh.primitive_uv_sphere_add(segments=128, ring_count=64)
    bpy.ops.object.shade_smooth()
    bpy.context.object.data.materials.append(material("Mirror", (1, 1, 1), 0, 1))

    def capture(name):
        path = out / f"{name}.exr"
        render(scene, path)
        return exr(path)[:, :, :3]

    original = scene.world
    assert bpy.ops.backdrop.enable() == {"FINISHED"}
    settings = scene.backdrop
    assert scene.world == original and not settings.affect_object_lighting
    settings.angle = 0
    settings.start, settings.middle, settings.end = (1, 0, 0), (0, 2, 0), (0, 0, 1)
    settings.use_middle = True
    before = capture("original")
    settings.affect_object_lighting = True
    lit = capture("lit")
    np.testing.assert_allclose(lit[0], before[0], atol=2e-6)
    # These are fully opaque mirror pixels. Check all three stops including
    # an HDR middle, and distinguish camera alignment from a fixed world axis.
    scene.camera.rotation_euler.z = math.pi / 2
    for name, image in (("lit", lit), ("rolled", capture("rolled"))):
        left, center, right = image[32, [18, 32, 46]]
        print(name, left, center, right, flush=True)
        assert left[0] > 0.9 and center[1] > 1.8 and right[2] > 0.9
    settings.use_middle = False
    two_stops = capture("two-stops")
    assert tuple(settings.middle) == (0, 2, 0)
    np.testing.assert_allclose(two_stops[32, 32], (0.5, 0, 0.5), atol=0.05)
    settings.use_middle = True
    settings.angle = math.pi / 2
    vertical = capture("vertical")
    assert vertical[18, 32, 0] > 0.9 and vertical[46, 32, 2] > 0.9 and vertical[32, 32, 1] > 1.8
    settings.position = 0.75
    settings.width = 0.25
    assert capture("shifted")[32, 32, 0] > 0.95

    settings.background_style = "LIGHT_FIELD"
    assert scene.world == original
    settings.background_style = "GRADIENT"
    assert scene.world == settings.gradient_world and settings.original_world == original
    settings.affect_object_lighting = False
    assert scene.world == original
    settings.affect_object_lighting = True
    replacement = bpy.data.worlds.new("User replacement")
    scene.world = replacement
    settings.affect_object_lighting = False
    assert scene.world == replacement
    scene.world = None
    settings.affect_object_lighting = True
    assert scene.world is not None
    assert bpy.ops.backdrop.disable() == {"FINISHED"}
    assert scene.world is None
    print("PASS camera-aligned gradient lighting, middle stop, Light Field and World restoration")


def check_legacy(scene, out):
    # Reproduce the persisted World pointers from the old HDRI workflow.
    assert bpy.ops.backdrop.enable() == {"FINISHED"}
    settings = scene.backdrop
    settings.affect_object_lighting = False
    settings.original_world = bpy.data.worlds.new("Original lighting")
    settings.hdri_world = bpy.data.worlds.new("Legacy override")
    scene.world = settings.hdri_world
    path = out / "legacy.blend"
    assert bpy.ops.wm.save_as_mainfile(filepath=str(path)) == {"FINISHED"}
    assert bpy.ops.wm.open_mainfile(filepath=str(path)) == {"FINISHED"}
    scene = bpy.context.scene
    assert scene.world.name == "Original lighting"
    assert scene.backdrop.hdri_world is None and not scene.backdrop.affect_object_lighting
    scene.backdrop.affect_object_lighting = True
    assert bpy.ops.backdrop.disable() == {"FINISHED"}
    assert scene.world.name == "Original lighting"
    print("PASS legacy World restoration on open and after disabling")


if __name__ == "__main__":
    if not hasattr(bpy.types.Scene, "backdrop"):
        extension.register()
    output = Path(sys.argv[-1]).resolve()
    check(bpy.context.scene, output)
    check_legacy(bpy.context.scene, output)
