"""Blender integration: old Ramp parity and actual Wash edits in Cycles EXRs."""

from pathlib import Path
import sys

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from acceptance import exr
from studio import extension, render, set_size, studio


def capture(scene, out, name):
    path = out / (name + ".exr")
    render(scene, path)
    return exr(path)


def main(mode, out):
    extension.register()
    scene = studio()
    for obj in scene.objects:
        if obj.type in {"MESH", "FONT"}:
            obj.hide_render = True
    set_size(scene, 161, 101)
    scene.cycles.samples = 1
    scene.render.compositor_device = "CPU"
    assert bpy.ops.backdrop.enable() == {"FINISHED"}
    settings = scene.backdrop

    for preset, edits in (
        ("mist", {}),
        ("slate", {"angle": .65, "position": .35, "width": .73}),
        ("ocean", {"use_middle": False, "angle": -.33}),
    ):
        extension.apply_factory(scene, preset)
        for name, value in edits.items():
            setattr(settings, name, value)
        if mode == "baseline":
            capture(scene, out, "old-" + preset)
        else:
            assert settings.unified_ramp
            assert settings.background_style == "GRADIENT"
            group = extension.compositor.effect_for(scene).node_group
            assert group[extension.compositor.TAG] == extension.compositor.VERSION
            np.testing.assert_array_equal(capture(scene, out, "new-" + preset), exr(out / ("old-" + preset + ".exr")))

    if mode == "baseline":
        return

    ramp_only = capture(scene, out, "ramp")
    original_world = scene.world
    assert not settings.affect_object_lighting
    assert bpy.ops.backdrop.light_source(action="LOCAL") == {"FINISHED"}
    wash = settings.light_sources[0]
    assert wash.edge_profile == "WASH"
    assert scene.world == original_world
    assert extension.compositor.effect_for(scene).node_group[extension.compositor.TAG] == extension.compositor.LAYERED_VERSION
    wash.center = (0.5, 0.5)
    wash.color = (0.8, 0.1, 0.25)
    first = capture(scene, out, "added")
    np.testing.assert_allclose(first[50, 80, :3], wash.color, atol=2e-6)
    assert not np.array_equal(first, ramp_only)
    wash.color = (.05, .65, .18)
    second = capture(scene, out, "recolored")
    np.testing.assert_allclose(second[50, 80, :3], wash.color, atol=2e-6)
    wash.center = ((120+.5)/161, (70+.5)/101)
    moved = capture(scene, out, "moved")
    np.testing.assert_allclose(moved[70, 120, :3], wash.color, atol=2e-6)
    assert np.max(np.abs(moved[50, 80, :3] - second[50, 80, :3])) > .05

    settings.affect_object_lighting = True
    mapped = scene.world
    def world_stops():
        return [tuple(e.color) for e in mapped.node_tree.nodes["Gradient stops"].color_ramp.elements]
    stops = world_stops()
    wash.color = (.34, .18, .67)
    assert scene.world == mapped and world_stops() == stops
    settings.affect_object_lighting = False
    assert scene.world == original_world
    assert bpy.ops.backdrop.light_source(action="REMOVE") == {"FINISHED"}
    np.testing.assert_array_equal(capture(scene, out, "removed"), ramp_only)
    print("RAMP WASH PASS: three pixel-exact prior renders, add/recolor/move/remove, base-only World", flush=True)


if __name__ == "__main__":
    main(sys.argv[-2], Path(sys.argv[-1]).resolve())
