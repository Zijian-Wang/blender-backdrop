"""Backdrop for Blender 5.3."""

from collections import OrderedDict
from contextlib import contextmanager
from math import cos, radians, sin
from pathlib import Path

import bpy
import bpy.utils.previews
from bpy.app.handlers import persistent
from bpy.props import (
    BoolProperty, CollectionProperty, EnumProperty, FloatProperty,
    FloatVectorProperty, IntProperty, PointerProperty, StringProperty,
)
from bpy.types import AddonPreferences, Menu, Operator, Panel, PropertyGroup, UIList

from . import compositor, environment, field_editor, light_field, presets


ENGINES = {"BLENDER_EEVEE", "CYCLES"}
BUS_OWNER = object()
PREVIEWS = None
CUSTOM_PREVIEW_KEYS = OrderedDict()
BATCH_SCENES = set()
OUTPUT_PROPERTIES = ("resolution_x", "resolution_y", "resolution_percentage", "pixel_aspect_x", "pixel_aspect_y")


@contextmanager
def batch(scene):
    """Coalesce a preset change into a single update of the scene effect."""
    pointer = scene.as_pointer()
    BATCH_SCENES.add(pointer)
    try:
        yield
    finally:
        BATCH_SCENES.remove(pointer)


def update_gradient(settings, _context):
    scene = settings.id_data
    if settings.enabled and scene.as_pointer() not in BATCH_SCENES:
        compositor.sync(scene)
        environment.sync(scene)


def color_input(name, default):
    return FloatVectorProperty(
        name=name, subtype="COLOR", size=3, min=0, max=presets.COLOR_MAX, soft_max=1, default=default,
        update=update_gradient, options=set(),
    )


def get_factory_index(settings):
    return presets.matching_index(settings)


def set_factory_index(settings, index):
    if settings.enabled and 0 <= index < len(presets.LOOKS):
        apply_factory(settings.id_data, presets.LOOKS[index].key)


# Enum callback strings must outlive widget construction.
GALLERY_ITEMS = ()

def gallery_items(_settings, _context):
    return GALLERY_ITEMS


def gallery_index(settings):
    key = presets.factory_tile_key(settings.chosen_factory or settings.curve_key)
    return next((index for index, look in enumerate(presets.LOOKS, 1) if look.key == key), 1)


def set_gallery_index(settings, index):
    if settings.enabled and 1 <= index <= len(presets.LOOKS):
        apply_factory(settings.id_data, presets.LOOKS[index - 1].key)


class BACKDROP_PG_FactoryCard(PropertyGroup):
    pass


class BACKDROP_PG_BrowserRow(PropertyGroup):
    factory_key: StringProperty(options={"SKIP_SAVE"})
    custom_name: StringProperty(options={"SKIP_SAVE"})


def choose_browser_row(catalog, context):
    scene = context.scene
    if scene is None or str(scene.session_uid) != catalog.name:
        return
    if not (0 <= catalog.active < len(catalog.rows) and unified_preview(scene.backdrop)):
        return
    row = catalog.rows[catalog.active]
    if row.factory_key in presets.BY_KEY:
        apply_factory(scene, row.factory_key)
    elif row.custom_name:
        entry = scene.backdrop.saved_presets.get(row.custom_name)
        if entry is not None and entry.source_space in {"scene_linear", "sRGB"}:
            apply_saved(scene, entry)


class BACKDROP_PG_BrowserCatalog(PropertyGroup):
    rows: CollectionProperty(type=BACKDROP_PG_BrowserRow, options={"SKIP_SAVE"})
    active: IntProperty(default=-1, min=-1, update=choose_browser_row, options={"SKIP_SAVE"})


class BACKDROP_AP_Preferences(AddonPreferences):
    bl_idname = __package__

    preset_layout: EnumProperty(
        name="Preset Browser",
        items=(("GRID", "Grid", "Large preview swatches"),
               ("LIST", "List", "Compact preview rows")),
        default="GRID",
    )

    def draw(self, _context):
        self.layout.prop(self, "preset_layout", expand=True)


class BACKDROP_PG_Preset(PropertyGroup):
    curve_key: StringProperty(options={"HIDDEN"})
    source_space: StringProperty(default="scene_linear")
    start: FloatVectorProperty(size=3)
    middle: FloatVectorProperty(size=3)
    end: FloatVectorProperty(size=3)
    use_middle: BoolProperty()
    angle: FloatProperty()
    position: FloatProperty()
    width: FloatProperty()


class BACKDROP_PG_EffectState(PropertyGroup):
    group: PointerProperty(type=bpy.types.NodeTree)
    preview: BoolProperty()
    render: BoolProperty()


