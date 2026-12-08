"""Factory stops are stored as linear Rec.709 and fit to the stock AgX display."""

from dataclasses import dataclass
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


LOOKS = tuple(Look(**look) for look in json.loads(Path(__file__).with_name("looks.json").read_text(encoding="utf-8")))
CURVES = json.loads(Path(__file__).with_name("curves.json").read_text())
BY_KEY = {look.key: look for look in LOOKS}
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
    for index, look in enumerate(LOOKS):
        if look.key != settings.curve_key:
            continue
        target = values(look)
        if (settings.angle == target["angle"] and settings.position == target["position"]
                and settings.width == target["width"]
                and all(tuple(getattr(settings, stop)) == target[stop] for stop in ("start", "middle", "end"))):
            return index
    return -1
