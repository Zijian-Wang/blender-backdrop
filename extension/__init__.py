"""Backdrop for Blender 5.3."""

from contextlib import contextmanager
from math import radians
from pathlib import Path

import bpy
import bpy.utils.previews
from bpy.app.handlers import persistent
from bpy.props import (
    BoolProperty, CollectionProperty, EnumProperty, FloatProperty,
    FloatVectorProperty, IntProperty, PointerProperty, StringProperty,
)
from bpy.types import Operator, Panel, PropertyGroup, UIList
from bpy_extras.io_utils import ImportHelper

from . import compositor, environment, field_editor, light_field, presets


ENGINES = {"BLENDER_EEVEE", "CYCLES"}
BUS_OWNER = object()
PREVIEWS = None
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


def update_environment(settings, _context):
    scene = settings.id_data
    if settings.enabled and scene.as_pointer() not in BATCH_SCENES:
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


class BACKDROP_PG_FactoryCard(PropertyGroup):
    pass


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
    hdri_world: PointerProperty(type=bpy.types.World, options={"HIDDEN"})
    start: color_input("Start", presets.decode((248 / 255, 245 / 255, 237 / 255)))
    end: color_input("End", presets.decode((191 / 255, 197 / 255, 201 / 255)))
    middle: color_input("Middle", (0.55, 0.55, 0.55))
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
    mode: EnumProperty(
        name="Mode", items=(
            ("BACKGROUND", "Background Only", "Keep the scene World, illumination and reflections"),
            ("HDRI", "Background + HDRI", "Override the scene World with the selected environment"),
        ), default="BACKGROUND", update=update_environment, options=set(),
    )
    hdri_image: PointerProperty(
        name="Environment", type=bpy.types.Image,
        poll=lambda _self, image: image.source in {"FILE", "GENERATED"} and image.type == "IMAGE",
        update=update_environment, options=set(),
    )
    hdri_rotation: FloatProperty(
        name="Rotation", subtype="ANGLE", soft_min=-3.141593, soft_max=3.141593,
        description="Rotate the environment around world Z",
        update=update_environment, options=set(),
    )
    hdri_strength: FloatProperty(
        name="Strength", min=0, soft_max=4, default=1,
        description="Intensity of World lighting and reflections",
        update=update_environment, options=set(),
    )
    saved_presets: CollectionProperty(type=BACKDROP_PG_Preset)
    preset_index: IntProperty(default=0, min=0, options=set())
    factory_index: IntProperty(
        min=-1, max=len(presets.LOOKS) - 1, get=get_factory_index, set=set_factory_index,
        options={"HIDDEN", "SKIP_SAVE"},
    )


def apply_factory(scene, key):
    settings = scene.backdrop
    with batch(scene):
        settings.curve_key = key
        for field, value in presets.values(presets.BY_KEY[key]).items():
            setattr(settings, field, value)
    update_gradient(settings, None)


def save_preset(settings, name):
    entry = settings.saved_presets.add()
    entry.name = name
    entry.source_space = "scene_linear"
    entry.curve_key = settings.curve_key
    for field in ("start", "middle", "end", "use_middle", "angle", "position", "width"):
        setattr(entry, field, getattr(settings, field))
    settings.preset_index = len(settings.saved_presets) - 1


def apply_saved(scene, entry):
    if entry.source_space not in {"scene_linear", "sRGB"}:
        raise ValueError(f"Unsupported preset color space {entry.source_space}")
    settings = scene.backdrop
    with batch(scene):
        settings.curve_key = entry.curve_key
        for field in ("start", "middle", "end"):
            rgb = getattr(entry, field)
            setattr(settings, field, presets.decode(rgb, entry.source_space))
        for field in ("use_middle", "angle", "position", "width"):
            setattr(settings, field, getattr(entry, field))
    update_gradient(settings, None)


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
        settings.is_property_set(field) for field in presets.values(presets.BY_KEY["paper"])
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
            apply_factory(scene, "paper")
        else:
            compositor.sync(scene)
        environment.sync(scene)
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
    ))
    preset_name: StringProperty(name="Name")

    def invoke(self, context, _event):
        settings = context.scene.backdrop
        active = settings.saved_presets[settings.preset_index] if settings.preset_index < len(settings.saved_presets) else None
        if self.action == "SAVE":
            self.preset_name = ""
            return context.window_manager.invoke_props_dialog(self)
        if self.action == "RENAME" and active is not None:
            self.preset_name = active.name
            return context.window_manager.invoke_props_dialog(self)
        if self.action == "DELETE" and active is not None:
            return context.window_manager.invoke_confirm(self, _event)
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
                entry.name = name
        elif self.action == "APPLY":
            try:
                apply_saved(scene, entry)
            except ValueError as exc:
                self.report({"ERROR"}, str(exc))
                return {"CANCELLED"}
        else:
            entries.remove(index)
            settings.preset_index = max(0, min(index, len(entries) - 1))
        return {"FINISHED"}