class BACKDROP_PG_Scene(PropertyGroup):
    enabled: BoolProperty(options={"HIDDEN"})
    curve_key: StringProperty(options={"HIDDEN"})
    effect_name: StringProperty(options={"HIDDEN"})
    # Only freshly enabled scenes opt in. Existing .blends keep their prior path.
    unified_ramp: BoolProperty(options={"HIDDEN"})
    chosen_factory: StringProperty(options={"HIDDEN"})
    chosen_custom: StringProperty(options={"HIDDEN"})
    preset_detached: BoolProperty(options={"HIDDEN"})
    preset_page: IntProperty(min=0, options={"HIDDEN", "SKIP_SAVE"})
    factory_gallery: EnumProperty(
        name="Browse Presets", items=gallery_items, get=gallery_index, set=set_gallery_index,
        options={"SKIP_SAVE"},
    )
    background_style: EnumProperty(
        name="Background", items=(
            ("GRADIENT", "Gradient", "Use a Backdrop gradient and its presets"),
            ("LIGHT_FIELD", "Light Field", "Place color sources directly in the camera frame"),
        ), default="GRADIENT", update=update_gradient, options=set(),
    )
    gradient_group: PointerProperty(type=bpy.types.NodeTree, options={"HIDDEN"})
    base_color: light_field.color("Base Color", (0.022, 0.032, 0.053))
    base_brightness: light_field.brightness()
    light_sources: CollectionProperty(type=light_field.BACKDROP_PG_LightSource)
    light_source_index: IntProperty(name="Active Source", default=0, min=0, options=set())
    original_film: BoolProperty(options={"HIDDEN"})
    original_compositing: BoolProperty(options={"HIDDEN"})
    isolated_effects: CollectionProperty(type=BACKDROP_PG_EffectState)
    original_world: PointerProperty(type=bpy.types.World, options={"HIDDEN"})
    gradient_world: PointerProperty(type=bpy.types.World, options={"HIDDEN"})
    # Retain the old pointer only to release overrides in existing .blend files.
    hdri_world: PointerProperty(type=bpy.types.World, options={"HIDDEN"})
    start: color_input("Start", presets.decode((248 / 255, 245 / 255, 237 / 255)))
    middle: color_input("Middle", (0.55, 0.55, 0.55))
    end: color_input("End", presets.decode((191 / 255, 197 / 255, 201 / 255)))
    use_middle: BoolProperty(name="Middle Stop", update=update_gradient, options=set())
    angle: FloatProperty(
        name="Angle", subtype="ANGLE", default=radians(110), soft_min=-3.141593, soft_max=3.141593,
        description="Direction toward the end color, counterclockwise from the right",
        update=update_gradient, options=set(),
    )
    position: FloatProperty(
        name="Position", subtype="FACTOR", min=0, max=1, default=0.5,
        description="Center of the transition along the gradient axis",
        update=update_gradient, options=set(),
    )
    width: FloatProperty(
        name="Transition Width", subtype="FACTOR", min=0.01, max=2, soft_max=1, default=0.92,
        description="Length of the transition relative to the projected frame",
        update=update_gradient, options=set(),
    )
    affect_object_lighting: BoolProperty(
        name="Affect Object Lighting", default=False,
        description="Use the gradient as camera-aligned World lighting and reflections, keeping scene lights",
        update=update_gradient, options=set(),
    )
    saved_presets: CollectionProperty(type=BACKDROP_PG_Preset)
    preset_index: IntProperty(default=0, min=0, options=set())
    factory_index: IntProperty(
        min=-1, max=len(presets.LOOKS) - 1, get=get_factory_index, set=set_factory_index,
        options={"HIDDEN", "SKIP_SAVE"},
    )

    def gradient_stops(self):
        middle = self.middle if self.use_middle else tuple(
            (start + end) * 0.5 for start, end in zip(self.start, self.end)
        )
        return (*self.start, 1.0), (*middle, 1.0), (*self.end, 1.0)


RAMP_COLORS = ("start", "middle", "end")
RAMP_GEOMETRY = ("use_middle", "angle", "position", "width")


def unified_preview(settings):
    return settings.unified_ramp and settings.background_style == "GRADIENT"


def selected_ramp(settings):
    if settings.preset_detached:
        return None, None
    if settings.chosen_custom:
        entry = settings.saved_presets.get(settings.chosen_custom)
        if entry is not None:
            return entry, None
    return None, presets.BY_KEY.get(settings.chosen_factory or settings.curve_key)


def saved_values(entry):
    return {**{key: tuple(presets.rna_float(value) for value in presets.decode(getattr(entry, key), entry.source_space))
               for key in RAMP_COLORS},
            **{key: getattr(entry, key) for key in RAMP_GEOMETRY}}


def ramp_is_edited(settings):
    entry, look = selected_ramp(settings)
    if entry is None and look is None:
        return False
    original = saved_values(entry) if entry is not None else presets.values(look)
    curve_key = entry.curve_key if entry is not None else look.key
    return (settings.curve_key != curve_key
            or any(tuple(getattr(settings, key)) != original[key] for key in RAMP_COLORS)
            or any(getattr(settings, key) != original[key] for key in RAMP_GEOMETRY))


def ramp_can_save(settings):
    return settings.preset_detached or ramp_is_edited(settings)


def apply_factory(scene, key):
    settings = scene.backdrop
    if unified_preview(settings):
        settings.preset_detached = False
        settings.chosen_factory = key
        settings.chosen_custom = ""
    with batch(scene):
        settings.curve_key = key
        for field, value in presets.values(presets.BY_KEY[key]).items():
            setattr(settings, field, value)
    update_gradient(settings, None)
    refresh_browser_rows(scene)


def save_preset(settings, name):
    entry = settings.saved_presets.add()
    entry.name = name
    entry.source_space = "scene_linear"
    entry.curve_key = settings.curve_key
    for field in (*RAMP_COLORS, *RAMP_GEOMETRY):
        setattr(entry, field, getattr(settings, field))
    settings.preset_index = len(settings.saved_presets) - 1
    if unified_preview(settings):
        settings.preset_detached = False
        settings.chosen_custom = entry.name
        settings.chosen_factory = ""
    refresh_browser_rows(settings.id_data)


def apply_saved(scene, entry):
    if entry.source_space not in {"scene_linear", "sRGB"}:
        raise ValueError(f"Unsupported preset color space {entry.source_space}")
    settings = scene.backdrop
    if unified_preview(settings):
        settings.preset_detached = False
        settings.chosen_custom = entry.name
        settings.chosen_factory = ""
        settings.preset_index = settings.saved_presets.find(entry.name)
    with batch(scene):
        settings.curve_key = entry.curve_key
        for field, value in saved_values(entry).items():
            setattr(settings, field, value)
    update_gradient(settings, None)
    refresh_browser_rows(scene)


