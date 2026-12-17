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
    # Hidden from the panel. Stable enum values and the implicit LEGACY default
    # preserve scenes saved before Soft Wash (including missing ID properties).
    edge_profile: EnumProperty(
        name="Edge Profile", items=(
            ("LEGACY", "Original Inward", "Original inward falloff, retained for saved light fields"),
            ("OUTER", "Outer Feather", "Keep the full-strength outline and fade outward by distance"),
            ("GAUSSIAN", "Gaussian", "Blur the shape in both directions like a softbox"),
            ("WASH", "Soft Wash", "A broad, continuous glow that spreads beyond the shape guide"),
        ), default="LEGACY", options={"HIDDEN"}, update=update,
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
        name="Soft Edge", description="Transition width relative to the shorter side of the source",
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


def source_profile(source):
    if source.kind == "RAMP":
        return "RAMP"
    if source.edge_profile == "LEGACY":
        return "LOCAL"  # Keep the topology key of existing light fields.
    if source.edge_profile == "OUTER" and source.shape > 0.5:
        return "OUTER_ELLIPSE"
    return source.edge_profile


def topology(settings):
    return ";".join(source_profile(source) for source in settings.light_sources)


def rounded_box(size, shape, *, wash=False):
    """Return the rectangle core and the radii of its rounded corners."""
    half = tuple(side / 2 for side in size)
    if wash:
        return tuple(side * (1 - shape) for side in half), tuple(side * shape for side in half)
    small = min(half)
    circular = min(2 * shape, 1) * small
    stretch = max(2 * shape - 1, 0)
    radii = tuple(circular + stretch * (side - small) for side in half)
    return tuple(side - radius for side, radius in zip(half, radii)), radii


# Match the original cubic feather's 90–10 span along the short straight edge.
FEATHER_SPAN = 0.3042
GAUSSIAN_SPAN = 0.85  # 90–10 span of a three-sigma Gaussian, per kernel radius.
QUINTIC_SPAN = 0.5067
WASH_SPREAD = 1.25  # Gaussian half-weight distance per normalized half-size.


def field_inputs(scene, settings):
    def lit(color, scale):
        return tuple(channel * scale for channel in color)

    values = {"Frame": (*frame_extent(scene), 0), "Base": lit(settings.base_color, settings.base_brightness)}
    for index, source in enumerate(settings.light_sources, 1):
        prefix = f"Source {index}"
        values[f"{prefix} Center"] = (*source.center, 0)
        values[f"{prefix} X Axis"] = (math.cos(source.angle), math.sin(source.angle), 0)
        values[f"{prefix} RGB"] = lit(source.color, source.brightness)
        profile = source_profile(source)
        if profile in {"LOCAL", "RAMP"}:
            values[f"{prefix} Width"] = source.size[0]
        if profile == "LOCAL":
            values[f"{prefix} Height"] = source.size[1]
            values[f"{prefix} Shape"] = source.shape
            values[f"{prefix} Soft Edge"] = max(1e-6, source.softness)
        elif profile == "WASH":
            inner = 1 - source.softness
            radius = inner * source.shape
            values[f"{prefix} Half Size"] = (source.size[0] / 2, source.size[1] / 2, 1)
            values[f"{prefix} Core"] = (inner - radius, inner - radius, 0)
            values[f"{prefix} Radius"] = radius
            values[f"{prefix} Soft Edge"] = max(1e-8, WASH_SPREAD * source.softness)
        elif profile != "RAMP":
            core, radii = rounded_box(source.size, source.shape)
            values[f"{prefix} Core"] = (*core, 0)
            values[f"{prefix} Radii"] = (*radii, 1)
            span = FEATHER_SPAN * source.softness * min(source.size)
            values[f"{prefix} Soft Edge"] = span / (GAUSSIAN_SPAN if profile == "GAUSSIAN" else QUINTIC_SPAN)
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

    def legacy_weight(self, projected_x, projected_y, width, height, shape, soft_edge):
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

    def xy(self, x, y):
        node = self.node("ShaderNodeCombineXYZ", "Local XY")
        self.connect(x, node.inputs["X"])
        self.connect(y, node.inputs["Y"])
        return node.outputs[0]

    def length(self, vector):
        node = self.node("ShaderNodeVectorMath", "Euclidean length")
        node.operation = "LENGTH"
        self.connect(vector, node.inputs[0])
        return node.outputs["Value"]

    def elliptical_distance(self, q, radii, distance_ratio):
        # Project the outside point onto the ellipse using its Lagrange multiplier.
        # Newton starts at a lower bound and converges monotonically from below.
        squared = self.vector("MULTIPLY", radii, radii)
        numerator = self.vector("MULTIPLY", radii, q)
        bound = self.vector("SUBTRACT", numerator, squared)
        components = self.node("ShaderNodeSeparateXYZ", "Lower bound from each axis")
        self.connect(bound, components.inputs[0])
        lam = self.math("MAXIMUM", 0, self.math("MAXIMUM", *components.outputs[:2]))
        for _ in range(10):
            denom = self.vector("ADD", squared, self.xy(lam, lam))
            terms = self.vector("DIVIDE", numerator, denom)
            error = self.math("MAXIMUM", 0, self.math("SUBTRACT", self.vector("DOT_PRODUCT", terms, terms), 1))
            slope = self.vector("DOT_PRODUCT", terms, self.vector("DIVIDE", terms, denom))
            correction = self.math("DIVIDE", error, self.math("MULTIPLY", 2, slope))
            lam = self.math("ADD", lam, correction)
        denom = self.vector("ADD", squared, self.xy(lam, lam))
        projected = self.vector("MULTIPLY", radii, self.vector("DIVIDE", numerator, denom))
        outside = self.math("GREATER_THAN", distance_ratio, 1)
        return self.math("MULTIPLY", outside, self.length(self.vector("SUBTRACT", q, projected)))

    def wash_weight(self, x, y, half_size, core, radius, spread):
        absolute = self.xy(self.math("ABSOLUTE", x), self.math("ABSOLUTE", y))
        normalized = self.vector("DIVIDE", absolute, half_size)
        q = self.vector("MAXIMUM", self.vector("SUBTRACT", normalized, core), (0, 0, 0))
        distance = self.math("MAXIMUM", 0, self.math("SUBTRACT", self.length(q), radius))
        t = self.math("DIVIDE", distance, self.math("MAXIMUM", 1e-8, spread))
        # The squared distance gives a zero slope at the shoulder. Use a
        # Gaussian tail in source-relative units without sampling a raster.
        return self.math("POWER", 2, self.math("MULTIPLY", -1, self.math("MULTIPLY", t, t)),
                         label="Soft wash beyond the shape guide")

    def rounded_weight(self, x, y, core, radii, soft_edge, profile, image, frame):
        absolute = self.xy(self.math("ABSOLUTE", x), self.math("ABSOLUTE", y))
        q = self.vector("MAXIMUM", self.vector("SUBTRACT", absolute, core), (0, 0, 0),
                        label="Offset beyond the straight sides")
        if profile != "OUTER":
            safe_radii = self.vector("MAXIMUM", radii, (1e-8, 1e-8, 1))
            ratio = self.length(self.vector("DIVIDE", q, safe_radii))
        if profile == "GAUSSIAN":
            mask = self.math("LESS_THAN", ratio, 1, label="Rounded-rectangle binary mask")
            relative = self.vector("SCALE", self.vector("DIVIDE", (1, 1, 0), frame), soft_edge)
            pixels = self.node("CompositorNodeRelativeToPixel", "Use the full image's pixel scale")
            pixels.data_type = "VECTOR"
            pixels.reference_dimension = "PER_DIMENSION"
            self.connect(relative, pixels.inputs[0])
            self.connect(image, pixels.inputs["Image"])
            blur = self.node("CompositorNodeBlur", "Separable Gaussian on the shape mask")
            self.connect(mask, blur.inputs["Image"])
            self.connect(pixels.outputs[1], blur.inputs["Size"])
            blur.inputs["Type"].default_value = "Gaussian"
            return blur.outputs["Image"]

        if profile == "OUTER_ELLIPSE":
            distance = self.elliptical_distance(q, safe_radii, ratio)
        else:
            # Outside a circularly rounded rectangle the exact Euclidean SDF
            # is length(max(abs(point) - core, 0)) minus the circular radius.
            radius = self.vector("DOT_PRODUCT", radii, (1, 0, 0))
            distance = self.math("MAXIMUM", 0, self.math("SUBTRACT", self.length(q), radius))
        feather = self.node("ShaderNodeMapRange", "Quintic fade beyond the full-brightness outline")
        feather.interpolation_type = "SMOOTHERSTEP"
        self.connect(distance, feather.inputs["Value"])
        self.connect(self.math("MAXIMUM", 1e-8, soft_edge), feather.inputs["From Max"])
        feather.inputs["To Min"].default_value = 1
        feather.inputs["To Max"].default_value = 0
        return self.clamp(feather.outputs[0])

    def source(self, point, inputs, profile, index):
        prefix = f"Source {index}"
        center = inputs[f"{prefix} Center"]
        extent = inputs["Frame"]
        offset = self.vector("MULTIPLY", self.vector("SUBTRACT", point, center), extent,
                             label=f"{prefix} · Screen-space offset")
        axis_x = inputs[f"{prefix} X Axis"]
        x = self.vector("DOT_PRODUCT", offset, axis_x)
        if profile == "RAMP":
            weight = self.clamp(self.math("ADD", self.math("DIVIDE", x, inputs[f"{prefix} Width"]), 0.5,
                                          label="Linear ramp"))
        else:
            axis_y = self.vector("CROSS_PRODUCT", (0, 0, 1), axis_x)
            y = self.vector("DOT_PRODUCT", offset, axis_y)
            soft_edge = inputs[f"{prefix} Soft Edge"]
            if profile == "LOCAL":
                weight = self.legacy_weight(x, y, inputs[f"{prefix} Width"], inputs[f"{prefix} Height"],
                                            inputs[f"{prefix} Shape"], soft_edge)
            elif profile == "WASH":
                weight = self.wash_weight(x, y, inputs[f"{prefix} Half Size"], inputs[f"{prefix} Core"],
                                          inputs[f"{prefix} Radius"], soft_edge)
            else:
                weight = self.rounded_weight(x, y, inputs[f"{prefix} Core"], inputs[f"{prefix} Radii"],
                                             soft_edge, profile, inputs["Image"], extent)
        return weight, self.vector("SCALE", inputs[f"{prefix} RGB"], weight, label="Weighted scene-linear RGB")


def source_sockets(graph, settings):
    graph.socket("Frame", "NodeSocketVector")
    for index, source in enumerate(settings.light_sources, 1):
        prefix = f"Source {index}"
        for suffix in ("Center", "X Axis", "RGB"):
            graph.socket(f"{prefix} {suffix}", "NodeSocketVector")
        profile = source_profile(source)
        if profile == "RAMP":
            graph.socket(f"{prefix} Width", "NodeSocketFloat")
        elif profile == "LOCAL":
            for suffix in ("Width", "Height", "Shape", "Soft Edge"):
                graph.socket(f"{prefix} {suffix}", "NodeSocketFloat")
        elif profile == "WASH":
            for suffix in ("Core", "Half Size"):
                graph.socket(f"{prefix} {suffix}", "NodeSocketVector")
            for suffix in ("Radius", "Soft Edge"):
                graph.socket(f"{prefix} {suffix}", "NodeSocketFloat")
        else:
            for suffix in ("Core", "Radii"):
                graph.socket(f"{prefix} {suffix}", "NodeSocketVector")
            graph.socket(f"{prefix} Soft Edge", "NodeSocketFloat")


def blend_sources(graph, settings, inputs, background, *, y_offset=0):
    tree = graph.tree
    if len(settings.light_sources):
        coordinates = graph.node("CompositorNodeImageCoordinates", "Full camera image coordinates")
        graph.connect(inputs["Image"], coordinates.inputs["Image"])
        contributions = []
        for index, source in enumerate(settings.light_sources, 1):
            graph.cursor = 410, y_offset - 440 * (index - 1)
            contributions.append(graph.source(coordinates.outputs["Normalized"], inputs, source_profile(source), index))
        graph.cursor = max(node.location.x for node in tree.nodes) + 220, 130
        weight, color = contributions[0]
        for next_weight, next_color in contributions[1:]:
            weight = graph.math("ADD", weight, next_weight, label="Sum the influences")
            color = graph.vector("ADD", color, next_color, label="Sum the weighted colors")
        scale = graph.math("DIVIDE", 1, graph.math("MAXIMUM", 1, weight), label="Normalize overlapping sources")
        base_weight = graph.math("MAXIMUM", 0, graph.math("SUBTRACT", 1, weight), label="Uncovered background")
        background = graph.vector("ADD", graph.vector("SCALE", color, scale),
                                  graph.vector("SCALE", background, base_weight), label="Opaque light field")

    return background


def build_group(settings, tag):
    tree = bpy.data.node_groups.new("Backdrop · Light Field", "CompositorNodeTree")
    tree[tag] = VERSION
    tree[TOPOLOGY] = topology(settings)
    tree.allow_usage_in_scene_compositor_effect = True
    tree.description = "Weighted scene-linear light field behind the premultiplied scene image."
    graph = Graph(tree)
    graph.socket("Image", "NodeSocketColor")
    graph.socket("Base", "NodeSocketVector")
    source_sockets(graph, settings)
    graph.socket("Image", "NodeSocketColor", "OUTPUT")
    inputs = graph.node("NodeGroupInput", "Scene image and light field parameters").outputs

    background = blend_sources(graph, settings, inputs, inputs["Base"])
    over = graph.node("CompositorNodeAlphaOver", "Premultiplied foreground over the light field")
    graph.connect(background, over.inputs["Background"])
    graph.connect(inputs["Image"], over.inputs["Foreground"])
    output = graph.node("NodeGroupOutput", "Backdrop result")
    graph.connect(over.outputs[0], output.inputs["Image"])
    return tree
