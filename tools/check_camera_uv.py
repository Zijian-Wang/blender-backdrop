"""Compare raw Xvfb GUI captures with raw Blender camera renders."""

from itertools import pairwise
import json
import math
from pathlib import Path
import sys

from PIL import Image


ROOT = Path(sys.argv[1]).resolve()
PERCENTAGES = (5, 25, 50, 75, 95)
COLUMN = .42


def points(image, box, percentages):
    left, top, right, bottom = box
    x = int(left + (right - left) * COLUMN)
    samples = []
    for percent in percentages:
        center = top + (bottom - top) * percent / 100 - .5
        y = math.floor(center)
        assert 0 <= x < image.width and 0 <= y < image.height - 1
        fraction = center - y
        a, b = image.getpixel((x, y))[:3], image.getpixel((x, y + 1))[:3]
        samples.append(tuple(round((1 - fraction) * left + fraction * right, 2)
                             for left, right in zip(a, b)))
    return samples


def report(actual, expected):
    return max(abs(a - b) for p, q in zip(actual, expected) for a, b in zip(p, q))


def image(name):
    return Image.open(ROOT / f"{name}.png")


def raster_points(png, percentages=PERCENTAGES):
    return points(png, (0, 0, *png.size), percentages)


def raster_frame(projected):
    # Xvfb pixel captures include each pixel touched by the projected frame.
    # Pixel at bottom-1 is image content; pixel at bottom is the camera outline.
    left, top, right, bottom = projected
    return math.floor(left), math.floor(top), math.ceil(right), math.ceil(bottom)


def live_points(name, percentages=PERCENTAGES):
    info = json.loads((ROOT / f"{name}-frame.json").read_text())
    png = image(name)
    assert png.size == (1920, 1200)
    box = raster_frame(info["screen_frame"])
    x = (box[0] + box[2]) // 2
    for outside, inside in ((box[1] - 1, box[1]), (box[3], box[3] - 1)):
        assert png.getpixel((x, outside))[:3] == (63, 63, 63)
        assert png.getpixel((x, inside))[:3] != (63, 63, 63)
    return info, points(png, box, percentages)


def frame_test():
    print("Positions from top of actual camera frame:", PERCENTAGES, "x:", COLUMN)
    previous = None
    for aspect in ("landscape", "portrait"):
        f12 = image(f"F12-{aspect}")
        expected = raster_points(f12)
        # Both outer segments are evaluated at different colors near their respective edges.
        extended = raster_points(f12, (1, 5, 25, 50, 75, 95, 99))
        assert all(left != right for left, right in pairwise(extended))
        base_info, base = live_points(f"{aspect}-base")
        moved_info, moved = live_points(f"{aspect}-zoom-pan")
        assert base_info["width"] == moved_info["width"] == 1.0
        assert base_info["position"] == moved_info["position"] == .5
        assert base_info["screen_frame"] != moved_info["screen_frame"]
        assert base_info["zoom"] != moved_info["zoom"] and base_info["offset"] != moved_info["offset"]
        assert base_info["camera_matrix"] == moved_info["camera_matrix"]
        print(aspect, "F12", expected, "base", base, "zoom/pan", moved)
        print("Frame", base_info["screen_frame"], "→", moved_info["screen_frame"])
        a, b, c = report(base, expected), report(moved, expected), report(base, moved)
        print("Max RGB channel deltas: base/F12", a, "zoom-pan/F12", b, "base/zoom-pan", c)
        assert max(a, b, c) <= 3
        image_45 = image(f"F12-45-{aspect}")
        width, height = image_45.size
        x, y = round(width * .12), round(height * .8)
        step = round(min(width, height) * .10)
        a = image_45.getpixel((x + step, y))[:3]
        b = image_45.getpixel((x, y - step))[:3]
        error = max(abs(u - v) for u, v in zip(a, b))
        assert error <= 1
        print("45° equal horizontal/vertical raster travel:", a, b, "max delta", error)
        if previous:
            assert report(previous, expected) <= 2
        previous = expected

    out = image("F12-manual-width")
    samples = (5, 15, 25, 50, 75, 85, 95)
    expected = raster_points(out, samples)
    _, live = live_points("manual-width", samples)
    assert expected[0] == expected[1] and expected[-1] == expected[-2]
    assert expected[1] != expected[2] and expected[-2] != expected[-3]
    assert report(live, expected) <= 3
    print("Manual width .60 clamping proof:", samples, expected, "viewport", live, "max delta", report(live, expected))
    print("PASS camera UV zoom, pan, aspect, final render and optional width control")


if __name__ == "__main__":
    frame_test()
