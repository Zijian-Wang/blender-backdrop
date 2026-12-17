"""Run with Blender -b --factory-startup --python-exit-code 1 -P this file -- [fixture|check] DIR."""

from pathlib import Path
import sys
from types import SimpleNamespace

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from acceptance import exr
from check_light_field_edges import start
from studio import extension, render, set_size


def snapshot(source):
    return (
        source.name, source.kind, source.edge_profile, tuple(source.center),
        tuple(source.size), source.angle, source.shape, source.softness,
        tuple(source.color), source.brightness,
    )


def capture(scene, path):
    render(scene, path)
    return exr(path)


def fixture(out):
    scene, source = start()
    set_size(scene, 113, 79)
    settings = scene.backdrop
    # A pre-Soft-Wash source could predate the stored property entirely.
    source.name = "Implicit old inward"
    source.property_unset("edge_profile")
    source.center = (0.30, 0.27)
    assert not source.is_property_set("edge_profile")
    bpy.ops.backdrop.light_source(action="RAMP")
    settings.light_sources[-1].center = (0.8, 0.42)
    settings.light_sources[-1].color = (0.4, 0.2, 0.08)
    for i, profile in enumerate(("GAUSSIAN", "OUTER"), 1):
        bpy.ops.backdrop.light_source(action="LOCAL")
        source = settings.light_sources[-1]
        source.edge_profile = profile
        source.center = (0.65, 0.25 * i)
        source.color = (0.1 * i, 0.3, 0.7)
        source.brightness = 0.6 + i / 2
    assert bpy.ops.wm.save_as_mainfile(filepath=str(out / "old.blend")) == {"FINISHED"}
    capture(scene, out / "old.exr")


class LayoutProbe:
    """Capture the actual panel draw instructions without replacing Blender operators."""

    def __init__(self, calls, path=()):
        self.calls, self.path = calls, path
        self.enabled = True

    def sub(self, kind):
        return LayoutProbe(self.calls, self.path + (kind,))

    def row(self, **_):
        return self.sub("row")

    def column(self, **_):
        return self.sub("column")

    def box(self):
        return self.sub("box")

    def prop(self, _, prop, **kwargs):
        self.calls.append(("prop", prop, self.path, kwargs))

    def panel(self, name, *, default_closed=False):
        path = self.path + (name,)
        return LayoutProbe(self.calls, path), None if default_closed else LayoutProbe(self.calls, path)

    def menu(self, name, **kwargs):
        self.calls.append(("menu", name, self.path, kwargs))

    def label(self, **kwargs):
        self.calls.append(("label", kwargs.get("text"), self.path))

    def split(self, **_):
        return self.sub("split")

    def template_list(self, *_args, **kwargs):
        self.calls.append(("list", self.path, kwargs["sort_lock"]))

    def operator(self, name, **kwargs):
        op = SimpleNamespace(action=None)
        self.calls.append(("operator", name, self.path, self.enabled, kwargs.get("icon"), op))
        return op


def panel(settings, up, down):
    seen = []
    extension.field_editor.draw_panel(LayoutProbe(seen), SimpleNamespace(
        area=SimpleNamespace(as_pointer=lambda: 0)), settings)
    assert ("list", ("row",), True) in seen
    props = {entry[1] for entry in seen if entry[0] == "prop"}
    assert {"base_color", "color", "brightness"} <= props
    assert not ({"edge_profile", "center", "angle", "kind"} & props)
    assert any(row[:2] == ("menu", "BACKDROP_MT_light_field_more") for row in seen)
    arrows = [entry for entry in seen if entry[0] == "operator" and entry[4] in {"TRIA_UP", "TRIA_DOWN"}]
    assert [(row[1], row[2], row[3], row[4], row[5].action) for row in arrows] == [
        ("backdrop.light_source", ("row", "column", "row"), up, "TRIA_UP", "UP"),
        ("backdrop.light_source", ("row", "column", "row"), down, "TRIA_DOWN", "DOWN"),
    ]


def check(out):
    extension.register()
    assert bpy.ops.wm.open_mainfile(filepath=str(out / "old.blend")) == {"FINISHED"}
    scene = bpy.context.scene
    settings = scene.backdrop
    assert settings.light_sources[0].edge_profile == "LEGACY"
    assert not settings.light_sources[0].is_property_set("edge_profile")
    assert [item.edge_profile for item in settings.light_sources[2:]] == ["GAUSSIAN", "OUTER"]
    expected_pixels = exr(out / "old.exr")
    np.testing.assert_allclose(capture(scene, out / "loaded.exr"), expected_pixels, atol=2e-6)
    initial = list(map(snapshot, settings.light_sources))
    settings.light_source_index = 0
    panel(settings, False, True)
    assert bpy.ops.backdrop.light_source(action="UP") == {"CANCELLED"}
    assert list(map(snapshot, settings.light_sources)) == initial
    assert bpy.ops.backdrop.light_source(action="DOWN") == {"FINISHED"}
    assert list(map(snapshot, settings.light_sources)) == [initial[i] for i in (1, 0, 2, 3)]
    assert settings.light_source_index == 1
    panel(settings, True, True)
    assert bpy.ops.backdrop.light_source(action="DOWN") == {"FINISHED"}
    assert bpy.ops.backdrop.light_source(action="DOWN") == {"FINISHED"}
    assert list(map(snapshot, settings.light_sources)) == [initial[i] for i in (1, 2, 3, 0)]
    panel(settings, True, False)
    assert bpy.ops.backdrop.light_source(action="DOWN") == {"CANCELLED"}
    settings.light_source_index = 0  # Select and move a ramp, not just the old local.
    assert bpy.ops.backdrop.light_source(action="DOWN") == {"FINISHED"}
    expected_order = [initial[i] for i in (2, 1, 3, 0)]
    assert list(map(snapshot, settings.light_sources)) == expected_order
    assert settings.light_sources[settings.light_source_index].kind == "RAMP"
    np.testing.assert_allclose(capture(scene, out / "reordered.exr"), expected_pixels, atol=2e-6)
    assert bpy.ops.wm.save_as_mainfile(filepath=str(out / "reordered.blend")) == {"FINISHED"}
    assert bpy.ops.wm.open_mainfile(filepath=str(out / "reordered.blend")) == {"FINISHED"}
    settings = bpy.context.scene.backdrop
    assert list(map(snapshot, settings.light_sources)) == expected_order
    assert settings.light_source_index == 1
    assert bpy.ops.backdrop.light_source(action="LOCAL") == {"FINISHED"}
    assert settings.light_sources[-1].edge_profile == "WASH"
    assert bpy.ops.backdrop.light_source(action="RAMP") == {"FINISHED"}
    settings.light_sources[-1].kind = "LOCAL"
    assert settings.light_sources[-1].edge_profile == "WASH"
    print("LIGHT FIELD ORDER PASS", flush=True)


if __name__ == "__main__":
    mode, directory = sys.argv[-2:]
    {"fixture": fixture, "check": check}[mode](Path(directory).resolve())
