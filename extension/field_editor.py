"""Camera-frame guides and direct manipulation for the Backdrop sidebar."""

import math

import bpy
import gpu
from bpy.props import EnumProperty
from bpy.types import Menu, Operator, UIList
from bpy_extras.view3d_utils import location_3d_to_region_2d
from gpu_extras.batch import batch_for_shader
from mathutils import Vector

from . import compositor, light_field


EDITORS = {}


def available(context):
    scene = context.scene
    return bool(scene and scene.is_editable and scene.backdrop.enabled
                and (scene.backdrop.unified_ramp or scene.backdrop.background_style == "LIGHT_FIELD"))


class BACKDROP_OT_LightSource(Operator):
    bl_idname = "backdrop.light_source"
    bl_label = "Edit Light Sources"
    bl_options = {"REGISTER", "UNDO"}

    action: EnumProperty(items=(
        ("LOCAL", "Add Local Source", ""),
        ("RAMP", "Add Directional Ramp", ""),
        ("REMOVE", "Remove Selected Source", ""),
        ("UP", "Move Selected Source Up", ""),
        ("DOWN", "Move Selected Source Down", ""),
    ))

    @classmethod
    def poll(cls, context):
        return available(context)

    @classmethod
    def description(cls, _context, properties):
        return {
            "LOCAL": "Add a Soft Wash local source",
            "RAMP": "Add a directional ramp",
            "REMOVE": "Remove the selected source",
            "UP": "Move the selected source up",
            "DOWN": "Move the selected source down",
        }.get(properties.action, "")

    def execute(self, context):
        scene = context.scene
        settings = scene.backdrop
        sources = settings.light_sources
        if self.action == "RAMP" and settings.unified_ramp and settings.background_style == "GRADIENT":
            return {"CANCELLED"}
        if self.action in {"UP", "DOWN"}:
            index = settings.light_source_index
            destination = index + (-1 if self.action == "UP" else 1)
            if not (0 <= index < len(sources) and 0 <= destination < len(sources)):
                return {"CANCELLED"}
            sources.move(index, destination)
            settings.light_source_index = destination
        elif self.action == "REMOVE":
            index = settings.light_source_index
            if not 0 <= index < len(sources):
                return {"CANCELLED"}
            sources.remove(index)
            settings.light_source_index = max(0, min(index, len(sources) - 1))
        else:
            label = "Soft Wash" if self.action == "LOCAL" else "Directional Ramp"
            source = sources.add()
            source.name = label
            number = 2
            while sources.find(source.name) != len(sources) - 1:
                source.name = f"{label} {number}"
                number += 1
            settings.light_source_index = len(sources) - 1
            # New ramps also use Soft Wash if later switched to Local.
            # Preserve the legacy RNA default for old .blend files without a stored value.
            source.edge_profile = "WASH"
            if self.action == "LOCAL":
                source.shape = 0.35
                source.softness = 0.85
            else:
                source.kind = self.action
        compositor.sync(scene)
        return {"FINISHED"}


class BACKDROP_UL_LightSources(UIList):
    def draw_item(self, _context, layout, _data, item, _icon, _active_data, _active_property, _index):
        layout.prop(item, "name", text="", emboss=False, icon="SHADING_RENDERED" if item.kind == "LOCAL" else "IPO_LINEAR")


class BACKDROP_MT_LightFieldMore(Menu):
    bl_idname = "BACKDROP_MT_light_field_more"
    bl_label = "More Sources"

    def draw(self, _context):
        self.layout.operator("backdrop.light_source", text="Add Ramp", icon="IPO_LINEAR").action = "RAMP"


