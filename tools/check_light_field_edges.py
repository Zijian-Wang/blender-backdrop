"""Compare local influence masks through Blender's real compositor."""

import math
from pathlib import Path
import sys

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from acceptance import exr
from studio import render, set_size


PROFILES = ("LEGACY", "GAUSSIAN", "OUTER")
ANGLE = math.radians(27)
SIZE = (0.62, 0.24)
SOFTNESS = 0.82


def start():
    import extension

    extension.register()
    scene = bpy.context.scene
    for obj in tuple(scene.objects):
        if obj.type != "CAMERA":
            bpy.data.objects.remove(obj, do_unlink=True)
    scene.render.engine = "CYCLES"
    scene.cycles.samples = 1
    scene.cycles.use_denoising = False
    scene.render.compositor_device = "CPU"
    scene.render.dither_intensity = 0
    scene.view_settings.view_transform = "Standard"
    assert bpy.ops.backdrop.enable() == {"FINISHED"}
    scene.backdrop.background_style = "LIGHT_FIELD"
    scene.backdrop.base_color = (0, 0, 0)
    assert bpy.ops.backdrop.light_source(action="LOCAL") == {"FINISHED"}
    source = scene.backdrop.light_sources[0]
    assert source.edge_profile == "WASH" and abs(source.softness - 0.85) < 1e-6
    source.size = SIZE
    source.angle = ANGLE
    source.color = (1, 1, 1)
    source.softness = SOFTNESS
    return scene, source


def mask(scene, target):
    render(scene, target)
    return exr(target)[:, :, 0]


def coordinates(image):
    height, width = image.shape
    short = min(width, height)
    return ((np.arange(width) + 0.5 - width / 2) / short,
            (np.arange(height)[:, None] + 0.5 - height / 2) / short)


def sample(image, x, y):
    height, width = image.shape
    scale = min(width, height)
    u, v = x * scale + (width - 1) / 2, y * scale + (height - 1) / 2
    ui, vi = np.floor(u).astype(int), np.floor(v).astype(int)
    uf, vf = u - ui, v - vi
    return ((1 - vf) * ((1 - uf) * image[vi, ui] + uf * image[vi, ui + 1]) +
            vf * ((1 - uf) * image[vi + 1, ui] + uf * image[vi + 1, ui + 1]))


def sample_local(image, x, y):
    c, s = math.cos(ANGLE), math.sin(ANGLE)
    return sample(image, c * x - s * y, s * x + c * y)


def outside_rounded_box(x, y, size, shape):
    a, b = (value / 2 for value in size)
    small = min(a, b)
    circular, stretch = min(2 * shape, 1) * small, max(2 * shape - 1, 0)
    rx, ry = circular + stretch * (a - small), circular + stretch * (b - small)
    qx, qy = np.maximum(abs(x) - a + rx, 0), np.maximum(abs(y) - b + ry, 0)
    if rx == ry:
        return np.maximum(np.hypot(qx, qy) - rx, 0)
    # Independent bracketed projection on the corner ellipse.
    low = np.zeros_like(qx + qy)
    high = np.hypot(rx * qx, ry * qy)
    outside = np.hypot(qx / rx, qy / ry) > 1
    for _ in range(45):
        mid = (low + high) / 2
        above = np.hypot(rx * qx / (rx * rx + mid), ry * qy / (ry * ry + mid)) > 1
        low, high = np.where(above, mid, low), np.where(above, high, mid)
    lam = (low + high) / 2
    return np.where(outside, np.hypot(qx * lam / (rx * rx + lam), qy * lam / (ry * ry + lam)), 0)


