"""Native screen-space gradient and the scene's Backdrop effect."""

import math

import bpy

from . import light_field, presets


TAG = "backdrop_graph_version"
VERSION = 2
LAYERED_VERSION = 4


def effect_for(scene):
    settings = scene.backdrop
    candidates = [
        effect for effect in scene.compositor_effects
        if effect.node_group and effect.node_group.get(TAG) in (1, VERSION, light_field.VERSION, LAYERED_VERSION)
    ]
    return next((effect for effect in candidates if effect.name == settings.effect_name),
                candidates[0] if len(candidates) == 1 else None)


def build_group(wash_settings=None):
    layered = wash_settings is not None
    tree = bpy.data.node_groups.new("Backdrop · Ramp and Washes" if layered else "Backdrop · Gradient",
                                   "CompositorNodeTree")
    tree[TAG] = LAYERED_VERSION if layered else VERSION
    if layered:
        tree[light_field.TOPOLOGY] = light_field.topology(wash_settings)
    tree.allow_usage_in_scene_compositor_effect = True
    tree.description = "Linear scene-color gradient behind the premultiplied image."

    def socket(name, kind, default=None):
        item = tree.interface.new_socket(name=name, in_out="INPUT", socket_type=kind)
        if default is not None:
            item.default_value = default

    socket("Image", "NodeSocketColor")
    socket("Direction", "NodeSocketVector", (1, 0, 0))
    socket("Offset", "NodeSocketFloat", 0.0)
    for name, value in (("Start", 0.8), ("Middle", 0.5), ("End", 0.2)):
        socket(name, "NodeSocketColor", (value, value, value, 1))
    socket("Curve Influence", "NodeSocketFloat", 0.0)
    wash_graph = light_field.Graph(tree) if layered else None
    if layered:
        light_field.source_sockets(wash_graph, wash_settings)
    tree.interface.new_socket(name="Image", in_out="OUTPUT", socket_type="NodeSocketColor")
    links = tree.links

    def node(kind, label, x, y):
        item = tree.nodes.new(kind)
        item.label = label
        item.location = (x, y)
        return item

    source = node("NodeGroupInput", "Scene image and Backdrop parameters", 0, 100)
    coords = node("CompositorNodeImageCoordinates", "Full image coordinates", 230, 120)
    links.new(source.outputs["Image"], coords.inputs["Image"])
    projection = node("ShaderNodeVectorMath", "Project onto the gradient axis", 440, 120)
    projection.operation = "DOT_PRODUCT"
    links.new(coords.outputs["Normalized"], projection.inputs[0])
    links.new(source.outputs["Direction"], projection.inputs[1])

    def factor(label, x, y, value, operation, second, third=None):
        item = node("ShaderNodeMath", label, x, y)
        item.operation = operation
        links.new(value, item.inputs[0])
        item.inputs[1].default_value = second
        if third is not None:
            item.inputs[2].default_value = third
        return item

    translate = factor("Position the transition", 640, 120, projection.outputs["Value"], "ADD", 0)
    links.new(source.outputs["Offset"], translate.inputs[1])
    first_factor = factor("Start to middle", 840, 120, translate.outputs[0], "MULTIPLY", 2)
    last_factor = factor("Middle to end", 840, -90, translate.outputs[0], "MULTIPLY_ADD", 2, -1)

    def mix(label, x, y, fac, a, b):
        item = node("ShaderNodeMix", label, x, y)
        item.data_type = "RGBA"
        item.clamp_factor = True
        color_a, color_b = [value for value in item.inputs if value.enabled and value.type == "RGBA"]
        links.new(fac, item.inputs[0])
        links.new(a, color_a)
        links.new(b, color_b)
        return next(value for value in item.outputs if value.enabled)

    first = mix("First half", 1040, 120, first_factor.outputs[0], source.outputs["Start"], source.outputs["Middle"])
    gradient = mix("Second half", 1240, 120, last_factor.outputs[0], first, source.outputs["End"])
    # The residual contains signed scene-linear RGB. Store it with a bias in
    # the nonnegative ramp elements, then remove that bias before compositing.
    profile = node("ShaderNodeValToRGB", "AgX display-curve correction", 1040, -330)
    profile.name = "Backdrop Curve"
    links.new(translate.outputs[0], profile.inputs["Fac"])
    unpack = node("ShaderNodeVectorMath", "Recover signed RGB correction", 1280, -320)
    unpack.name = "Backdrop Bias"
    unpack.operation = "SUBTRACT"
    links.new(profile.outputs["Color"], unpack.inputs[0])
    scale = node("ShaderNodeVectorMath", "Taper correction for custom colour edits", 1470, -240)
    scale.operation = "SCALE"
    links.new(unpack.outputs["Vector"], scale.inputs[0])
    links.new(source.outputs["Curve Influence"], scale.inputs["Scale"])
    combine = node("ShaderNodeVectorMath", "Calibrated scene-linear gradient", 1660, 130)
    combine.operation = "ADD"
    links.new(gradient, combine.inputs[0])
    links.new(scale.outputs["Vector"], combine.inputs[1])
    background = combine.outputs["Vector"]
    if layered:
        wash_graph.cursor = (230, -660)
        background = light_field.blend_sources(wash_graph, wash_settings, source.outputs, background, y_offset=-660)
    over = node("CompositorNodeAlphaOver", "Premultiplied foreground over opaque gradient", 1870, 120)
    links.new(background, over.inputs["Background"])
    links.new(source.outputs["Image"], over.inputs["Foreground"])
    output = node("NodeGroupOutput", "Backdrop result", 2080, 120)
    links.new(over.outputs[0], output.inputs["Image"])
    return tree


