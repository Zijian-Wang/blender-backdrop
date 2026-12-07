"""Fit measured display colors through Blender's own AgX image export."""

from itertools import product
import json
from pathlib import Path
import sys

import bpy
from mathutils import Color
import numpy as np


ROOT = Path(__file__).resolve().parents[1]
LIMIT = 16
EXPOSURE = 0


def rgb(value):
    return [int(value[index:index + 2], 16) for index in (0, 2, 4)]


def display_rgb(scene, path, rec709):
    """Evaluate stock AgX without geometry and recover the encoded pixel values."""
    width = min(len(rec709), 512)
    height = (len(rec709) + width - 1) // width
    pixels = np.ones((width * height, 4), dtype=np.float32)
    pixels[:len(rec709), :3] = [
        tuple(Color(sample).from_rec709_linear_to_scene_linear()) for sample in rec709
    ]
    source = bpy.data.images.new("Backdrop AgX fitting chart", width, height, alpha=True, float_buffer=True)
    source.pixels.foreach_set(pixels.ravel())
    source.save_render(str(path), scene=scene)
    bpy.data.images.remove(source)

    target = bpy.data.images.load(str(path), check_existing=False)
    target.colorspace_settings.name = "Non-Color"
    target.pixels.foreach_get(pixels.ravel())
    bpy.data.images.remove(target)
    return pixels[:len(rec709), :3].copy() * 255


def fit(scene, path, targets):
    samples = (0, .002, .006, .012, .025, .05, .08, .12, .18, .25, .35, .5, .7, 1,
               1.5, 2, 3, 4, 6, 8, 12, LIMIT)
    grid = np.asarray(list(product(samples, repeat=3)), dtype=np.float32)
    output = display_rgb(scene, path, grid)
    errors = np.sum((targets[:, None] - output[None, :]) ** 2, axis=2)
    best = np.argpartition(errors, 4, axis=1)[:, :4]
    current = grid[best].reshape(-1, 3)
    goal = np.repeat(targets, 4, axis=0)
    directions = np.asarray(list(product((0, -1, 1), repeat=3)), dtype=np.float32)
    rows = np.arange(len(current))
    for step in (.28, .16, .09, .05, .03, .016, .009, .0045, .002, .0008, .0003):
        for _ in range(3):
            span = np.maximum(.02, current.max(axis=1))
            candidates = np.clip(current[:, None] + span[:, None, None] * step * directions, 0, LIMIT)
            colors = display_rgb(scene, path, candidates.reshape(-1, 3)).reshape(candidates.shape)
            choice = np.sum((colors - goal[:, None]) ** 2, axis=2).argmin(axis=1)
            if not choice.any():
                break
            current = candidates[rows, choice]
    residual = (display_rgb(scene, path, current) - goal).reshape(-1, 4, 3)
    index = np.sum(residual ** 2, axis=2).argmin(axis=1)
    return current.reshape(-1, 4, 3)[np.arange(len(targets)), index]


def main():
    destination = Path(sys.argv[-1]).resolve()
    destination.mkdir(parents=True, exist_ok=True)
    chart_file = destination / "agx-fit-chart.png"
    source = json.loads((ROOT / "tools/reference_samples.json").read_text())
    scene = bpy.context.scene
    scene.display_settings.display_device = "sRGB"
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.look = "None"
    scene.view_settings.exposure = EXPOSURE
    scene.view_settings.gamma = 1
    scene.render.dither_intensity = 0
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    scene.render.image_settings.color_depth = "16"
    colors = np.asarray([rgb(value) for look in source["looks"] for value in look["samples"]])
    fitted = np.round(fit(scene, chart_file, colors), 6)
    displayed = np.rint(display_rgb(scene, chart_file, fitted)).astype(int)
    looks = []
    for row, look in enumerate(source["looks"]):
        start = row * 3
        values = fitted[start:start + 3]
        looks.append({
            "key": look["key"], "name": look["name"], "name_zh": look["name_zh"],
            "start": values[0].tolist(), "middle": values[1].tolist(), "end": values[2].tolist(),
        })
        for target, actual in zip(colors[start:start + 3], displayed[start:start + 3]):
            print(f"AgX fit {look['key']:8} target={tuple(target)} actual={tuple(actual)} delta={tuple(actual-target)}", flush=True)
    (destination / "looks.json").write_text(json.dumps(looks, ensure_ascii=False, indent=2) + "\n")
    print("PASS native Blender AgX display fit", flush=True)


if __name__ == "__main__":
    main()