def restore_effects(scene):
    settings = scene.backdrop
    for state in settings.isolated_effects:
        effect = scene.compositor_effects.get(state.name)
        if effect is None or effect.node_group != state.group:
            matches = [item for item in scene.compositor_effects if item.node_group == state.group]
            effect = matches[0] if len(matches) == 1 else None
        if effect is not None:
            if state.preview and not effect.enable_for_preview:
                effect.enable_for_preview = True
            if state.render and not effect.enable_for_render:
                effect.enable_for_render = True
    settings.isolated_effects.clear()


def isolate_effects(scene, own_effect):
    for effect in scene.compositor_effects:
        if effect == own_effect or not (effect.enable_for_preview or effect.enable_for_render):
            continue
        entry = scene.backdrop.isolated_effects.add()
        entry.name = effect.name
        entry.group = effect.node_group
        entry.preview = effect.enable_for_preview
        entry.render = effect.enable_for_render
        effect.enable_for_preview = False
        effect.enable_for_render = False


def enable(scene, isolate=False):
    settings = scene.backdrop
    if settings.enabled:
        return
    first_use = not settings.is_property_set("enabled") and not any(
        settings.is_property_set(field) for field in presets.values(presets.BY_KEY[presets.DEFAULT_KEY])
    )
    previous = scene.compositor_effects.active
    tree = compositor.build_group()
    tree_name = tree.name
    effect = scene.compositor_effects.new("Backdrop")
    settings.effect_name = effect.name
    settings.original_film = scene.render.film_transparent
    settings.original_compositing = scene.render.use_compositing
    settings.enabled = True
    try:
        effect.node_group = tree
        if previous is not None:
            scene.compositor_effects.active = previous
        if isolate:
            isolate_effects(scene, effect)
        scene.render.film_transparent = True
        scene.render.use_compositing = True
        if first_use:
            if settings.background_style == "GRADIENT":
                settings.unified_ramp = True
            apply_factory(scene, presets.DEFAULT_KEY)
        else:
            update_gradient(settings, None)
    except Exception:
        disable(scene)
        remaining = bpy.data.node_groups.get(tree_name)
        if remaining is not None and remaining.users == 0:
            bpy.data.node_groups.remove(remaining)
        raise


def disable(scene):
    settings = scene.backdrop
    if not settings.enabled:
        return
    environment.release(scene)
    restore_effects(scene)
    effect = compositor.effect_for(scene)
    if effect is not None:
        tree = effect.node_group
        scene.compositor_effects.remove(effect)
        if tree.users == 0:
            bpy.data.node_groups.remove(tree)
    gradient = settings.gradient_group
    settings.gradient_group = None
    if gradient is not None and gradient.users == 0:
        bpy.data.node_groups.remove(gradient)
    scene.render.film_transparent = settings.original_film
    scene.render.use_compositing = settings.original_compositing
    settings.enabled = False
    settings.effect_name = ""


class BACKDROP_OT_Enable(Operator):
    bl_idname = "backdrop.enable"
    bl_label = "Enable Backdrop"
    bl_options = {"REGISTER", "UNDO"}

    stack: EnumProperty(name="Existing Compositor", items=(
        ("APPEND", "After Existing Effects", "Keep the effects active; their output must retain alpha"),
        ("ISOLATE", "Independent Backdrop Output", "Temporarily bypass the scene's other effects"),
    ))

    @classmethod
    def poll(cls, context):
        return bool(context.scene and not context.scene.backdrop.enabled
                    and context.scene.render.engine in ENGINES and context.scene.is_editable)

    def invoke(self, context, _event):
        if len(context.scene.compositor_effects):
            self.stack = "APPEND" if context.scene.render.use_compositing else "ISOLATE"
            return context.window_manager.invoke_props_dialog(self)
        return self.execute(context)

    def draw(self, _context):
        self.layout.label(text="An opaque effect can cover the gradient.", icon="INFO")
        self.layout.prop(self, "stack", expand=True)

    def execute(self, context):
        try:
            enable(context.scene, isolate=self.stack == "ISOLATE")
        except (RuntimeError, ValueError) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        return {"FINISHED"}


class BACKDROP_OT_Disable(Operator):
    bl_idname = "backdrop.disable"
    bl_label = "Disable and Restore"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return bool(context.scene and context.scene.backdrop.enabled and context.scene.is_editable)

    def execute(self, context):
        disable(context.scene)
        return {"FINISHED"}


class BACKDROP_OT_Stack(Operator):
    bl_idname = "backdrop.stack"
    bl_label = "Use Independent Backdrop Output"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        scene = context.scene
        effect = compositor.effect_for(scene)
        if not scene.backdrop.enabled or effect is None:
            return {"CANCELLED"}
        if len(scene.backdrop.isolated_effects):
            restore_effects(scene)
        else:
            isolate_effects(scene, effect)
        return {"FINISHED"}


def background_output_ready(scene, effect):
    return bool(effect is not None and effect.enable_for_preview and effect.enable_for_render
                and scene.render.use_compositing and scene.render.film_transparent)