class BACKDROP_OT_LoadHDRI(Operator, ImportHelper):
    bl_idname = "backdrop.open_hdri"
    bl_label = "Open HDRI"
    bl_options = {"REGISTER", "UNDO"}

    filter_glob: StringProperty(default="*.hdr;*.exr", options={"HIDDEN"})

    def execute(self, context):
        path = Path(bpy.path.abspath(self.filepath))
        if path.suffix.lower() not in {".hdr", ".exr"}:
            self.report({"ERROR"}, "Select a Radiance HDR or OpenEXR environment.")
            return {"CANCELLED"}
        try:
            context.scene.backdrop.hdri_image = bpy.data.images.load(str(path), check_existing=True)
        except RuntimeError as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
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
        card.scale_y = 0.40
        preview = PREVIEWS.get(look.key) if PREVIEWS is not None else None
        if preview is not None:
            card.template_icon(icon_value=preview.icon_id, scale=3.0)
        else:
            name = look.name_zh if bpy.app.translations.locale.startswith("zh") else look.name
            card.label(text=name, translate=False)

    def draw_filter(self, _context, _layout):
        pass


def draw_custom(layout, settings):
    header, body = layout.panel("backdrop_custom_presets", default_closed=True)
    header.label(text="Custom Presets")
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
        layout.prop(settings, "mode")
        sidebar_width = context.region.width / context.preferences.system.ui_scale
        view = context.space_data
        if (view.region_3d.view_perspective != "CAMERA" or view.shading.type != "RENDERED"
                or view.shading.use_compositor == "DISABLED" or not view.shading.use_scene_world_render
                or not view.shading.use_scene_lights_render or view.camera != scene.camera):
            layout.operator("backdrop.camera_preview", icon="CAMERA_DATA")
        effect = compositor.effect_for(scene)
        if effect is None or not (effect.enable_for_preview and effect.enable_for_render
                                  and scene.render.use_compositing and scene.render.film_transparent):
            layout.label(text="Check Scene Effects and Transparent Film.", icon="ERROR")
        if scene.sequence_editor and scene.render.use_sequencer and len(scene.sequence_editor.strips):
            layout.label(text="Sequencer output can override the camera.", icon="INFO")
        if any(item != effect for item in scene.compositor_effects):
            if len(settings.isolated_effects):
                layout.operator("backdrop.stack", text="Re-enable Existing Effects", icon="NODETREE")
            else:
                layout.label(text="Upstream effects must preserve alpha.", icon="INFO")
                layout.operator("backdrop.stack", icon="NODETREE")

        layout.prop(settings, "background_style", expand=True)
        if settings.background_style == "LIGHT_FIELD":
            field_editor.draw_panel(layout, context, settings)
        else:
            self.draw_gradient(layout, context, settings, sidebar_width)
        if settings.mode == "HDRI":
            self.draw_hdri(layout, settings, sidebar_width)
        if settings.background_style == "GRADIENT":
            draw_custom(layout, settings)
        layout.operator("backdrop.disable", icon="LOOP_BACK")

    @staticmethod
    def draw_gradient(layout, context, settings, sidebar_width):
        heading = layout.row()
        heading.label(text="Presets")
        if settings.factory_index >= 0:
            look = presets.LOOKS[settings.factory_index]
            name = look.name_zh if bpy.app.translations.locale.startswith("zh") else look.name
            selected = heading.row()
            selected.alignment = "RIGHT"
            selected.label(text=name, translate=False, icon="CHECKMARK")
        cards = context.window_manager.backdrop_factory_cards
        if len(cards):
            columns = 4 if sidebar_width >= 265 else 3 if sidebar_width >= 190 else 2
            rows = (len(cards) + columns - 1) // columns
            grid = layout.row(align=True)
            for index in range(columns):
                column = grid.column(align=True)
                column.scale_y = 2.5
                column.template_list(
                    "BACKDROP_UL_Factory", f"{columns}:{index}", context.window_manager,
                    "backdrop_factory_cards", settings, "factory_index", item_dyntip_propname="name",
                    rows=rows, maxrows=rows, sort_lock=True,
                )
        else:
            layout.label(text="Loading presets…")

        box = layout.box()
        box.label(text="Gradient")
        box.use_property_split = True
        box.use_property_decorate = False
        box.prop(settings, "start")
        box.prop(settings, "end")
        box.prop(settings, "use_middle")
        if settings.use_middle:
            box.prop(settings, "middle")
        box.prop(settings, "angle")
        box.prop(settings, "position", slider=True)
        box.prop(settings, "width", text="Width", slider=True)

    @staticmethod
    def draw_hdri(layout, settings, sidebar_width):
        box = layout.box()
        if sidebar_width < 265:
            box.label_multiline(text="Changes lighting and reflections.", icon="INFO", max_lines=2)
        else:
            box.label(text="Changes lighting and reflections.", icon="INFO")
        row = box.row(align=True)
        row.prop(settings, "hdri_image", text="")
        row.operator("backdrop.open_hdri", text="", icon="FILE_FOLDER")
        if settings.hdri_image and (sidebar_width < 265 or len(settings.hdri_image.name) > 24):
            box.label_multiline(text=settings.hdri_image.name, max_lines=3)
        if not settings.hdri_image:
            box.label(text="Choose an environment to replace the World.")
        controls = box.column()
        controls.enabled = settings.hdri_image is not None
        controls.prop(settings, "hdri_rotation")
        controls.prop(settings, "hdri_strength")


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
    on_output_change()


