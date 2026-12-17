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

    def template_list(self, *args, **kwargs):
        self.calls.append(("list", args, kwargs))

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
        owner = SimpleNamespace(layout=Layout(rows), draw_ramp=panel.draw_ramp)
        panel.draw(owner, context)
        return rows

    def button(action):
        return next(row for row in draw() if row[0] == "operator" and row[-1].action == action)

    paper_key = getattr(extension.presets, "DEFAULT_KEY", "paper")
    assert bpy.ops.backdrop.apply_factory(key=paper_key) == {"FINISHED"}
    factory = extension.presets.BY_KEY[paper_key]
    # Headless draw mocks only preview image IDs, never the button actions.
    extension.PREVIEWS = {look.key: SimpleNamespace(icon_id=i)
                          for i, look in enumerate(extension.presets.LOOKS, 100)}
    try:
        rows = draw()
        buttons = [row for row in rows if row[:2] == ("operator", "backdrop.apply_factory")]
        assert len(buttons) == 9 and all(row[4]["text"] and "icon_value" not in row[4] for row in buttons)
        assert all(row[4].get("emboss", True) for row in buttons)
        thumbnails = [row for row in rows if row[0] == "thumbnail"]
        assert len(thumbnails) == 9 and all(row[2]["scale"] >= 3 for row in thumbnails)
        assert all("column" in row[1] for row in thumbnails)
        context.region.width = 454
        wide = [row for row in draw() if row[0] == "thumbnail"]
        assert len(wide) == 9 and all(row[2]["scale"] >= 6.9 for row in wide)
        context.region.width = 185
        assert len([row for row in draw() if row[0] == "thumbnail"]) == 6
        context.region.width = 260
        assert [row[-1].key for row in buttons if row[4]["depress"]] == [paper_key]
        assert bpy.ops.backdrop.browse_presets(offset=1, page_size=9) == {"FINISHED"}
        next_buttons = [row[-1].key for row in draw() if row[:2] == ("operator", "backdrop.apply_factory")]
        assert set(next_buttons) | {row[-1].key for row in buttons} == {look.key for look in extension.presets.LOOKS}
        assert len(next_buttons) == 3
        settings.preset_page = 0
    finally:
        extension.PREVIEWS = None
    assert not any(row[0] in {"list", "panel"} for row in rows)
    primary = [row for row in rows if row[0] == "label" and row[-1].get("text") == "Ramp Presets"]
    assert len(primary) == 1 and primary[0][2]
    label = lambda: [row[-1]["text"] for row in draw()
                     if row[0] == "label" and row[-1].get("text", "").startswith("Ramp Settings")]
    assert label() == ["Ramp Settings - Paper White"]
    assert not any(row[0] == "label" and row[-1].get("text") == "Paper White" for row in rows)
    props = [row[1] for row in rows if row[0] == "prop"]
    assert props[-4:] == ["angle", "position", "width", "affect_object_lighting"]
    assert next(row for row in rows if row[:2] == ("prop", "affect_object_lighting"))[3]["text"] == "Effect Object"
    assert not {"background_style", "base_color", "edge_profile"} & set(props)
    assert not any(row[:2] == ("operator", "backdrop.light_source") for row in rows)

    assert not button("SAVE")[3] and button("RESTORE")[3]
    assert bpy.ops.backdrop.custom_preset(action="SAVE", preset_name="Duplicates factory") == {"CANCELLED"}
    assert not settings.saved_presets
    settings.affect_object_lighting = True
    active_world = scene.world
    assert not button("SAVE")[3]
    settings.angle += .27
    assert button("SAVE")[3] and settings.chosen_factory == paper_key
    assert label() == ["Ramp Settings - Paper White [*]"]
    assert bpy.ops.backdrop.custom_preset(action="RESTORE") == {"FINISHED"}
    assert settings.enabled and settings.affect_object_lighting and scene.world == active_world
    assert settings.angle == extension.presets.values(factory)["angle"] and not button("SAVE")[3]
    assert label() == ["Ramp Settings - Paper White"]

    settings.width = .55
    assert bpy.ops.backdrop.custom_preset(action="SAVE", preset_name="My Ramp") == {"FINISHED"}
    assert settings.chosen_custom == "My Ramp" and not button("SAVE")[3]
    assert label() == ["Ramp Settings - My Ramp"]
    settings.preset_page = 1
    apply = button("APPLY")[-1]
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

    # Large, mixed catalog. Page navigation cannot change the current selection.
    for i in range(40):
        settings.width = .26 + .01 * i
        assert bpy.ops.backdrop.custom_preset(action="SAVE", preset_name=f"Saved Ramp {i:02d}") == {"FINISHED"}
    visible_keys = []
    page_counts = []
    for page in range(6):
        settings.preset_page = page
        ops = [row[-1] for row in draw() if row[:2] == ("operator", "backdrop.apply_factory")
               or (row[:2] == ("operator", "backdrop.custom_preset") and row[-1].action == "APPLY")]
        page_counts.append(len(ops))
        visible_keys.extend(op.key or op.preset_name for op in ops)
    assert page_counts == [9, 9, 9, 9, 9, 9], page_counts
    assert len(set(visible_keys)) == len(visible_keys) == 54
    assert settings.chosen_custom == "Saved Ramp 39"
    context.preferences.addons = {extension.__package__: SimpleNamespace(preferences=SimpleNamespace(preset_layout="LIST"))}
    native = next(row for row in draw() if row[0] == "list")
    assert native[1][0] == "BACKDROP_UL_PresetBrowser"
    assert native[2]["rows"] == native[2]["maxrows"] == 9
    catalog = native[1][2]
    assert len(catalog.rows) == 54 and catalog.active == 53
    catalog.active = 0
    assert settings.chosen_factory == extension.presets.LOOKS[0].key and not settings.chosen_custom
    catalog.active = 52
    assert settings.chosen_custom == "Saved Ramp 38"
    extension.PREVIEWS = bpy.utils.previews.new()
    try:
        preview = extension.custom_preview(settings.saved_presets["Saved Ramp 38"])
        assert tuple(preview.image_size) == (96, 72)
        assert sum(preview.image_pixels_float[:12]) > 0
        assert extension.custom_preview(settings.saved_presets["Saved Ramp 38"]) == preview
    finally:
        bpy.utils.previews.remove(extension.PREVIEWS)
        extension.PREVIEWS = None
        extension.CUSTOM_PREVIEW_KEYS.clear()
    assert bpy.ops.backdrop.custom_preset(action="DELETE", preset_name="Paper White") == {"CANCELLED"}
    assert bpy.ops.backdrop.custom_preset(action="DELETE", preset_name="Saved Ramp 00") == {"FINISHED"}
    assert settings.chosen_custom == "Saved Ramp 38" and len(catalog.rows) == 53
    assert bpy.ops.backdrop.custom_preset(action="DELETE", preset_name="Saved Ramp 38") == {"FINISHED"}
    assert len(catalog.rows) == 52 and catalog.active == -1
    assert label() == ["Ramp Settings"] and button("SAVE")[3] and not button("RESTORE")[3]
    assert bpy.ops.backdrop.custom_preset(action="APPLY", preset_name="Second Ramp") == {"FINISHED"}
    context.preferences.addons = {}
    assert label() == ["Ramp Settings - Second Ramp"]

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
        assert len(settings.saved_presets) == 40
        assert not settings.saved_presets.get("Saved Ramp 00")
        assert len(bpy.context.window_manager.backdrop_browsers[str(scene.session_uid)].rows) == 52
        assert bpy.ops.backdrop.custom_preset(action="RESTORE") == {"FINISHED"}
        assert not extension.ramp_is_edited(settings)
    context.scene = scene
    context.window_manager = bpy.context.window_manager
    context.space_data.camera = scene.camera

    # Older Gradient files also open directly in the Ramp UI, with no change to a saved color.
    settings.unified_ramp = False
    original_color = tuple(settings.start)
    assert label() == ["Ramp Settings - Second Ramp"]
    assert tuple(settings.start) == original_color
    assert not any(row[:2] == ("prop", "background_style") for row in draw())

    # Older Light Field still opens without changing its appearance or deleting sources.
    settings.background_style = "LIGHT_FIELD"
    assert bpy.ops.backdrop.light_source(action="LOCAL") == {"FINISHED"}
    assert bpy.ops.backdrop.light_source(action="RAMP") == {"FINISHED"}
    rows = draw()
    assert any(row[:2] == ("operator", "backdrop.use_ramp") for row in rows)
    assert not any(row[0] in {"menu", "list"} or row[:2] in {
        ("operator", "backdrop.light_source"), ("prop", "background_style")
    } for row in rows)
    with TemporaryDirectory(prefix="backdrop-legacy-field-") as folder:
        path = str(Path(folder) / "legacy.blend")
        assert bpy.ops.wm.save_as_mainfile(filepath=path) == {"FINISHED"}
        assert bpy.ops.wm.open_mainfile(filepath=path) == {"FINISHED"}
        settings = bpy.context.scene.backdrop
        assert settings.background_style == "LIGHT_FIELD" and len(settings.light_sources) == 2
        assert bpy.ops.backdrop.use_ramp() == {"FINISHED"}
        assert settings.background_style == "GRADIENT" and len(settings.light_sources) == 2
        assert tuple(settings.start) == original_color
    print("DIRECT RAMP PRESETS PASS", flush=True)


if __name__ == "__main__":
    main()