class BACKDROP_OT_RepairOutput(Operator):
    bl_idname = "backdrop.repair_output"
    bl_label = "Restore Background"
    bl_description = ("Restore Film Transparent, compositing, and the Backdrop effect for preview and render. "
                      "Does not change the World or other effects")
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        scene = context.scene
        return bool(scene and scene.is_editable and scene.backdrop.enabled
                    and scene.render.engine in ENGINES)

    def execute(self, context):
        scene = context.scene
        settings = scene.backdrop
        effect = compositor.effect_for(scene)
        if effect is None:
            if any(item.node_group and item.node_group.get(compositor.TAG) in
                   (1, compositor.VERSION, light_field.VERSION, compositor.LAYERED_VERSION)
                   for item in scene.compositor_effects):
                self.report({"ERROR"}, "More than one Backdrop effect exists; could not identify the original.")
                return {"CANCELLED"}
            previous = scene.compositor_effects.active
            effect = scene.compositor_effects.new("Backdrop")
            effect.node_group = compositor.build_group()
            settings.effect_name = effect.name
            if previous is not None:
                scene.compositor_effects.active = previous
        compositor.sync(scene)
        effect.enable_for_preview = True
        effect.enable_for_render = True
        scene.render.use_compositing = True
        scene.render.film_transparent = True
        return {"FINISHED"}


class BACKDROP_OT_Preview(Operator):
    bl_idname = "backdrop.camera_preview"
    bl_label = "Open Rendered Camera Preview"
    bl_description = "Use the scene's render engine and native Camera compositor in this viewport"

    @classmethod
    def poll(cls, context):
        return bool(context.area and context.area.type == "VIEW_3D" and context.scene.camera
                    and context.scene.render.engine in ENGINES)

    def execute(self, context):
        view = context.space_data
        view.camera = context.scene.camera
        view.region_3d.view_perspective = "CAMERA"
        view.shading.use_compositor = "CAMERA"
        view.shading.use_scene_world_render = True
        view.shading.use_scene_lights_render = True
        view.shading.type = "RENDERED"
        return {"FINISHED"}


class BACKDROP_OT_Factory(Operator):
    bl_idname = "backdrop.apply_factory"
    bl_label = "Apply Factory Preset"
    bl_options = {"REGISTER", "UNDO"}

    key: StringProperty()

    @classmethod
    def description(cls, _context, properties):
        look = presets.BY_KEY.get(properties.key)
        return look.name if look is not None else cls.bl_label

    def execute(self, context):
        if self.key not in presets.BY_KEY or not context.scene.backdrop.enabled:
            return {"CANCELLED"}
        apply_factory(context.scene, self.key)
        return {"FINISHED"}


class BACKDROP_OT_Preset(Operator):
    bl_idname = "backdrop.custom_preset"
    bl_label = "Manage Backdrop Preset"
    bl_options = {"REGISTER", "UNDO"}

    action: EnumProperty(items=(
        ("SAVE", "Save As", ""), ("APPLY", "Apply", ""),
        ("RENAME", "Rename", ""), ("DELETE", "Delete", ""),
        ("RESTORE", "Restore Preset", ""),
    ))
    preset_name: StringProperty(name="Name")

    @classmethod
    def description(cls, _context, properties):
        name = properties.preset_name
        if name and properties.action == "APPLY":
            return f"Apply saved preset: {name}"
        if name and properties.action == "DELETE":
            return f"Delete saved preset: {name}"
        return "Manage saved Backdrop presets"

    def invoke(self, context, _event):
        settings = context.scene.backdrop
        active = settings.saved_presets[settings.preset_index] if settings.preset_index < len(settings.saved_presets) else None
        if self.action == "SAVE":
            if unified_preview(settings) and not ramp_can_save(settings):
                return {"CANCELLED"}
            self.preset_name = ""
            return context.window_manager.invoke_props_dialog(self)
        if self.action == "RENAME" and active is not None:
            self.preset_name = active.name
            return context.window_manager.invoke_props_dialog(self)
        if self.action == "DELETE":
            if self.preset_name:
                active = settings.saved_presets.get(self.preset_name)
            if active is None:
                return {"CANCELLED"}
            self.preset_name = active.name
            return context.window_manager.invoke_confirm(
                self, _event, title="Delete saved preset?", message=active.name,
            )
        return self.execute(context)

    def draw(self, _context):
        self.layout.prop(self, "preset_name")

    def execute(self, context):
        scene = context.scene
        settings = scene.backdrop
        if not settings.enabled:
            return {"CANCELLED"}
        index = settings.preset_index
        entries = settings.saved_presets
        entry = entries[index] if index < len(entries) else None
        if self.action == "RESTORE":
            entry, look = selected_ramp(settings)
            if entry is not None:
                try:
                    apply_saved(scene, entry)
                except ValueError as exc:
                    self.report({"ERROR"}, str(exc))
                    return {"CANCELLED"}
            elif look is not None:
                apply_factory(scene, look.key)
            else:
                return {"CANCELLED"}
            return {"FINISHED"}
        if self.action == "SAVE" and unified_preview(settings) and not ramp_can_save(settings):
            return {"CANCELLED"}
        if self.action in {"APPLY", "DELETE"} and self.preset_name:
            index = entries.find(self.preset_name)
            entry = entries[index] if index >= 0 else None
        if self.action != "SAVE" and entry is None:
            return {"CANCELLED"}
        if self.action in {"SAVE", "RENAME"}:
            name = self.preset_name.strip()
            if not name or any(
                item.name.casefold() == name.casefold()
                for offset, item in enumerate(entries) if self.action == "SAVE" or offset != index
            ):
                self.report({"ERROR"}, "Enter a unique, nonempty preset name.")
                return {"CANCELLED"}
            if self.action == "SAVE":
                save_preset(settings, name)
            else:
                was_active = settings.chosen_custom == entry.name
                entry.name = name
                if was_active:
                    settings.chosen_custom = name
        elif self.action == "APPLY":
            try:
                apply_saved(scene, entry)
            except ValueError as exc:
                self.report({"ERROR"}, str(exc))
                return {"CANCELLED"}
        else:
            if settings.chosen_custom == entry.name:
                settings.chosen_custom = ""
                settings.preset_detached = True
            entries.remove(index)
            settings.preset_index = max(0, min(index, len(entries) - 1))
        refresh_browser_rows(scene)
        return {"FINISHED"}


