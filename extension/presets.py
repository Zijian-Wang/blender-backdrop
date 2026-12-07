"""Factory looks store encoded sRGB, independent of the scene's OCIO working space."""

from dataclasses import dataclass

from mathutils import Color


@dataclass(frozen=True)
class Look:
    key: str
    name: str
    name_zh: str
    start: str
    end: str
    angle: float
    width: float
    middle: str = ""
    position: float = 0.5
    color_space: str = "sRGB"


LOOKS = (
    Look("paper", "Paper White", "纸白", "F8F5ED", "BFC5C9", 110, 0.92),
    Look("mist", "Cool Mist", "冷雾", "ECF5FA", "7F9BB3", 45, 0.88),
    Look("sage", "Sage", "鼠尾草", "D6DFCD", "526B60", 122, 0.94),
    Look("slate", "Slate", "板岩", "7F8899", "263042", 62, 0.93),
    Look("blue", "Blue Hour", "蓝调时刻", "657FBB", "24264D", 140, 0.85, "4C5990"),
    Look("ocean", "Deep Sea", "深海", "46928B", "071D31", 145, 0.85, "244E5B"),
    Look("daylight", "Daylight", "日光", "FFF5D5", "D79A7A", 115, 0.90),
    Look("saffron", "Saffron", "藏红花", "FFE29A", "A34D17", 48, 0.90, "E89936"),
    Look("blush", "Soft Pink", "柔粉", "F8E4E7", "B4758C", 105, 0.94),
)
BY_KEY = {look.key: look for look in LOOKS}


def decode(rgb, color_space="sRGB"):
    """Convert source values through Blender's active OCIO configuration."""
    if color_space == "scene_linear":
        return tuple(rgb)
    return tuple(Color(rgb).from_srgb_to_scene_linear())


def hex_rgb(value):
    return tuple(int(value[i : i + 2], 16) / 255 for i in (0, 2, 4))
