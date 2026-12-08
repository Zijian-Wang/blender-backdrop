"""Scene-local light field parameters and native compositor graph."""

import math

import bpy
from bpy.props import EnumProperty, FloatProperty, FloatVectorProperty
from bpy.types import PropertyGroup

from . import presets


VERSION = 3
TOPOLOGY = "backdrop_light_field_sources"


def update(settings, _context):
    from . import compositor

    scene = settings.id_data
    if scene.backdrop.enabled:
        compositor.sync(scene)


def color(name, default):
    return FloatVectorProperty(
        name=name, subtype="COLOR", size=3, min=0, max=presets.COLOR_MAX,
        soft_max=1, default=default, options=set(), update=update,
    )


def brightness():
    return FloatProperty(
        name="Brightness", description="Multiply the scene-linear RGB without changing influence",
        min=0, soft_max=4, default=1, options=set(), update=update,
    )


class BACKDROP_PG_LightSource(PropertyGroup):
    kind: EnumProperty(
        name="Type", items=(
            ("LOCAL", "Local Source", "A finite patch with an adjustable outline"),
            ("RAMP", "Directional Ramp", "A linear transition toward the arrow"),
        ), options=set(), update=update,
    )
    center: FloatVectorProperty(
        name="Center", description="Position in the camera frame from the lower left",
        size=2, default=(0.5, 0.5), soft_min=0, soft_max=1, options=set(), update=update,
    )
    size: FloatVectorProperty(
        name="Size", description="Full width and height in units of the frame's shorter side",
        size=2, default=(0.55, 0.35), min=0.005, soft_max=2, options=set(), update=update,
    )
    angle: FloatProperty(
        name="Angle", description="Counterclockwise from the right",
        subtype="ANGLE", soft_min=-math.pi, soft_max=math.pi, options=set(), update=update,
    )
    shape: FloatProperty(
        name="Roundness", description="Square corners at zero; an ellipse at one",
        subtype="FACTOR", min=0, max=1, default=0.65, options=set(), update=update,
    )
    softness: FloatProperty(
        name="Soft Edge", description="Fraction of the outline feathered inward",
        subtype="FACTOR", min=0, max=1, default=0.75, options=set(), update=update,
    )
    color: color("Color", (0.18, 0.42, 0.80))
    brightness: brightness()


