"""Blender -b --factory-startup --python-exit-code 1 -P tools/check_paper_white.py -- OUTPUT."""

import math
from pathlib import Path
import sys

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import extension as x

x.register()
s = bpy.context.scene
original = s.world
settings = s.backdrop
x.enable(s)
assert settings.curve_key == "paper_soft"
assert [look.name for look in x.presets.LOOKS].count("Paper White") == 1
assert s.world == original
settings.affect_object_lighting = True
world = s.world


def strength():
    return s.world.node_tree.nodes["Background"].inputs["Strength"].default_value


assert math.isclose(strength() * 0.88, 0.42, abs_tol=1e-7)
stored = x.presets.values(x.presets.BY_KEY["paper"])
x.apply_factory(s, "paper")
assert strength() == 1 and tuple(settings.start) == stored["start"]
paper_tile = next(i for i, look in enumerate(x.presets.LOOKS) if look.key == "paper_soft")
assert settings.factory_index == paper_tile and x.gallery_index(settings) == paper_tile + 1
x.save_preset(settings, "Legacy preserved")
x.apply_factory(s, "paper_soft")
assert math.isclose(strength() * 0.88, 0.42, abs_tol=1e-7)
x.apply_factory(s, "blue")
assert strength() == 1 and s.world == world
x.apply_saved(s, settings.saved_presets["Legacy preserved"])
assert strength() == 1 and settings.curve_key == "paper" and tuple(settings.start) == stored["start"]
out = Path(sys.argv[-1])
out.mkdir(parents=True, exist_ok=True)
p = str(out / "legacy-paper-white.blend")
bpy.ops.wm.save_as_mainfile(filepath=p)
bpy.ops.wm.open_mainfile(filepath=p)
s = bpy.context.scene
assert strength() == 1 and s.backdrop.curve_key == "paper"
assert tuple(s.backdrop.start) == stored["start"]
assert s.backdrop.factory_index == paper_tile and x.gallery_index(s.backdrop) == paper_tile + 1
original = s.backdrop.original_world
s.backdrop.affect_object_lighting = False
assert s.world == original
print("PASS tuned Paper White, unchanged Blue Hour, legacy custom preset and original World restore")
