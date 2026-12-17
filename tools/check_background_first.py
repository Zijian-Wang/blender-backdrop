"""Test the prototype native Ramp sidebar and preset operators inside Blender."""

from pathlib import Path
from types import SimpleNamespace
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_light_field_order import LayoutProbe
from studio import bpy, extension, studio


class Layout(LayoutProbe):
    def operator(self, name, **kwargs):
        operator = SimpleNamespace(action=None, key=None, preset_name=None)
        self.calls.append(("operator", name, self.path, self.enabled, kwargs, operator))
        return operator

    def label(self, **kwargs):
        self.calls.append(("label", self.path, self.enabled, kwargs))

    def panel(self, name, *, default_closed=False):
        self.calls.append(("panel", name))
        section = self.sub(name)
        return section, None if default_closed else section

    def separator(self, **kwargs):
        self.calls.append(("separator", self.path, kwargs))

    def template_icon_view(self, _, prop, **kwargs):
        self.calls.append(("native_picker", prop, kwargs))

    def template_icon(self, **kwargs):
        self.calls.append(("thumbnail", self.path, kwargs))

    def sub(self, kind):
        return Layout(self.calls, self.path + (kind,))


def main():
    extension.register()
    extension.populate_factory_cards()
    scene = studio()
    settings = scene.backdrop
    assert bpy.ops.backdrop.enable() == {"FINISHED"}
    context = SimpleNamespace(
        scene=scene, area=SimpleNamespace(as_pointer=lambda: 0), region=SimpleNamespace(width=260),
        preferences=SimpleNamespace(system=SimpleNamespace(ui_scale=1)),
        window_manager=bpy.context.window_manager,
        space_data=SimpleNamespace(
            camera=scene.camera,
            region_3d=SimpleNamespace(view_perspective="CAMERA"),
            shading=SimpleNamespace(type="RENDERED", use_compositor="CAMERA",
                                    use_scene_world_render=True, use_scene_lights_render=True),
        ),
    )
    panel = extension.BACKDROP_PT_Camera

    def draw():
        rows = []
        owner = SimpleNamespace(layout=Layout(rows), draw_gradient=panel.draw_gradient, draw_ramp=panel.draw_ramp)
        panel.draw(owner, context)
        return rows

    def button(action):
        return next(row for row in draw() if row[0] == "operator" and row[-1].action == action)

    assert bpy.ops.backdrop.apply_factory(key="mist") == {"FINISHED"}
    factory = extension.presets.BY_KEY["mist"]
    # Headless draw mocks only preview image IDs, never the button actions.
    extension.PREVIEWS = {look.key: SimpleNamespace(icon_id=i)
                          for i, look in enumerate(extension.presets.LOOKS, 100)}
    try:
        rows = draw()
        buttons = [row for row in rows if row[:2] == ("operator", "backdrop.apply_factory")]
        assert len(buttons) == 12 and {row[-1].key for row in buttons} == set(extension.presets.BY_KEY)
        assert all(row[4]["text"] and "icon_value" not in row[4] for row in buttons)
        thumbnails = [row for row in rows if row[0] == "thumbnail"]
        assert len(thumbnails) == 12 and all(row[2]["scale"] >= 3 for row in thumbnails)
        assert all("column" in row[1] for row in thumbnails)
        assert all(row[4]["emboss"] is False for row in buttons)
        context.region.width = 454
        wide = [row for row in draw() if row[0] == "thumbnail"]
        assert len(wide) == 12 and all(row[2]["scale"] >= 6.9 for row in wide)
        context.region.width = 260
        assert [row[-1].key for row in buttons if row[4]["depress"]] == ["mist"]
    finally:
        extension.PREVIEWS = None
    assert not any(row[0] in {"list", "panel"} for row in rows)
    primary = [row for row in rows if row[0] == "label" and row[-1].get("text") == "Ramp Presets"]
    assert len(primary) == 1 and primary[0][2]
    quiet = [row for row in rows if row[0] == "label" and row[-1].get("text") in {factory.name, factory.name_zh}]
    assert len(quiet) == 1 and not quiet[0][2] and "icon" not in quiet[0][-1]
    props = [row[1] for row in rows if row[0] == "prop"]
    assert props[-4:] == ["angle", "position", "width", "affect_object_lighting"]
    assert next(row for row in rows if row[:2] == ("prop", "affect_object_lighting"))[3]["text"] == "Effect Object"
    assert not {"background_style", "base_color", "edge_profile"} & set(props)
    assert not any(row[:2] == ("operator", "backdrop.light_source") for row in rows)

    extension.GALLERY_ITEMS = tuple(
        (look.key.upper(), look.name, look.name, 0, index)
        for index, look in enumerate(extension.presets.LOOKS, 1)
    )
    try:
        row = next(row for row in draw() if row[:2] == ("native_picker", "factory_gallery"))
        assert row[2]["show_labels"] and row[2]["scale_popup"] >= 5
        assert settings.factory_gallery == "MIST"
        settings.factory_gallery = "OCEAN"
        assert settings.chosen_factory == "ocean" and not extension.ramp_is_edited(settings)
        settings.position = .31
        assert extension.ramp_is_edited(settings)
        settings.factory_gallery = "OCEAN"
        assert not extension.ramp_is_edited(settings)
        settings.factory_gallery = "MIST"
    finally:
        extension.GALLERY_ITEMS = ()

    assert not button("SAVE")[3] and button("RESTORE")[3]
    assert bpy.ops.backdrop.custom_preset(action="SAVE", preset_name="Duplicates factory") == {"CANCELLED"}
    assert not settings.saved_presets
    settings.affect_object_lighting = True
    active_world = scene.world
    assert not button("SAVE")[3]
    settings.angle += .27
    assert button("SAVE")[3] and settings.chosen_factory == "mist"
    assert bpy.ops.backdrop.custom_preset(action="RESTORE") == {"FINISHED"}
    assert settings.enabled and settings.affect_object_lighting and scene.world == active_world
    assert settings.angle == extension.presets.values(factory)["angle"] and not button("SAVE")[3]

    settings.width = .55
    assert bpy.ops.backdrop.custom_preset(action="SAVE", preset_name="My Ramp") == {"FINISHED"}
    assert settings.chosen_custom == "My Ramp" and not button("SAVE")[3]
    rows = draw()
    assert any(row[:2] == ("menu", "BACKDROP_MT_saved_ramp") for row in rows)
    saved_menu = []
    extension.BACKDROP_MT_SavedRamp.draw(SimpleNamespace(layout=Layout(saved_menu)), context)
    apply = next(row[-1] for row in saved_menu if row[0] == "operator")
    assert apply.action == "APPLY" and apply.preset_name == "My Ramp"
    settings.width = .75
    assert button("SAVE")[3]
    assert bpy.ops.backdrop.custom_preset(action="RESTORE") == {"FINISHED"}
    assert settings.width == extension.presets.rna_float(.55) and not button("SAVE")[3]
    assert scene.world == active_world and settings.affect_object_lighting
    assert bpy.ops.backdrop.apply_factory(key="ocean") == {"FINISHED"}
    assert settings.chosen_custom == "" and settings.chosen_factory == "ocean"
    assert bpy.ops.backdrop.custom_preset(action=apply.action, preset_name=apply.preset_name) == {"FINISHED"}
    assert settings.chosen_custom == "My Ramp" and not button("SAVE")[3]
    settings.start = (.8, .4, .1)
    assert button("SAVE")[3]
    assert bpy.ops.backdrop.custom_preset(action="SAVE", preset_name="Second Ramp") == {"FINISHED"}
    assert len(settings.saved_presets) == 2 and settings.chosen_custom == "Second Ramp" and not button("SAVE")[3]

    # The chosen custom baseline and dirty state survive save/reopen independently of factory matching.
    settings.position = .65
    assert extension.ramp_is_edited(settings)
    with TemporaryDirectory(prefix="backdrop-preset-test-") as folder:
        path = str(Path(folder) / "saved.blend")
        assert bpy.ops.wm.save_as_mainfile(filepath=path) == {"FINISHED"}
        assert bpy.ops.wm.open_mainfile(filepath=path) == {"FINISHED"}
        scene = bpy.context.scene
        settings = scene.backdrop
        assert settings.chosen_custom == "Second Ramp" and extension.ramp_is_edited(settings)
        assert bpy.ops.backdrop.custom_preset(action="RESTORE") == {"FINISHED"}
        assert not extension.ramp_is_edited(settings)
    context.scene = scene
    context.space_data.camera = scene.camera

    # A pre-existing Light Field still has its own independent controls and can add a ramp.
    settings.unified_ramp = False
    settings.background_style = "LIGHT_FIELD"
    assert bpy.ops.backdrop.light_source(action="LOCAL") == {"FINISHED"}
    assert bpy.ops.backdrop.light_source(action="RAMP") == {"FINISHED"}
    assert any(row[:2] == ("menu", "BACKDROP_MT_light_field_more") for row in draw())
    print("DIRECT RAMP PRESETS PASS", flush=True)


if __name__ == "__main__":
    main()