class BACKDROP_UL_Factory(UIList):
    def filter_items(self, _context, data, property_name):
        columns, column = map(int, self.list_id.split(":"))
        flags = [
            self.bitflag_filter_item if index % columns == column else 0
            for index in range(len(getattr(data, property_name)))
        ]
        return flags, []

    def draw_item(self, _context, layout, _data, _item, _icon, _active_data, _active_property, index):
        look = presets.LOOKS[index]
        card = layout.column(align=True)
        card.alignment = "CENTER"
        card.scale_y = 0.46
        preview = PREVIEWS.get(look.key) if PREVIEWS is not None else None
        if preview is not None:
            card.template_icon(icon_value=preview.icon_id, scale=2.35)
        else:
            name = look.name_zh if bpy.app.translations.locale.startswith("zh") else look.name
            card.label(text=name, translate=False)

    def draw_filter(self, _context, _layout):
        pass


class BACKDROP_MT_SavedRamp(Menu):
    bl_idname = "BACKDROP_MT_saved_ramp"
    bl_label = "Saved Presets"

    def draw(self, context):
        settings = context.scene.backdrop
        for entry in settings.saved_presets:
            button = self.layout.operator("backdrop.custom_preset", text=entry.name, translate=False)
            button.action = "APPLY"
            button.preset_name = entry.name


def browser_mode(context):
    addon = getattr(context.preferences, "addons", {}).get(__package__)
    return addon.preferences.preset_layout if addon else "GRID"


def preset_browser_items(settings):
    # The browser references the existing records; no second preset store.
    return [(look, None) for look in presets.LOOKS] + [(None, entry) for entry in settings.saved_presets]


def browser_tile_key(key):
    normalize = getattr(presets, "factory_tile_key", None)
    return normalize(key) if normalize else key


def active_tile(look, entry, selected_look, selected_entry):
    if entry is not None:
        return selected_entry == entry
    return selected_look is not None and browser_tile_key(selected_look.key) == look.key


def preset_name(look, entry):
    if entry is not None:
        return entry.name
    if look is not None:
        return look.name_zh if bpy.app.translations.locale.startswith("zh") else look.name
    return ""


def ramp_heading(settings):
    entry, look = selected_ramp(settings)
    name = preset_name(look, entry)
    if not name:
        return "Ramp Settings"
    dirty = " [*]" if ramp_is_edited(settings) else ""
    return f"Ramp Settings - {name}{dirty}"


def rgb_preview(value):
    value = max(0, min(1, value))
    return value * 12.92 if value <= 0.0031308 else 1.055 * value ** (1 / 2.4) - 0.055


def custom_preview(entry):
    if PREVIEWS is None:
        return None
    values = saved_values(entry)
    # Content-address the display cache, not the scene or name. Identical
    # looks share a preview, while edits/deletion never mutate saved presets.
    content = tuple(values[name] for name in (*RAMP_COLORS, *RAMP_GEOMETRY))
    key = f"custom:{content!r}"
    if key in CUSTOM_PREVIEW_KEYS:
        CUSTOM_PREVIEW_KEYS.move_to_end(key)
        return PREVIEWS[key]
    width, height = 96, 72
    start, middle, end = (values[k] for k in RAMP_COLORS)
    if not values["use_middle"]:
        middle = tuple((a + b) * 0.5 for a, b in zip(start, end))
    x = cos(values["angle"]) * width
    y = sin(values["angle"]) * height
    transition_width = max(0.01, values["width"])
    span = (abs(x) + abs(y)) * transition_width
    pixels = []
    for row in range(height):
        for col in range(width):
            offset = x * ((col + 0.5) / width - 0.5) + y * ((row + 0.5) / height - 0.5)
            f = max(0, min(1, offset / span + 0.5 - (values["position"] - 0.5) / transition_width))
            left, right, mix = (start, middle, f * 2) if f < 0.5 else (middle, end, f * 2 - 1)
            pixels.extend(rgb_preview(a + (b - a) * mix) for a, b in zip(left, right))
            pixels.append(1.0)
    preview = PREVIEWS.new(key)
    preview.image_size = (width, height)
    preview.image_pixels_float = pixels
    preview.icon_size = (width, height)
    preview.icon_pixels_float = pixels
    CUSTOM_PREVIEW_KEYS[key] = None
    if len(CUSTOM_PREVIEW_KEYS) > 64:
        old, _ = CUSTOM_PREVIEW_KEYS.popitem(last=False)
        del PREVIEWS[old]
    return preview


def preset_preview(look, entry):
    if PREVIEWS is None:
        return None
    if look is not None:
        return PREVIEWS.get(look.key)
    if entry.source_space in {"scene_linear", "sRGB"}:
        return custom_preview(entry)
    return None


def preset_button(layout, look, entry, active, icon=0):
    name = preset_name(look, entry)
    options = dict(text=name, translate=False, depress=active)
    if icon:
        options["icon_value"] = icon
    if entry is None:
        layout.operator("backdrop.apply_factory", **options).key = look.key
    else:
        button = layout.operator("backdrop.custom_preset", **options)
        button.action = "APPLY"
        button.preset_name = entry.name


def delete_preset_button(layout, entry):
    button = layout.operator("backdrop.custom_preset", text="", icon="TRASH", emboss=False)
    button.action = "DELETE"
    button.preset_name = entry.name


