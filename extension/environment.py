"""Project the gradient onto camera-relative World directions."""

import math

import bpy

from . import presets


def build_world():
    world = bpy.data.worlds.new("Backdrop · Gradient")
    tree = world.node_tree
    tree.nodes.clear()

    def node(kind, name, x):
        item = tree.nodes.new(kind)
        item.name = name
        item.location = (x, 0)
        return item

    coordinates = node("ShaderNodeTexCoord", "World direction", -900)
    axis = node("ShaderNodeVectorMath", "Gradient axis", -680)
    axis.operation = "DOT_PRODUCT"
    offset = node("ShaderNodeMath", "Gradient offset", -460)
    offset.operation = "ADD"
    stops = node("ShaderNodeValToRGB", "Gradient stops", -240)
    stops.color_ramp.elements.new(0.5)
    background = node("ShaderNodeBackground", "Background", 80)
    output = node("ShaderNodeOutputWorld", "World Output", 300)
    # In a World shader, Camera gives a ray direction in camera space.
    # Its XY components span the sphere independently of frame size and lens.
    tree.links.new(coordinates.outputs["Camera"], axis.inputs[0])
    tree.links.new(axis.outputs["Value"], offset.inputs[0])
    tree.links.new(offset.outputs[0], stops.inputs["Fac"])
    tree.links.new(stops.outputs["Color"], background.inputs["Color"])
    tree.links.new(background.outputs[0], output.inputs["Surface"])
    return world


def release(scene):
    settings = scene.backdrop
    owned = settings.gradient_world or settings.hdri_world
    if owned is not None and scene.world == owned:
        scene.world = settings.original_world
    settings.original_world = None
    settings.gradient_world = None
    settings.hdri_world = None
    if owned is not None and owned.users == 0:
        bpy.data.worlds.remove(owned)


def sync(scene):
    settings = scene.backdrop
    # Restore a saved HDRI override before taking ownership of any new World.
    if settings.hdri_world is not None:
        release(scene)
    world = settings.gradient_world
    if not (settings.enabled and settings.background_style == "GRADIENT" and settings.affect_object_lighting):
        if world is not None:
            release(scene)
        return

    if world is None:
        settings.original_world = scene.world
        world = build_world()
        settings.gradient_world = world
        scene.world = world
    elif scene.world != world:
        # Respect a World explicitly assigned by the user.
        release(scene)
        settings.property_unset("affect_object_lighting")
        return
    elif world.users > 2:
        # A duplicated scene can share both the World and the stored pointer.
        world = world.copy()
        settings.gradient_world = world
        scene.world = world

    nodes = world.node_tree.nodes
    nodes["Background"].inputs["Strength"].default_value = presets.world_strength(settings)
    scale = 0.5 / settings.width
    nodes["Gradient axis"].inputs[1].default_value = (
        math.cos(settings.angle) * scale, math.sin(settings.angle) * scale, 0,
    )
    nodes["Gradient offset"].inputs[1].default_value = 0.5 - (settings.position - 0.5) / settings.width
    for element, color in zip(nodes["Gradient stops"].color_ramp.elements, settings.gradient_stops()):
        element.color = color
