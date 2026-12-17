"""Run in Blender with -b --factory-startup --python-exit-code 1 -P this_file.

Optional exact scene reproduction: append -- /path/to/copied-scene.blend.
"""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from acceptance import exr
from check_background_first import Layout
from studio import extension, render, set_size, studio


def capture(scene, directory, label):
    path = directory / (label + ".exr")
    render(scene, path)
    return exr(path)


def sample(image):
    # Sample far from the hero object; a real backdrop should vary here.
    height, width = image.shape[:2]
    return np.array([image[height // 10, width // 10, :3],
                     image[height * 9 // 10, width // 10, :3]])


def check_render(scene, directory):
    assert scene.backdrop.enabled
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 6
    scene.cycles.use_denoising = False
    scene.render.compositor_device = "CPU"
    scale = min(1, 240 / max(scene.render.resolution_x, scene.render.resolution_y))
    set_size(scene, max(72, round(scene.render.resolution_x * scale)),
             max(72, round(scene.render.resolution_y * scale)))
    scene.backdrop.affect_object_lighting = False
    world = scene.world
    preset = scene.backdrop.curve_key
    scene.render.film_transparent = False
    effect = extension.compositor.effect_for(scene)
    assert effect is not None and not extension.background_output_ready(scene, effect)
    if scene.backdrop.unified_ramp:
        check_panel(scene, ready=False)
    before = sample(capture(scene, directory, "opaque-film"))
    assert bpy.ops.backdrop.repair_output() == {"FINISHED"}
    assert extension.background_output_ready(scene, effect)
    if scene.backdrop.unified_ramp:
        check_panel(scene, ready=True)
    assert scene.world == world and not scene.backdrop.affect_object_lighting
    assert scene.backdrop.curve_key == preset
    after = sample(capture(scene, directory, "restored-background"))
    assert np.max(np.abs(after - before)) > 0.02, (before, after)
    assert np.max(np.abs(after[0] - after[1])) > 0.02, after
    print(f"PASS {preset}: opaque={before.tolist()}, restored={after.tolist()}", flush=True)


def check_panel(scene, *, ready):
    rows = []
    panel = extension.BACKDROP_PT_Camera
    owner = SimpleNamespace(layout=Layout(rows), draw_gradient=panel.draw_gradient, draw_ramp=panel.draw_ramp)
    context = SimpleNamespace(
        scene=scene, area=SimpleNamespace(as_pointer=lambda: 0), region=SimpleNamespace(width=260),
        preferences=SimpleNamespace(system=SimpleNamespace(ui_scale=1)), window_manager=bpy.context.window_manager,
        space_data=SimpleNamespace(
            camera=scene.camera, region_3d=SimpleNamespace(view_perspective="CAMERA"),
            shading=SimpleNamespace(type="RENDERED", use_compositor="CAMERA",
                                    use_scene_world_render=True, use_scene_lights_render=True),
        ),
    )
    panel.draw(owner, context)
    camera = next(row for row in rows if row[:2] == ("operator", "backdrop.camera_preview"))
    assert (camera[4]["icon"] == "CHECKMARK") == ready
    assert any(row[:2] == ("operator", "backdrop.repair_output") for row in rows) != ready


def check_flags_and_disable(scene):
    world = scene.world
    original_film = scene.backdrop.original_film
    original_comp = scene.backdrop.original_compositing
    other = scene.compositor_effects.new("Unrelated")
    other.enable_for_preview = False
    other.enable_for_render = False
    own = extension.compositor.effect_for(scene)
    own.enable_for_preview = False
    own.enable_for_render = False
    scene.render.use_compositing = False
    assert bpy.ops.backdrop.repair_output() == {"FINISHED"}
    assert extension.background_output_ready(scene, own) and scene.world == world
    assert not other.enable_for_preview and not other.enable_for_render
    scene.compositor_effects.remove(own)
    assert extension.compositor.effect_for(scene) is None
    assert bpy.ops.backdrop.repair_output() == {"FINISHED"}
    assert extension.background_output_ready(scene, extension.compositor.effect_for(scene))
    assert len(scene.compositor_effects) == 2 and scene.world == world
    assert bpy.ops.backdrop.disable() == {"FINISHED"}
    assert scene.world == world
    assert scene.render.film_transparent == original_film
    assert scene.render.use_compositing == original_comp
    assert list(scene.compositor_effects) == [other]
    print("PASS repairing existing flags and missing effect, preserving other effects and original state", flush=True)


if __name__ == "__main__":
    extension.register()
    with TemporaryDirectory(prefix="backdrop-output-render-") as tmp:
        directory = Path(tmp)
        if "--" in sys.argv and sys.argv[sys.argv.index("--") + 1:]:
            path = sys.argv[sys.argv.index("--") + 1]
            assert bpy.ops.wm.open_mainfile(filepath=path, load_ui=False, use_scripts=False) == {"FINISHED"}
            check_render(bpy.context.scene, directory)
        else:
            scene = studio()
            assert bpy.ops.backdrop.enable() == {"FINISHED"}
            assert bpy.ops.backdrop.apply_factory(key="blue") == {"FINISHED"}
            check_render(scene, directory)
            check_flags_and_disable(scene)