def draw_panel(layout, context, settings, *, washes_only=False):
    sources = settings.light_sources
    index = settings.light_source_index
    if washes_only:
        layout.label(text="Soft Washes")
    else:
        base = layout.column(align=True)
        base.use_property_split = True
        base.use_property_decorate = False
        base.prop(settings, "base_color")
        base.prop(settings, "base_brightness", text="Base Brightness")

    add = layout.row(align=True)
    add.operator("backdrop.light_source", text="Soft Wash", icon="ADD").action = "LOCAL"
    if not washes_only:
        add.menu(BACKDROP_MT_LightFieldMore.bl_idname, text="", icon="DOWNARROW_HLT")
    if not sources:
        return

    list_row = layout.row()
    list_row.template_list("BACKDROP_UL_LightSources", "source_order", settings, "light_sources",
                           settings, "light_source_index", rows=2, sort_lock=True)
    buttons = list_row.column(align=True)
    up = buttons.row(align=True)
    up.enabled = 0 < index < len(sources)
    up.operator("backdrop.light_source", text="", icon="TRIA_UP").action = "UP"
    down = buttons.row(align=True)
    down.enabled = 0 <= index < len(sources) - 1
    down.operator("backdrop.light_source", text="", icon="TRIA_DOWN").action = "DOWN"

    row = layout.row(align=True)
    editor_open = context.area.as_pointer() in EDITORS
    row.operator("backdrop.edit_light_field",
                 text="Close Frame Editor" if editor_open else "Edit in Camera Frame", icon="CAMERA_DATA")
    if not 0 <= index < len(sources):
        return
    row.operator("backdrop.light_source", text="", icon="REMOVE").action = "REMOVE"
    source = sources[index]
    controls = layout.column(align=True)
    controls.use_property_split = True
    controls.use_property_decorate = False
    controls.prop(source, "color")
    controls.prop(source, "brightness")
    if source.kind == "LOCAL":
        controls.prop(source, "softness", slider=True)

    header, geometry = layout.panel("backdrop_source_geometry", default_closed=True)
    header.label(text="Source Geometry")
    if geometry is None:
        return
    geometry.use_property_split = True
    geometry.use_property_decorate = False
    if not washes_only:
        geometry.prop(source, "kind")
    geometry.prop(source, "center", text="X", index=0)
    geometry.prop(source, "center", text="Y", index=1)
    geometry.prop(source, "angle")
    geometry.prop(source, "size", text="Width" if source.kind == "LOCAL" else "Transition Width", index=0)
    if source.kind == "LOCAL":
        geometry.prop(source, "size", text="Height", index=1)
        geometry.prop(source, "shape", slider=True)


class Frame:
    def __init__(self, scene, region, view):
        camera = scene.camera
        corners = [
            location_3d_to_region_2d(region, view.region_3d, camera.matrix_world @ corner)
            for corner in camera.data.view_frame(scene=scene)
        ]
        self.origin = Vector((min(point.x for point in corners), min(point.y for point in corners)))
        self.size = Vector((max(point.x for point in corners), max(point.y for point in corners))) - self.origin
        extent = light_field.frame_extent(scene)
        self.unit = Vector(tuple(length / factor for length, factor in zip(self.size, extent)))

    def center(self, source):
        return self.origin + Vector(tuple(value * length for value, length in zip(source.center, self.size)))

    def offset(self, delta):
        return Vector(tuple(value / length for value, length in zip(delta, self.size)))


class Guide:
    def __init__(self, frame, source):
        self.frame = frame
        self.center = frame.center(source)
        self.x_axis = Vector((math.cos(source.angle), math.sin(source.angle)))
        self.y_axis = Vector((-self.x_axis.y, self.x_axis.x))
        self.half_width = source.size[0] / 2
        self.half_height = source.size[1] / 2
        self.rotate_offset = 25 / min(frame.unit)
        self.grips = [("MOVE", self.center, (0, 0))]
        if source.kind == "RAMP":
            self.build_ramp()
        else:
            self.build_local(source)

    def point(self, x, y):
        offset = x * self.x_axis + y * self.y_axis
        return self.center + Vector(tuple(value * unit for value, unit in zip(offset, self.frame.unit)))

    def build_local(self, source):
        outline = []
        width, height = self.half_width, self.half_height
        shape = source.shape
        legacy = source.edge_profile == "LEGACY"
        if legacy:
            for step in range(64):
                angle = step * math.tau / 64
                x, y = math.cos(angle), math.sin(angle)
                radius = 1 / ((1 - shape) * max(abs(x), abs(y)) + shape)
                outline.append(self.point(width * x * radius, height * y * radius))
        else:
            (core_x, core_y), (radius_x, radius_y) = light_field.rounded_box(source.size, shape, wash=source.edge_profile == "WASH")
            for quadrant, (sign_x, sign_y) in enumerate(((1, 1), (-1, 1), (-1, -1), (1, -1))):
                for step in range(17):
                    angle = (quadrant + step / 16) * math.pi / 2
                    outline.append(self.point(
                        sign_x * core_x + radius_x * math.cos(angle),
                        sign_y * core_y + radius_y * math.sin(angle),
                    ))
        self.lines = list(zip(outline, outline[1:] + outline[:1]))
        rotate = self.point(0, height + self.rotate_offset)
        self.lines.append((self.point(0, height), rotate))
        self.grips.append(("ROTATE", rotate, (0, 0)))
        for x, y in ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (1, -1), (-1, 1), (1, 1)):
            border = 1 / (1 - shape + shape * math.hypot(x, y)) if legacy else 1
            self.grips.append(("SIZE", self.point(x * width * border, y * height * border), (x, y)))
            if not legacy and x and y and shape:
                corner = self.point(x * (core_x + radius_x / math.sqrt(2)),
                                    y * (core_y + radius_y / math.sqrt(2)))
                self.lines.append((corner, self.point(x * width, y * height)))

    def build_ramp(self):
        width = self.half_width
        tick = 30 / min(self.frame.unit)
        self.lines = [(self.point(x, -tick), self.point(x, tick)) for x in (-width, 0, width)]
        tip = self.point(width + self.rotate_offset, 0)
        self.lines += [
            (self.point(-width, 0), tip),
            (self.point(width + self.rotate_offset * 0.6, tick * 0.25), tip),
            (self.point(width + self.rotate_offset * 0.6, -tick * 0.25), tip),
        ]
        self.grips.append(("ROTATE", tip, (0, 0)))
        self.grips.extend(("SIZE", self.point(x * width, 0), (x, 0)) for x in (-1, 1))


