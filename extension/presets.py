"""Factory stops are stored as linear Rec.709 and fit to the stock AgX display."""

from dataclasses import dataclass, replace
import json
from math import radians
from pathlib import Path
from struct import pack, unpack

from mathutils import Color


@dataclass(frozen=True)
class Look:
    key: str
    name: str
    name_zh: str
    start: tuple
    middle: tuple
    end: tuple
    color_space: str = "Linear Rec.709"
    angle: float = -90
    width: float = 1.0
    position: float = 0.5


DEFAULT_KEY = "paper_soft"
PAPER_BACKDROP_GAIN = 0.88
PAPER_WORLD_GAIN = 0.42
_STOCK = tuple(Look(**look) for look in json.loads(Path(__file__).with_name("looks.json").read_text(encoding="utf-8")))


def softer(rgb):
    return tuple(channel * PAPER_BACKDROP_GAIN for channel in rgb)


# Keep the original "paper" curve for existing scenes and custom presets.
LOOKS = tuple(
    replace(look, key=DEFAULT_KEY, start=softer(look.start), middle=softer(look.middle), end=softer(look.end))
    if look.key == "paper" else look for look in _STOCK
)
CURVES = json.loads(Path(__file__).with_name("curves.json").read_text())
CURVES[DEFAULT_KEY] = [softer(rgb) for rgb in CURVES["paper"]]
BY_KEY = {look.key: look for look in (*_STOCK, *LOOKS)}


def world_strength(settings):
    if settings.curve_key != DEFAULT_KEY:
        return 1.0
    # Geometry edits keep the recipe. When colors are replaced, smoothly
    # return to neutral World strength so authored gradients are not dimmed.
    anchors = tuple(decode(getattr(BY_KEY[DEFAULT_KEY], field), BY_KEY[DEFAULT_KEY].color_space)
                    for field in ("start", "middle", "end"))
    influence = palette_influence(settings, anchors)
    tuned = PAPER_WORLD_GAIN / PAPER_BACKDROP_GAIN
    return 1.0 + (tuned - 1.0) * influence


def palette_influence(settings, anchors):
    change = max(abs(value - base) / max(0.12, max(anchor))
                 for field, anchor in zip(("start", "middle", "end"), anchors)
                 for value, base in zip(getattr(settings, field), anchor))
    return max(0.0, 1.0 - change) ** 2


def factory_tile_key(curve_key):
    return DEFAULT_KEY if curve_key == "paper" else curve_key


def thumbnail_key(curve_key):
    return "paper" if curve_key == DEFAULT_KEY else curve_key

COLOR_MAX = 16


def decode(rgb, color_space="sRGB"):
    """Convert source values through Blender's active OCIO configuration."""
    if color_space == "scene_linear":
        return tuple(rgb)
    if color_space == "Linear Rec.709":
        return tuple(Color(rgb).from_rec709_linear_to_scene_linear())
    return tuple(Color(rgb).from_srgb_to_scene_linear())


def rna_float(value):
    """Compare against the single-precision values stored by Blender RNA."""
    return unpack("=f", pack("=f", value))[0]


def values(look):
    return {
        "start": decode(look.start, look.color_space),
        "middle": decode(look.middle, look.color_space),
        "end": decode(look.end, look.color_space),
        "use_middle": True,
        "angle": rna_float(radians(look.angle)),
        "position": rna_float(look.position),
        "width": rna_float(look.width),
    }


def matching_index(settings):
    if not settings.use_middle or not settings.curve_key:
        return -1
    current_key = settings.curve_key
    for index, look in enumerate(LOOKS):
        if look.key != factory_tile_key(current_key):
            continue
        target = values(BY_KEY[current_key])
        if (settings.angle == target["angle"] and settings.position == target["position"]
                and settings.width == target["width"]
                and all(tuple(getattr(settings, stop)) == target[stop] for stop in ("start", "middle", "end"))):
            return index
    return -1