@persistent
def before_render(scene):
    sync_aspect(scene)


CLASSES = (
    BACKDROP_PG_FactoryCard, BACKDROP_PG_Preset, BACKDROP_PG_EffectState,
    light_field.BACKDROP_PG_LightSource, BACKDROP_PG_Scene,
    *field_editor.CLASSES,
    BACKDROP_OT_Enable, BACKDROP_OT_Disable, BACKDROP_OT_Stack, BACKDROP_OT_Preview,
    BACKDROP_OT_Factory, BACKDROP_OT_Preset, BACKDROP_OT_LoadHDRI, BACKDROP_UL_Factory, BACKDROP_PT_Camera,
)


def register():
    global PREVIEWS
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.backdrop = PointerProperty(type=BACKDROP_PG_Scene)
    bpy.types.WindowManager.backdrop_factory_cards = CollectionProperty(type=BACKDROP_PG_FactoryCard, options={"SKIP_SAVE"})
    if not bpy.app.background:
        bpy.app.timers.register(populate_factory_cards)
        PREVIEWS = bpy.utils.previews.new()
        directory = Path(__file__).with_name("thumbnails")
        for look in presets.LOOKS:
            image = directory / f"{look.key}.png"
            if image.is_file():
                PREVIEWS.load(look.key, str(image), "IMAGE")
    bpy.app.handlers.load_post.append(on_load)
    bpy.app.handlers.render_init.append(before_render)
    subscribe_output()


def unregister():
    global PREVIEWS
    field_editor.close_editors()
    bpy.app.handlers.render_init.remove(before_render)
    bpy.app.handlers.load_post.remove(on_load)
    bpy.msgbus.clear_by_owner(BUS_OWNER)
    if PREVIEWS is not None:
        bpy.utils.previews.remove(PREVIEWS)
        PREVIEWS = None
    if bpy.app.timers.is_registered(populate_factory_cards):
        bpy.app.timers.unregister(populate_factory_cards)
    del bpy.types.WindowManager.backdrop_factory_cards
    del bpy.types.Scene.backdrop
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