class Drag:
    def __init__(self, source, index, guide, grip, mouse):
        self.source_id = source.as_pointer()
        self.index = index
        self.action, _, self.axes = grip
        self.guide = guide
        self.mouse = mouse
        self.center = tuple(source.center)
        self.size = tuple(source.size)
        self.angle = source.angle
        self.rotates_ramp = source.kind == "RAMP"

    def apply(self, source, mouse):
        frame = self.guide.frame
        if self.action == "MOVE":
            source.center = Vector(self.center) + frame.offset(mouse - self.mouse)
        elif self.action == "SIZE":
            delta = frame.offset(mouse - self.mouse)
            x, y = self.axes
            border = 1
            if x and y and source.edge_profile == "LEGACY":
                border = 1 / (1 - source.shape + source.shape * math.hypot(x, y))
            source.size = (
                self.size[0] + 2 * x * delta.dot(self.guide.x_axis) / border,
                self.size[1] + 2 * y * delta.dot(self.guide.y_axis) / border,
            )
        else:
            relative = frame.offset(mouse - self.guide.center)
            if relative.length > 1e-6:
                angle = math.atan2(relative.y, relative.x) - (0 if self.rotates_ramp else math.pi / 2)
                source.angle = math.atan2(math.sin(angle), math.cos(angle))

    def reset(self, source):
        if self.action == "MOVE":
            source.center = self.center
        elif self.action == "SIZE":
            source.size = self.size
        else:
            source.angle = self.angle


