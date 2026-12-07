"""Scene-local World overrides, with the original datablock retained by pointer."""

import bpy


def build_world():
    world = bpy.data.worlds.new("Backdrop · HDRI")
    tree = world.node_tree
    tree.nodes.clear()
    coordinates = tree.nodes.new("ShaderNodeTexCoord")
    coordinates.location = (-660, 0)
    mapping = tree.nodes.new("ShaderNodeMapping")
    mapping.name = "Backdrop Rotation"
    mapping.vector_type = "VECTOR"
    mapping.location = (-440, 0)
    environment = tree.nodes.new("ShaderNodeTexEnvironment")
    environment.name = "Backdrop HDRI"
    environment.location = (-200, 0)
    background = tree.nodes.new("ShaderNodeBackground")
    background.name = "Backdrop Strength"
    background.location = (50, 0)
    output = tree.nodes.new("ShaderNodeOutputWorld")
    output.location = (280, 0)
    tree.links.new(coordinates.outputs["Normal"], mapping.inputs["Vector"])
    tree.links.new(mapping.outputs[0], environment.inputs["Vector"])
    tree.links.new(environment.outputs["Color"], background.inputs["Color"])
    tree.links.new(background.outputs[0], output.inputs["Surface"])
    return world


def release(scene):
    settings = scene.backdrop
    owned = settings.hdri_world
    if owned is not None and scene.world == owned:
        scene.world = settings.original_world
    settings.original_world = None
    settings.hdri_world = None
    if owned is not None and owned.users == 0:
        bpy.data.worlds.remove(owned)


def sync(scene):
    settings = scene.backdrop
    if not (settings.enabled and settings.mode == "HDRI" and settings.hdri_image):
        if settings.hdri_world is not None:
            release(scene)
        return

    world = settings.hdri_world
    if world is None or scene.world != world:
        old_owned = world
        settings.original_world = scene.world
        world = build_world()
        settings.hdri_world = world
        scene.world = world
        if old_owned is not None and old_owned.users == 0:
            bpy.data.worlds.remove(old_owned)
    elif world.users > 2:
        # A duplicated scene can share both the World and the stored World pointer.
        world = world.copy()
        settings.hdri_world = world
        scene.world = world

    nodes = world.node_tree.nodes
    nodes["Backdrop HDRI"].image = settings.hdri_image
    # Mapping rotates lookup directions. Invert to rotate the environment itself.
    nodes["Backdrop Rotation"].inputs["Rotation"].default_value[2] = -settings.hdri_rotation
    nodes["Backdrop Strength"].inputs["Strength"].default_value = settings.hdri_strength