def frame_extent(scene):
    render = scene.render
    size = (
        max(1, render.resolution_x * render.resolution_percentage // 100) * render.pixel_aspect_x,
        max(1, render.resolution_y * render.resolution_percentage // 100) * render.pixel_aspect_y,
    )
    return tuple(side / min(size) for side in size)


def topology(settings):
    return ";".join(source.kind for source in settings.light_sources)


def field_inputs(scene, settings):
    def lit(color, scale):
        return tuple(channel * scale for channel in color)

    values = {"Frame": (*frame_extent(scene), 0), "Base": lit(settings.base_color, settings.base_brightness)}
    for index, source in enumerate(settings.light_sources, 1):
        prefix = f"Source {index}"
        values[f"{prefix} Center"] = (*source.center, 0)
        values[f"{prefix} X Axis"] = (math.cos(source.angle), math.sin(source.angle), 0)
        values[f"{prefix} Width"] = source.size[0]
        values[f"{prefix} RGB"] = lit(source.color, source.brightness)
        if source.kind == "LOCAL":
            values[f"{prefix} Height"] = source.size[1]
            values[f"{prefix} Shape"] = source.shape
            values[f"{prefix} Soft Edge"] = max(1e-6, source.softness)
    return values


class Graph:
    """Wire the source masks out of the compositor's scalar and vector nodes."""

    def __init__(self, tree):
        self.tree = tree
        self.cursor = 0, 0

    def socket(self, name, kind, direction="INPUT"):
        return self.tree.interface.new_socket(name=name, in_out=direction, socket_type=kind)

    def node(self, kind, label):
        node = self.tree.nodes.new(kind)
        node.label = label
        node.location = self.cursor
        self.cursor = self.cursor[0] + 182, self.cursor[1]
        return node

    def connect(self, value, socket):
        if isinstance(value, bpy.types.NodeSocket):
            self.tree.links.new(value, socket)
        else:
            socket.default_value = value

    def math(self, operation, *values, label=""):
        node = self.node("ShaderNodeMath", label)
        node.operation = operation
        for value, socket in zip(values, node.inputs):
            self.connect(value, socket)
        return node.outputs[0]

    def vector(self, operation, first, second, label=""):
        node = self.node("ShaderNodeVectorMath", label)
        node.operation = operation
        self.connect(first, node.inputs[0])
        self.connect(second, node.inputs["Scale"] if operation == "SCALE" else node.inputs[1])
        return node.outputs["Value" if operation == "DOT_PRODUCT" else "Vector"]

    def clamp(self, factor):
        node = self.node("ShaderNodeClamp", "Clamp to 0–1")
        self.connect(factor, node.inputs["Value"])
        return node.outputs[0]

    def local_weight(self, point, axis_x, projected_x, width, height, shape, soft_edge):
        axis_y = self.vector("CROSS_PRODUCT", (0, 0, 1), axis_x)
        projected_y = self.vector("DOT_PRODUCT", point, axis_y)
        x = self.math("DIVIDE", self.math("MULTIPLY", projected_x, 2), width)
        y = self.math("DIVIDE", self.math("MULTIPLY", projected_y, 2), height)
        box = self.math("MAXIMUM", self.math("ABSOLUTE", x), self.math("ABSOLUTE", y), label="Rectangle distance")
        disk = self.math("SQRT", self.math("ADD", self.math("MULTIPLY", x, x), self.math("MULTIPLY", y, y)),
                         label="Ellipse distance")
        distance = self.math("MULTIPLY_ADD", self.math("SUBTRACT", disk, box), shape, box,
                             label="Interpolate the outline")
        t = self.clamp(self.math("DIVIDE", self.math("SUBTRACT", 1, distance), soft_edge))
        return self.math("MULTIPLY", self.math("MULTIPLY", t, t), self.math("MULTIPLY_ADD", -2, t, 3),
                         label="Smooth inward feather")

    def source(self, point, inputs, kind, index):
        prefix = f"Source {index}"
        center = inputs[f"{prefix} Center"]
        extent = inputs["Frame"]
        offset = self.vector("MULTIPLY", self.vector("SUBTRACT", point, center), extent,
                             label=f"{prefix} · Screen-space offset")
        axis_x = inputs[f"{prefix} X Axis"]
        x = self.vector("DOT_PRODUCT", offset, axis_x)
        width = inputs[f"{prefix} Width"]
        if kind == "RAMP":
            weight = self.clamp(self.math("ADD", self.math("DIVIDE", x, width), 0.5, label="Linear ramp"))
        else:
            weight = self.local_weight(offset, axis_x, x, width, inputs[f"{prefix} Height"],
                                       inputs[f"{prefix} Shape"], inputs[f"{prefix} Soft Edge"])
        return weight, self.vector("SCALE", inputs[f"{prefix} RGB"], weight, label="Weighted scene-linear RGB")


def build_group(settings, tag):
    tree = bpy.data.node_groups.new("Backdrop · Light Field", "CompositorNodeTree")
    tree[tag] = VERSION
    tree[TOPOLOGY] = topology(settings)
    tree.allow_usage_in_scene_compositor_effect = True
    tree.description = "Weighted scene-linear light field behind the premultiplied scene image."
    graph = Graph(tree)
    graph.socket("Image", "NodeSocketColor")
    graph.socket("Frame", "NodeSocketVector")
    graph.socket("Base", "NodeSocketVector")
    for index, source in enumerate(settings.light_sources, 1):
        prefix = f"Source {index}"
        for suffix in ("Center", "X Axis", "RGB"):
            graph.socket(f"{prefix} {suffix}", "NodeSocketVector")
        graph.socket(f"{prefix} Width", "NodeSocketFloat")
        if source.kind == "LOCAL":
            for suffix in ("Height", "Shape", "Soft Edge"):
                graph.socket(f"{prefix} {suffix}", "NodeSocketFloat")
    graph.socket("Image", "NodeSocketColor", "OUTPUT")
    inputs = graph.node("NodeGroupInput", "Scene image and light field parameters").outputs

    background = inputs["Base"]
    if len(settings.light_sources):
        coordinates = graph.node("CompositorNodeImageCoordinates", "Full camera image coordinates")
        graph.connect(inputs["Image"], coordinates.inputs["Image"])
        contributions = []
        for index, source in enumerate(settings.light_sources, 1):
            graph.cursor = 410, -440 * (index - 1)
            contributions.append(graph.source(coordinates.outputs["Normalized"], inputs, source.kind, index))
        graph.cursor = 5000, 130
        weight, color = contributions[0]
        for next_weight, next_color in contributions[1:]:
            weight = graph.math("ADD", weight, next_weight, label="Sum the influences")
            color = graph.vector("ADD", color, next_color, label="Sum the weighted colors")
        scale = graph.math("DIVIDE", 1, graph.math("MAXIMUM", 1, weight), label="Normalize overlapping sources")
        base_weight = graph.math("MAXIMUM", 0, graph.math("SUBTRACT", 1, weight), label="Uncovered background")
        background = graph.vector("ADD", graph.vector("SCALE", color, scale),
                                  graph.vector("SCALE", background, base_weight), label="Opaque light field")

    over = graph.node("CompositorNodeAlphaOver", "Premultiplied foreground over the light field")
    graph.connect(background, over.inputs["Background"])
    graph.connect(inputs["Image"], over.inputs["Foreground"])
    output = graph.node("NodeGroupOutput", "Backdrop result")
    graph.connect(over.outputs[0], output.inputs["Image"])
    return tree