def draw_guides(frame, settings):
    shader = gpu.shader.from_builtin("UNIFORM_COLOR")

    def draw(primitive, points, color):
        vertices = list(points)
        if vertices:
            shader.bind()
            shader.uniform_float("color", color)
            batch_for_shader(shader, primitive, {"pos": vertices}).draw(shader)

    def square(center, radius):
        a, b, c, d = [center + Vector((x * radius, y * radius))
                      for x, y in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
        return a, b, c, a, c, d

    def grips(positions, color, radius):
        draw("TRIS", (vertex for point in positions for vertex in square(point, radius + 1)), (0, 0, 0, 1))
        draw("TRIS", (vertex for point in positions for vertex in square(point, radius)), color)

    active_index = settings.light_source_index
    inactive = [frame.center(source) for i, source in enumerate(settings.light_sources) if i != active_index]
    grips(inactive, (0.70, 0.75, 0.79, 1), 3)
    if active_index >= len(settings.light_sources):
        return
    guide = Guide(frame, settings.light_sources[active_index])
    lines = [point for line in guide.lines for point in line]
    gpu.state.line_width_set(3)
    draw("LINES", lines, (0, 0, 0, 1))
    gpu.state.line_width_set(1)
    highlight = (0.35, 0.82, 1, 1)
    draw("LINES", lines, highlight)
    grips([point for _, point, _ in guide.grips], highlight, 4)


class BACKDROP_OT_EditLightField(Operator):
    bl_idname = "backdrop.edit_light_field"
    bl_label = "Edit in Camera Frame"
    bl_description = "Drag centers to move, edge or corner handles to resize and the outer handle to rotate"

    @classmethod
    def poll(cls, context):
        return bool(available(context) and context.area and context.area.type == "VIEW_3D"
                    and context.scene.camera and context.scene.camera.type == "CAMERA")

    def invoke(self, context, _event):
        area = context.area
        self.area_id = area.as_pointer()
        if self.area_id in EDITORS:
            EDITORS[self.area_id].stop()
            area.tag_redraw()
            return {"FINISHED"}
        if bpy.ops.backdrop.camera_preview() != {"FINISHED"}:
            return {"CANCELLED"}
        self.scene_id = context.scene.as_pointer()
        self.drag = None
        self.handler = bpy.types.SpaceView3D.draw_handler_add(self.draw_overlay, (), "WINDOW", "POST_PIXEL")
        EDITORS[self.area_id] = self
        context.window_manager.modal_handler_add(self)
        area.tag_redraw()
        return {"RUNNING_MODAL"}

    def stop(self):
        if EDITORS.get(self.area_id) is self:
            del EDITORS[self.area_id]
        if self.handler is not None:
            bpy.types.SpaceView3D.draw_handler_remove(self.handler, "WINDOW")
            self.handler = None

    def frame(self, context, region):
        view = context.space_data
        if (context.scene.camera and view.camera == context.scene.camera
                and view.region_3d.view_perspective == "CAMERA" and region.width > 1 and region.height > 1):
            return Frame(context.scene, region, view)
        return None

    def draw_overlay(self):
        context = bpy.context
        if (context.area and context.area.as_pointer() == self.area_id
                and available(context) and context.scene.as_pointer() == self.scene_id):
            frame = self.frame(context, context.region)
            if frame is not None:
                draw_guides(frame, context.scene.backdrop)

    def cancel(self, _context):
        self.stop()

    def modal(self, context, event):
        area = context.area
        if (self.handler is None or area is None or area.type != "VIEW_3D" or area.as_pointer() != self.area_id
                or not available(context) or context.scene.as_pointer() != self.scene_id):
            self.stop()
            return {"CANCELLED"}
        region = next(region for region in area.regions if region.type == "WINDOW")
        settings = context.scene.backdrop
        sources = settings.light_sources
        mouse = Vector((event.mouse_x - region.x, event.mouse_y - region.y))
        frame = self.frame(context, region)
        if self.drag:
            index = self.drag.index
            if index >= len(sources) or sources[index].as_pointer() != self.drag.source_id:
                self.drag = None
            elif event.type == "MOUSEMOVE":
                self.drag.apply(sources[index], mouse)
                area.tag_redraw()
                return {"RUNNING_MODAL"}
            elif event.type == "ESC" and event.value == "PRESS":
                self.drag.reset(sources[index])
                self.drag = None
                area.tag_redraw()
                return {"RUNNING_MODAL"}
            elif event.type == "LEFTMOUSE" and event.value == "RELEASE":
                self.drag = None
                bpy.ops.ed.undo_push(message="Edit Backdrop Light Source")
                return {"RUNNING_MODAL"}
        if event.type == "ESC" and event.value == "PRESS":
            self.stop()
            area.tag_redraw()
            return {"FINISHED"}
        if frame is None or event.type != "LEFTMOUSE" or event.value != "PRESS":
            return {"PASS_THROUGH"}

        def hit_region(candidate):
            return (candidate.x <= event.mouse_x < candidate.x + candidate.width
                    and candidate.y <= event.mouse_y < candidate.y + candidate.height)

        # Blender keeps the invoking sidebar as the modal region. Hit-test the
        # actual window regions so the overlay leaves the sidebar and toolbar usable.
        if not hit_region(region) or any(hit_region(other) for other in area.regions if other != region):
            return {"PASS_THROUGH"}

        for index in sorted(range(len(sources)), key=lambda i: i != settings.light_source_index):
            source = sources[index]
            guide = Guide(frame, source)
            grips = guide.grips if index == settings.light_source_index else guide.grips[:1]
            grip = min(grips, key=lambda item: (mouse - item[1]).length)
            if (mouse - grip[1]).length <= 10:
                settings.light_source_index = index
                self.drag = Drag(source, index, guide, grip, mouse)
                area.tag_redraw()
                return {"RUNNING_MODAL"}
        return {"PASS_THROUGH"}


def close_editors():
    for editor in tuple(EDITORS.values()):
        editor.stop()


CLASSES = (
    BACKDROP_OT_LightSource, BACKDROP_UL_LightSources, BACKDROP_MT_LightFieldMore, BACKDROP_OT_EditLightField,
)
