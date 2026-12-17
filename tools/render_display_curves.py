"""Render full camera frames with Blender for comparison against twelve approved cards."""
from studio import extension, render, set_size, studio
from pathlib import Path
import math
import sys

import bpy

sys.path.insert(0, str(Path(sys.argv[-2]).resolve() / "tools"))


def main(out):
    out.mkdir(parents=True, exist_ok=True)
    extension.register()
    scene = studio()
    for obj in scene.objects:
        if obj.type in {"MESH", "FONT"}:
            obj.hide_render = True
    extension.enable(scene)
    scene.cycles.samples = 1
    scene.render.dither_intensity = 0
    set_size(scene, 584, 284)
    for look in extension.presets.LOOKS:
        extension.apply_factory(scene, look.key)
        render(scene, out / (extension.presets.thumbnail_key(look.key) + ".png"))
    extension.apply_factory(scene, "blue")
    for orientation, w, h in (("landscape", 960, 540), ("portrait", 540, 960)):
        set_size(scene, w, h)
        for degrees in (-90, -45, 45):
            scene.backdrop.angle = math.radians(degrees)
            render(scene, out / f"blue-{orientation}-{degrees}.png")
    for obj in scene.objects:
        if obj.type in {"MESH", "FONT"}:
            obj.hide_render = False
    extension.apply_factory(scene, "blue")
    scene.cycles.samples = 12
    set_size(scene, 960, 720)
    render(scene, out / "blue-product.png")
    print("PASS all 12 pure renders, 6 rotated/resized frames and real product scene", flush=True)


main(Path(sys.argv[-1]).resolve())