class BACKDROP_OT_BrowsePresets(Operator):
    bl_idname = "backdrop.browse_presets"
    bl_label = "Browse Backdrop Presets"
    bl_options = {"INTERNAL"}

    offset: IntProperty(min=-1, max=1)
    page_size: IntProperty(min=1, max=12)

    def execute(self, context):
        settings = context.scene.backdrop
        last = (len(preset_browser_items(settings)) - 1) // self.page_size
        settings.preset_page = max(0, min(last, min(settings.preset_page, last) + self.offset))
        if context.region:
            context.region.tag_redraw()
        return {"FINISHED"}


def refresh_browser_rows(scene=None):
    """Materialize only the list widget's row keys, in volatile WindowManager state."""
    scenes = (scene,) if scene is not None else tuple(bpy.data.scenes)
    for manager in bpy.data.window_managers:
        catalogs = manager.backdrop_browsers
        if scene is None:
            ids = {str(item.session_uid) for item in scenes}
            for index in range(len(catalogs) - 1, -1, -1):
                if catalogs[index].name not in ids:
                    catalogs.remove(index)
        for item in scenes:
            if not unified_preview(item.backdrop):
                continue
            key = str(item.session_uid)
            catalog = catalogs.get(key)
            if catalog is None:
                catalog = catalogs.add()
                catalog.name = key
            desired = [(look.key, "") for look in presets.LOOKS]
            desired.extend(("", entry.name) for entry in item.backdrop.saved_presets)
            keys = [(line.factory_key, line.custom_name) for line in catalog.rows]
            if keys != desired:
                catalog.rows.clear()
                for factory_key, custom_name in desired:
                    line = catalog.rows.add()
                    line.factory_key, line.custom_name = factory_key, custom_name
            entry, look = selected_ramp(item.backdrop)
            selected = (browser_tile_key(look.key) if look else "", entry.name if entry else "")
            active = desired.index(selected) if selected in desired else -1
            if catalog.active != active:
                # A programmatic sync must not impersonate a user selecting a row.
                catalog["active"] = active


def refresh_browser_timer():
    refresh_browser_rows()
    for manager in bpy.data.window_managers:
        for window in manager.windows:
            for area in window.screen.areas:
                if area.type == "VIEW_3D":
                    area.tag_redraw()
    return None


class BACKDROP_UL_PresetBrowser(UIList):
    def draw_item(self, context, layout, _catalog, item, _icon, _owner, _prop, _index):
        settings = context.scene.backdrop
        look = presets.BY_KEY.get(item.factory_key)
        entry = settings.saved_presets.get(item.custom_name) if item.custom_name else None
        if look is None and entry is None:
            return
        preview = preset_preview(look, entry)
        current_entry, current_look = selected_ramp(settings)
        row = layout.row(align=True)
        preset_button(row, look, entry, active_tile(look, entry, current_look, current_entry),
                      preview.icon_id if preview is not None else 0)
        if entry is not None:
            delete_preset_button(row, entry)

    def draw_filter(self, _context, _layout):
        pass


def draw_ramp_presets(layout, context, settings, sidebar_width):
    layout.label(text="Ramp Presets")
    active_custom, active_look = selected_ramp(settings)
    items = preset_browser_items(settings)
    columns = 3 if sidebar_width >= 225 else 2
    mode = browser_mode(context)
    if mode == "LIST":
        catalog = context.window_manager.backdrop_browsers.get(str(context.scene.session_uid))
        if catalog is None:
            if not bpy.app.timers.is_registered(refresh_browser_timer):
                bpy.app.timers.register(refresh_browser_timer, first_interval=0.0)
        else:
            layout.template_list("BACKDROP_UL_PresetBrowser", "ramps", catalog, "rows", catalog, "active",
                                 rows=9, maxrows=9, sort_lock=True)
        return active_custom is not None or active_look is not None
    page_size = columns * 3
    last = (len(items) - 1) // page_size
    page = min(settings.preset_page, last)
    visible = items[page * page_size:(page + 1) * page_size]
    if visible:
        # Full-size swatches keep the approved layout and caption treatment.
        scale = min(8.0, max(1.5, (sidebar_width - 35.0) / (20.0 * columns)))
        for offset in range(0, len(visible), columns):
            layout.separator(factor=max(0.0, scale * 0.22 - 0.24), type="SPACE")
            cells = layout.row(align=False)
            for column in range(columns):
                remaining = columns - column
                if remaining > 1:
                    split = cells.split(factor=1.0 / remaining, align=False)
                    tile = split.column(align=True)
                    cells = split.row(align=False)
                else:
                    tile = cells.column(align=True)
                if offset + column >= len(visible):
                    # Keep the same tile size on partly filled pages.
                    tile.label(text="")
                    continue
                look, entry = visible[offset + column]
                card = tile.column(align=True)
                preview = preset_preview(look, entry)
                if preview is not None:
                    thumb = card.row(align=True)
                    thumb.alignment = "CENTER"
                    thumb.scale_y = 0.92
                    thumb.template_icon(icon_value=preview.icon_id, scale=scale)
                action = card.row(align=True)
                action.scale_y = 0.82
                preset_button(action, look, entry, active_tile(look, entry, active_look, active_custom))
                if entry is not None:
                    delete_preset_button(action, entry)
    if last:
        nav = layout.row(align=True)
        for offset, icon, available in ((-1, "TRIA_LEFT", page > 0), (1, "TRIA_RIGHT", page < last)):
            cell = nav.row(align=True)
            cell.enabled = available
            action = cell.operator("backdrop.browse_presets", text="", icon=icon)
            action.offset = offset
            action.page_size = page_size
            if offset == -1:
                count = nav.row(align=True)
                count.alignment = "CENTER"
                count.label(text=f"{page + 1} / {last + 1}", translate=False)
    return active_custom is not None or active_look is not None


