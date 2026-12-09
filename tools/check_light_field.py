"""Run in Blender: -b --factory-startup --python-exit-code 1 -P tools/check_light_field.py -- OUTPUT."""

import math
from pathlib import Path
import sys

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from acceptance import exr
from studio import extension, render, set_size, studio


def add(scene, kind, **properties):
    assert bpy.ops.backdrop.light_source(action=kind) == {"FINISHED"}
    source = scene.backdrop.light_sources[-1]
    if kind == "LOCAL":
        source.edge_profile = "LEGACY"
    for name, value in properties.items():
        setattr(source, name, value)


def capture(scene, path):
    render(scene, path)
    pixels = exr(path)
    assert np.all(pixels[:, :, 3] == 1)
    return pixels[:, :, :3]


def expected(scene):
    settings = scene.backdrop
    width, height = scene.render.resolution_x, scene.render.resolution_y
    frame_x, frame_y = extension.light_field.frame_extent(scene)
    u = (np.arange(width, dtype=np.float64) + .5) / width
    v = (np.arange(height, dtype=np.float64) + .5)[:, None] / height
    total = np.zeros((height, width))
    colors = np.zeros((height, width, 3))
    for source in settings.light_sources:
        x, y = (u - source.center[0]) * frame_x, (v - source.center[1]) * frame_y
        c, s = math.cos(source.angle), math.sin(source.angle)
        projection = x * c + y * s
        if source.kind == "RAMP":
            weight = np.clip(0.5 + projection / source.size[0], 0, 1)
        else:
            px = 2 * projection / source.size[0]
            py = 2 * (-x * s + y * c) / source.size[1]
            rectangle = np.maximum(np.abs(px), np.abs(py))
            ellipse = np.hypot(px, py)
            distance = (1 - source.shape) * rectangle + source.shape * ellipse
            t = np.clip((1 - distance) / max(1e-6, source.softness), 0, 1)
            weight = t * t * (3 - 2 * t)
        total += weight
        colors += weight[:, :, None] * np.array(source.color) * source.brightness
    base = np.array(settings.base_color) * settings.base_brightness
    return colors / np.maximum(1, total)[:, :, None] + base * np.maximum(0, 1 - total[:, :, None])


def close(actual, reference, label):
    err = np.max(np.abs(actual - reference))
    print(f"LIGHT FIELD {label}: max linear RGB error {err:.8f}", flush=True)
    assert err < 2e-5, (label, err)


def main(out):
    out.mkdir(parents=True, exist_ok=True)
    extension.register()
    scene = studio()
    scene.cycles.samples = 1
    scene.render.compositor_device = "CPU"
    set_size(scene, 161, 101)
    for obj in scene.objects:
        if obj.type in {"MESH", "FONT"}:
            obj.hide_render = True
    assert bpy.ops.backdrop.enable() == {"FINISHED"}
    assert bpy.ops.backdrop.apply_factory(key="slate") == {"FINISHED"}
    gradient = capture(scene, out / "gradient-before.exr")
    settings = scene.backdrop
    settings.background_style = "LIGHT_FIELD"
    settings.base_color = (.03, .05, .09)
    base = capture(scene, out / "base.exr")
    close(base, expected(scene), "pure base")
    add(scene, "LOCAL", size=(.75, .75), shape=1, softness=1, color=(1, 0, 0))
    dual = capture(scene, out / "dual.exr")
    close(dual, expected(scene), "base plus circular source")
    center = (50, 80)
    assert np.allclose(dual[50 + 25, 80], dual[50, 80 + 25], atol=2e-6)
    assert np.allclose(dual[0, 0], base[0, 0], atol=2e-6)

    set_size(scene, 101, 161)
    round_portrait = capture(scene, out / "circle-portrait.exr")
    close(round_portrait, expected(scene), "circle at portrait aspect")
    assert np.allclose(round_portrait[80 + 25, 50], round_portrait[80, 50 + 25], atol=2e-6)
    set_size(scene, 161, 101)

    add(scene, "LOCAL", size=(.75, .41), angle=.52, shape=.2, softness=.6, color=(0, 0, 1))
    overlap = capture(scene, out / "overlap.exr")
    close(overlap, expected(scene), "equal influence and continuous overlap")
    assert np.allclose(overlap[center], (.5, 0, .5), atol=2e-6)
    effect = extension.compositor.effect_for(scene)
    node_id = effect.node_group.as_pointer()
    settings.light_sources[1].brightness = 3
    assert effect.node_group.as_pointer() == node_id
    brighter = capture(scene, out / "brighter.exr")
    close(brighter, expected(scene), "brightness leaves geometry and weights unchanged")
    assert np.array_equal(brighter[:, :, 0], overlap[:, :, 0]) and brighter[50, 80, 2] > 1

    add(scene, "RAMP", center=(.75, .22), size=(.56, .2), angle=.3, color=(.12, .48, .18))
    add(scene, "LOCAL", center=(.3, .7), size=(.86, .18), angle=.81, shape=.55, softness=.9)
    multicolor = capture(scene, out / "multiple.exr")
    close(multicolor, expected(scene), "base, three local sources and directional ramp")
    settings.light_sources.move(0, 3)
    reversed_order = capture(scene, out / "reordered.exr")
    close(reversed_order, multicolor, "reordered sources")

    set_size(scene, 101, 161)
    portrait = capture(scene, out / "portrait.exr")
    close(portrait, expected(scene), "portrait frame")
    scene.render.pixel_aspect_x = 1.5
    non_square = capture(scene, out / "non-square.exr")
    close(non_square, expected(scene), "non-square pixels")
    scene.render.pixel_aspect_x = 1
    set_size(scene, 161, 101)
    save = out / "field-reopen.blend"
    assert bpy.ops.wm.save_as_mainfile(filepath=str(save)) == {"FINISHED"}
    assert bpy.ops.wm.open_mainfile(filepath=str(save)) == {"FINISHED"}
    scene = bpy.context.scene
    settings = scene.backdrop
    assert settings.background_style == "LIGHT_FIELD" and len(settings.light_sources) == 4
    close(capture(scene, out / "reopened.exr"), multicolor, "save and reopen")

    copy = scene.copy()
    copy.backdrop.light_sources[0].brightness = .15
    assert copy.world == scene.world
    assert copy.backdrop.light_sources[0].brightness != settings.light_sources[0].brightness
    close(capture(scene, out / "after-copy-edit.exr"), multicolor, "scene copy has separate inputs")
    bpy.data.scenes.remove(copy)
    settings.light_source_index = 0
    for _ in range(4):
        assert bpy.ops.backdrop.light_source(action="REMOVE") == {"FINISHED"}
    close(capture(scene, out / "removed.exr"), base, "remove to pure base")
    settings.background_style = "GRADIENT"
    assert scene.world.name == "Studio original World"
    close(capture(scene, out / "gradient-restored.exr"), gradient, "unchanged factory gradient after switching")
    print(f"LIGHT FIELD PASS {bpy.app.version_string} {bpy.app.build_hash.decode()}", flush=True)


if __name__ == "__main__":
    main(Path(sys.argv[-1]).resolve())