def test_masks(scene, source, output):
    set_size(scene, 961, 961)
    source.shape = 0
    x, y = np.array((0.64 + 0.020, 0.64, 0.64 - 0.020)) * SIZE[0] / 2, (
        np.array((0.64 - 0.020, 0.64, 0.64 + 0.020)) * SIZE[1] / 2
    )
    ray = np.linspace(0, 0.30, 601)
    for profile in PROFILES:
        source.edge_profile = profile
        image = mask(scene, output / f"mask-{profile}.exr")
        values = sample_local(image, x, y)
        kink = abs(values[0] - 2 * values[1] + values[2])
        weights = sample_local(image, np.zeros_like(ray), ray)
        crossing = np.interp((0.9, 0.1), weights[::-1], ray[::-1])
        span = crossing[1] - crossing[0]
        print(f"{profile}: 90–10 {span:.5f} frame units; crease statistic {kink:.6f}", flush=True)
        assert abs(span - 0.3042 * SOFTNESS * min(SIZE)) < 0.003
        assert kink > 0.04 if profile == "LEGACY" else kink < 0.009
        render(scene, output / f"mask-{profile}.png")

    source.edge_profile = "OUTER"
    for shape in (0.4, 0.75, 1):
        source.shape = shape
        image = mask(scene, output / f"outer-{shape}.exr")
        px, py = coordinates(image)
        c, s = math.cos(ANGLE), math.sin(ANGLE)
        dist = outside_rounded_box(c * px + s * py, -s * px + c * py, SIZE, shape)
        t = 1 - np.clip(dist / (0.3042 / 0.5067 * SOFTNESS * min(SIZE)), 0, 1)
        expected = t**3 * (t * (6 * t - 15) + 10)
        maximum = np.max(np.abs(image - expected))
        print(f"OUTER roundness {shape}: distance oracle max RGB error {maximum:.7f}", flush=True)
        assert maximum < 3e-5

    source.angle = 0
    source.size = (0.62, 0.18)
    source.softness = 0
    for profile in ("GAUSSIAN", "OUTER", "WASH"):
        source.edge_profile = profile
        for width, height in ((481, 301), (301, 481)):
            set_size(scene, width, height)
            image = mask(scene, output / f"ellipse-{profile}-{width}.exr")
            px, py = coordinates(image)
            equation = (px / 0.31)**2 + (py / 0.09)**2
            expected = equation < 1
            away_from_boundary = abs(equation - 1) > 1e-5
            assert np.array_equal(image[away_from_boundary] > 0.5, expected[away_from_boundary])
    print("PASS true non-circular ellipse endpoint in all three profiles, landscape and portrait", flush=True)

    source.size, source.angle, source.shape, source.softness = SIZE, ANGLE, 0.3, SOFTNESS
    for profile in ("GAUSSIAN", "OUTER"):
        source.edge_profile = profile
        samples = []
        for width, height in ((961, 641), (321, 481)):
            set_size(scene, width, height)
            image = mask(scene, output / f"soft-{profile}-{width}.exr")
            samples.append(sample_local(image, np.zeros_like(ray), ray))
        mismatch = np.max(np.abs(samples[0] - samples[1]))
        print(f"{profile}: landscape/portrait soft edge profile max linear difference {mismatch:.6f}", flush=True)
        assert mismatch < .022


def test_composition(scene, source, output):
    set_size(scene, 361, 241)
    source.color = (1, 0, 0)
    source.edge_profile = "GAUSSIAN"
    s = scene.backdrop
    assert bpy.ops.backdrop.light_source(action="LOCAL") == {"FINISHED"}
    spot = s.light_sources[-1]
    spot.edge_profile = "OUTER"
    spot.shape, spot.center, spot.color = 1, (.62, .6), (0, 0, 1)
    assert bpy.ops.backdrop.light_source(action="RAMP") == {"FINISHED"}
    ramp = s.light_sources[-1]
    ramp.center, ramp.color = (.75, .55), (0, 1, 0)

    def capture(name):
        path = output / f"{name}.exr"
        render(scene, path)
        return exr(path)

    normal = capture("combined")
    assert np.max(normal[:, :, 1]) > .5 and np.max(normal[:, :, 2]) > .4
    source.brightness = 2
    brighter = capture("combined-brightness")
    np.testing.assert_allclose(brighter[:, :, 0], normal[:, :, 0] * 2, atol=3e-6)
    np.testing.assert_allclose(brighter[:, :, 1:], normal[:, :, 1:], atol=3e-6)
    source.brightness = 1
    s.light_sources.move(0, 2)
    np.testing.assert_allclose(capture("combined-reordered"), normal, atol=3e-6)
    path = output / "edge-reopen.blend"
    assert bpy.ops.wm.save_as_mainfile(filepath=str(path), compress=True) == {"FINISHED"}
    assert bpy.ops.wm.open_mainfile(filepath=str(path)) == {"FINISHED"}
    scene = bpy.context.scene
    assert [item.edge_profile for item in scene.backdrop.light_sources if item.kind == "LOCAL"] == ["OUTER", "GAUSSIAN"]
    np.testing.assert_allclose(capture("combined-reopened"), normal, atol=3e-6)
    print("PASS Gaussian + outside-feather ellipse + directional ramp; brightness, order and reopen", flush=True)


def test_wash(scene, source, output):
    set_size(scene, 961, 961)
    source.size, source.angle, source.shape, source.softness = SIZE, ANGLE, 0, .85
    source.edge_profile = "WASH"
    image = mask(scene, output / "mask-WASH.exr")
    radii = np.array((0.5, 1, 1.5, 2, 2.5)) * SIZE[1] / 2
    weights = sample_local(image, np.zeros_like(radii), radii)
    expected = 2 ** (-((np.maximum(0, radii / (SIZE[1] / 2) - .15)) / (1.25 * .85))**2)
    np.testing.assert_allclose(weights, expected, atol=3e-5)
    assert np.all(np.diff(weights) < 0) and .5 < weights[1] < .75 and .08 < weights[3] < .2
    render(scene, output / "mask-WASH.png")
    print("PASS default wash from half a guide radius to 2.5 radii:", weights, flush=True)



if __name__ == "__main__":
    out = Path(sys.argv[-1]).resolve()
    out.mkdir(parents=True, exist_ok=True)
    scene, source = start()
    test_masks(scene, source, out)
    test_wash(scene, source, out)
    test_composition(scene, source, out)