def draw_custom(layout, settings):
    header, body = layout.panel("backdrop_custom_presets", default_closed=True)
    header.label(text="Custom Ramp Presets" if settings.unified_ramp else "Custom Presets")
    if body is None:
        return
    if len(settings.saved_presets):
        body.template_list("UI_UL_list", "backdrop", settings, "saved_presets", settings, "preset_index", rows=2)
    row = body.row(align=True)
    row.operator("backdrop.custom_preset", text="Save As", icon="ADD").action = "SAVE"
    if len(settings.saved_presets) > settings.preset_index:
        row.operator("backdrop.custom_preset", text="Apply").action = "APPLY"
        row.operator("backdrop.custom_preset", text="", icon="GREASEPENCIL").action = "RENAME"
        row.operator("backdrop.custom_preset", text="", icon="TRASH").action = "DELETE"


class BACKDROP_PT_Camera(Panel):
    bl_label = "Backdrop"
    bl_idname = "BACKDROP_PT_camera"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Backdrop"

    def draw(self, context):
        scene = context.scene
        settings = scene.backdrop
        layout = self.layout
        if scene.render.engine not in ENGINES:
            layout.label(text="Choose EEVEE or Cycles.", icon="INFO")
        if not settings.enabled:
            layout.operator("backdrop.enable", icon="ADD")
            return
        sidebar_width = context.region.width / context.preferences.system.ui_scale
        view = context.space_data
        preview_active = (
            view.region_3d.view_perspective == "CAMERA" and view.shading.type == "RENDERED"
            and view.shading.use_compositor != "DISABLED" and view.shading.use_scene_world_render
            and view.shading.use_scene_lights_render and view.camera == scene.camera
        )
        effect = compositor.effect_for(scene)
        output_ready = background_output_ready(scene, effect)
        layout.operator("backdrop.camera_preview", text="Camera Preview",
                        icon="CHECKMARK" if preview_active and output_ready else "CAMERA_DATA")
        if not output_ready:
            layout.operator("backdrop.repair_output", icon="ERROR")
        if scene.sequence_editor and scene.render.use_sequencer and len(scene.sequence_editor.strips):
            layout.label(text="Sequencer output can override the camera.", icon="INFO")
        if any(item != effect for item in scene.compositor_effects):
            if len(settings.isolated_effects):
                layout.operator("backdrop.stack", text="Re-enable Existing Effects", icon="NODETREE")
            else:
                layout.label(text="Upstream effects must preserve alpha.", icon="INFO")
                layout.operator("backdrop.stack", icon="NODETREE")

        if unified_preview(settings):
            has_baseline = draw_ramp_presets(layout, context, settings, sidebar_width)
            self.draw_ramp(layout, settings)
            actions = layout.column(align=True)
            save = actions.row()
            save.enabled = ramp_can_save(settings)
            save.operator("backdrop.custom_preset", text="Save Preset As").action = "SAVE"
            restore = actions.row()
            restore.enabled = has_baseline
            restore.operator("backdrop.custom_preset", text="Restore Preset").action = "RESTORE"
            layout.operator("backdrop.disable", text="Disable Backdrop", emboss=False)
            return
        else:
            # Existing Gradient and Light Field files keep their saved mode and controls.
            layout.prop(settings, "background_style")
            if settings.background_style == "LIGHT_FIELD":
                field_editor.draw_panel(layout, context, settings)
            else:
                self.draw_gradient(layout, context, settings, sidebar_width)
                draw_custom(layout, settings)
        layout.operator("backdrop.disable", icon="LOOP_BACK")

    @staticmethod
    def draw_gradient(layout, context, settings, sidebar_width):
        heading, gallery = layout.panel("backdrop_gradient_presets", default_closed=False)
        heading.label(text="Ramp Presets" if settings.unified_ramp else "Presets")
        if settings.factory_index >= 0:
            look = presets.LOOKS[settings.factory_index]
            name = look.name_zh if bpy.app.translations.locale.startswith("zh") else look.name
            selected = heading.row()
            selected.alignment = "RIGHT"
            selected.label(text=name, translate=False, icon="CHECKMARK")
        cards = context.window_manager.backdrop_factory_cards
        if gallery is not None and len(cards):
            columns = 4 if sidebar_width >= 265 else 3 if sidebar_width >= 190 else 2
            rows = (len(cards) + columns - 1) // columns
            grid = gallery.row(align=True)
            for index in range(columns):
                column = grid.column(align=True)
                column.scale_y = 2.0
                column.template_list(
                    "BACKDROP_UL_Factory", f"{columns}:{index}", context.window_manager,
                    "backdrop_factory_cards", settings, "factory_index", item_dyntip_propname="name",
                    rows=rows, maxrows=rows, sort_lock=True,
                )
        elif gallery is not None:
            gallery.label(text="Loading presets…")

        BACKDROP_PT_Camera.draw_ramp(layout, settings)

    @staticmethod
    def draw_ramp(layout, settings):
        box = layout.box()
        if unified_preview(settings):
            box.label(text=ramp_heading(settings), translate=False)
        box.use_property_decorate = False
        for field in ("start", "middle", "end"):
            row = box.split(factor=0.45)
            if field == "middle":
                row.prop(settings, "use_middle")
            else:
                row.label(text=settings.bl_rna.properties[field].name)
            swatch = row.row()
            swatch.enabled = field != "middle" or settings.use_middle
            swatch.prop(settings, field, text="")
        box.use_property_split = True
        box.prop(settings, "angle")
        if unified_preview(settings):
            box.prop(settings, "position", slider=True)
            box.prop(settings, "width", text="Width", slider=True)
            box.prop(settings, "affect_object_lighting", text="Effect Object")
            return
        header, advanced = layout.panel("backdrop_gradient_advanced", default_closed=True)
        header.label(text="Advanced · Lighting" if settings.affect_object_lighting else "Advanced")
        if advanced is not None:
            advanced.use_property_split = True
            advanced.use_property_decorate = False
            advanced.prop(settings, "position", slider=True)
            advanced.prop(settings, "width", text="Width", slider=True)
            advanced.prop(settings, "affect_object_lighting",
                          text="Affect Object Lighting (Ramp)" if settings.unified_ramp else "Affect Object Lighting")