def set_inputs(effect, values):
    updated = False
    for socket in effect.node_group.interface.items_tree:
        if socket.item_type != "SOCKET" or socket.in_out != "INPUT" or socket.name not in values:
            continue
        target = getattr(effect.properties.inputs, socket.identifier)
        value = values[socket.name]
        previous = target.value
        if isinstance(value, tuple):
            differs = any(abs(left - right) > 1e-7 for left, right in zip(previous, value))
        else:
            differs = abs(previous - value) > 1e-7
        if differs:
            target.value = value
            updated = True
    return updated


def gradient_inputs(scene, settings):
    render = scene.render
    # Blender truncates integer sizes when applying the output percentage.
    width = max(1, render.resolution_x * render.resolution_percentage // 100)
    height = max(1, render.resolution_y * render.resolution_percentage // 100)
    x = math.cos(settings.angle) * width * render.pixel_aspect_x
    y = math.sin(settings.angle) * height * render.pixel_aspect_y
    span = abs(x) + abs(y)
    x /= span * settings.width
    y /= span * settings.width
    start, middle, end = settings.gradient_stops()
    return {
        "Direction": (x, y, 0.0),
        "Offset": 0.5 - 0.5 * (x + y) - (settings.position - 0.5) / settings.width,
        "Start": start,
        "Middle": middle,
        "End": end,
    }


def configure_curve(effect, look, anchors):
    tree = effect.node_group
    # Legacy groups remain intact on open. Upgrade only after a factory curve is applied.
    if tree.get(TAG) == 1:
        prior = tree
        tree = build_group()
        effect.node_group = tree
        if prior.users == 0:
            bpy.data.node_groups.remove(prior)
    # Scene copies can share the same effect graph, with separate input overrides.
    basis = tuple(presets.decode((1, 0, 0), look.color_space))
    if tree.get("curve_key") == look.key and tuple(tree.get("working_basis", ())) == basis:
        return
    if tree.users > 1:
        tree = tree.copy()
        effect.node_group = tree
    samples = presets.CURVES[look.key]
    residuals = []
    for index, sample in enumerate(samples):
        t = index / (len(samples) - 1)
        a, b = (anchors[0], anchors[1]) if t <= .5 else (anchors[1], anchors[2])
        weight = 2 * t if t <= .5 else 2 * t - 1
        encoded = presets.decode(sample, look.color_space)
        residuals.append(tuple(v - ((1 - weight) * x + weight * y) for v, x, y in zip(encoded, a, b)))
    bias = tuple(max(0, -min(channel)) for channel in zip(*residuals))
    tree.nodes["Backdrop Bias"].inputs[1].default_value = bias
    ramp = tree.nodes["Backdrop Curve"].color_ramp
    if len(ramp.elements) != len(samples):
        for element in list(ramp.elements)[1:-1]:
            ramp.elements.remove(element)
        for index in range(1, len(samples) - 1):
            ramp.elements.new(index / (len(samples) - 1))
    for element, color in zip(ramp.elements, residuals):
        element.color = (*[v + shift for v, shift in zip(color, bias)], 1)
    tree["curve_key"] = look.key
    tree["working_basis"] = list(basis)


def sync(scene):
    effect = effect_for(scene)
    if effect is None:
        return
    settings = scene.backdrop
    tree = effect.node_group
    if settings.background_style == "LIGHT_FIELD":
        if tree.get(TAG) != light_field.VERSION or tree.get(light_field.TOPOLOGY) != light_field.topology(settings):
            effect.node_group = light_field.build_group(settings, TAG)
            if tree.get(TAG) in (1, VERSION):
                settings.gradient_group = tree
            elif tree.users == 0:
                bpy.data.node_groups.remove(tree)
        set_inputs(effect, light_field.field_inputs(scene, settings))
        return
    if tree.get(TAG) == light_field.VERSION:
        effect.node_group = settings.gradient_group or build_group()
        settings.gradient_group = None
        if tree.users == 0:
            bpy.data.node_groups.remove(tree)
    tree = effect.node_group
    layered = settings.unified_ramp and bool(settings.light_sources)
    if layered:
        if tree.get(TAG) != LAYERED_VERSION or tree.get(light_field.TOPOLOGY) != light_field.topology(settings):
            effect.node_group = build_group(settings)
            if tree.users == 0:
                bpy.data.node_groups.remove(tree)
    elif tree.get(TAG) == LAYERED_VERSION:
        effect.node_group = build_group()
        if tree.users == 0:
            bpy.data.node_groups.remove(tree)
    inputs = gradient_inputs(scene, settings)
    if layered:
        inputs.update(light_field.field_inputs(scene, settings))
    influence = 0
    look = presets.BY_KEY.get(settings.curve_key)
    if look is not None and settings.use_middle:
        fields = ("start", "middle", "end")
        anchors = [presets.decode(getattr(look, field), look.color_space) for field in fields]
        configure_curve(effect, look, anchors)
        # Keep the entire profile when changing framing. For colour edits,
        # smoothly return to regular three-stop mixing as the edit grows.
        change = max(abs(v - base) / max(.12, max(anchor))
                     for field, anchor in zip(fields, anchors)
                     for v, base in zip(getattr(settings, field), anchor))
        influence = max(0, 1 - change) ** 2
    inputs["Curve Influence"] = influence
    set_inputs(effect, inputs)
