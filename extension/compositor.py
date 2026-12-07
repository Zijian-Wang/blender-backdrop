"""Native screen-space gradient and the scene's Backdrop effect."""

import math

import bpy


TAG = "backdrop_graph_version"
VERSION = 1


def effect_for(scene):
    settings = scene.backdrop
    candidates = [
        effect for effect in scene.compositor_effects
        if effect.node_group and effect.node_group.get(TAG) == VERSION
    ]
    return next((effect for effect in candidates if effect.name == settings.effect_name),
                candidates[0] if len(candidates) == 1 else None)


def build_group():
    tree = bpy.data.node_groups.new("Backdrop · Gradient", "CompositorNodeTree")
    tree[TAG] = VERSION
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
    over = node("CompositorNodeAlphaOver", "Premultiplied foreground over opaque gradient", 1450, 120)
    links.new(gradient, over.inputs["Background"])
    links.new(source.outputs["Image"], over.inputs["Foreground"])
    output = node("NodeGroupOutput", "Backdrop result", 1690, 120)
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
    middle = settings.middle if settings.use_middle else tuple(
        (start + end) * 0.5 for start, end in zip(settings.start, settings.end)
    )
    return {
        "Direction": (x, y, 0.0),
        "Offset": 0.5 - 0.5 * (x + y) - (settings.position - 0.5) / settings.width,
        "Start": (*settings.start, 1.0),
        "Middle": (*middle, 1.0),
        "End": (*settings.end, 1.0),
    }


def sync(scene):
    effect = effect_for(scene)
    if effect is not None:
        set_inputs(effect, gradient_inputs(scene, scene.backdrop))