def sync_aspect(scene):
    if scene.is_editable and scene.backdrop.enabled:
        compositor.sync(scene)


def on_output_change():
    for scene in bpy.data.scenes:
        sync_aspect(scene)


def subscribe_output():
    bpy.msgbus.clear_by_owner(BUS_OWNER)
    for field in OUTPUT_PROPERTIES:
        bpy.msgbus.subscribe_rna(key=(bpy.types.RenderSettings, field), owner=BUS_OWNER,
                                 args=(), notify=on_output_change)


def populate_factory_cards():
    for manager in bpy.data.window_managers:
        cards = manager.backdrop_factory_cards
        chinese = bpy.app.translations.locale.startswith("zh")
        names = [look.name_zh if chinese else look.name for look in presets.LOOKS]
        if [card.name for card in cards] == names:
            continue
        cards.clear()
        for name in names:
            cards.add().name = name


@persistent
def on_load(_unused):
    field_editor.close_editors()
    subscribe_output()
    populate_factory_cards()
    refresh_browser_rows()
    on_output_change()
    restore_worlds()


@persistent
def after_undo(_unused):
    refresh_browser_rows()


@persistent
def before_render(scene):
    sync_aspect(scene)


CLASSES = (
    BACKDROP_AP_Preferences, BACKDROP_PG_FactoryCard, BACKDROP_PG_BrowserRow, BACKDROP_PG_BrowserCatalog,
    BACKDROP_PG_Preset, BACKDROP_PG_EffectState,
    light_field.BACKDROP_PG_LightSource, BACKDROP_PG_Scene,
    *field_editor.CLASSES,
    BACKDROP_OT_Enable, BACKDROP_OT_Disable, BACKDROP_OT_Stack, BACKDROP_OT_RepairOutput, BACKDROP_OT_Preview,
    BACKDROP_OT_Factory, BACKDROP_OT_Preset, BACKDROP_OT_BrowsePresets, BACKDROP_UL_Factory,
    BACKDROP_UL_PresetBrowser, BACKDROP_MT_SavedRamp, BACKDROP_PT_Camera,
)


def restore_worlds():
    for scene in bpy.data.scenes:
        if scene.is_editable:
            environment.sync(scene)


def register():
    global PREVIEWS, GALLERY_ITEMS
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.backdrop = PointerProperty(type=BACKDROP_PG_Scene)
    bpy.types.WindowManager.backdrop_factory_cards = CollectionProperty(type=BACKDROP_PG_FactoryCard, options={"SKIP_SAVE"})
    bpy.types.WindowManager.backdrop_browsers = CollectionProperty(type=BACKDROP_PG_BrowserCatalog, options={"SKIP_SAVE"})
    if not bpy.app.background:
        bpy.app.timers.register(refresh_browser_timer)
        bpy.app.timers.register(populate_factory_cards)
        bpy.app.timers.register(restore_worlds)
        PREVIEWS = bpy.utils.previews.new()
        directory = Path(__file__).with_name("thumbnails")
        for look in presets.LOOKS:
            image = directory / f"{presets.thumbnail_key(look.key)}.png"
            if image.is_file():
                PREVIEWS.load(look.key, str(image), "IMAGE")
        localized = bpy.app.translations.locale.startswith("zh")
        GALLERY_ITEMS = tuple(
            (look.key.upper(), look.name_zh if localized else look.name, look.name,
             PREVIEWS[look.key].icon_id if look.key in PREVIEWS else 0, index)
            for index, look in enumerate(presets.LOOKS, 1)
        )
    bpy.app.handlers.load_post.append(on_load)
    bpy.app.handlers.undo_post.append(after_undo)
    bpy.app.handlers.redo_post.append(after_undo)
    bpy.app.handlers.render_init.append(before_render)
    subscribe_output()


def unregister():
    global PREVIEWS, GALLERY_ITEMS
    field_editor.close_editors()
    bpy.app.handlers.render_init.remove(before_render)
    bpy.app.handlers.load_post.remove(on_load)
    bpy.app.handlers.undo_post.remove(after_undo)
    bpy.app.handlers.redo_post.remove(after_undo)
    bpy.msgbus.clear_by_owner(BUS_OWNER)
    if PREVIEWS is not None:
        bpy.utils.previews.remove(PREVIEWS)
        PREVIEWS = None
        CUSTOM_PREVIEW_KEYS.clear()
    GALLERY_ITEMS = ()
    if bpy.app.timers.is_registered(populate_factory_cards):
        bpy.app.timers.unregister(populate_factory_cards)
    if bpy.app.timers.is_registered(restore_worlds):
        bpy.app.timers.unregister(restore_worlds)
    for scene in bpy.data.scenes:
        if scene.is_editable and (scene.backdrop.gradient_world or scene.backdrop.hdri_world):
            environment.release(scene)
    if bpy.app.timers.is_registered(refresh_browser_timer):
        bpy.app.timers.unregister(refresh_browser_timer)
    del bpy.types.WindowManager.backdrop_browsers
    del bpy.types.WindowManager.backdrop_factory_cards
    del bpy.types.Scene.backdrop
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
