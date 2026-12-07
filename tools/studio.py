"""Original fixed-camera product scene and packed HDR environment for Backdrop."""

import math
from pathlib import Path
import sys

import bpy
import numpy as np
from mathutils import Quaternion, Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import extension

ROOT = Path(__file__).resolve().parents[1]


def material(name, color, roughness, metallic=0):
    result = bpy.data.materials.new(name)
    result.diffuse_color = (*color, 1)
    shader = result.node_tree.nodes.get("Principled BSDF")
    shader.inputs["Base Color"].default_value = (*color, 1)
    shader.inputs["Roughness"].default_value = roughness
    shader.inputs["Metallic"].default_value = metallic
    return result


def mesh(name, vertices, faces, surface):
    data = bpy.data.meshes.new(name)
    data.from_pydata(vertices, [], faces)
    data.update()
    item = bpy.data.objects.new(name, data)
    bpy.context.collection.objects.link(item)
    item.data.materials.append(surface)
    for face in data.polygons:
        face.use_smooth = True
    return item


def ring(name, half_width, half_height, corner, tube, surface):
    path = []
    for cx, cz, start in (
        (half_width - corner, half_height - corner, 0),
        (-half_width + corner, half_height - corner, 90),
        (-half_width + corner, -half_height + corner, 180),
        (half_width - corner, -half_height + corner, 270),
    ):
        for step in range(13):
            angle = math.radians(start + 90 * step / 12)
            nx, nz = math.cos(angle), math.sin(angle)
            path.append((cx + corner * nx, cz + corner * nz, nx, nz))
    sides = 24
    vertices = []
    for x, z, nx, nz in path:
        for j in range(sides):
            spin = math.tau * j / sides
            radial = tube * math.cos(spin)
            vertices.append((x + radial * nx, tube * 0.72 * math.sin(spin), z + radial * nz))
    faces = []
    for i in range(len(path)):
        for j in range(sides):
            a, b = i, (i + 1) % len(path)
            m, n = j, (j + 1) % sides
            faces.append((a * sides + m, b * sides + m, b * sides + n, a * sides + n))
    return mesh(name, vertices, faces, surface)


def lathe(name, profile, surface, sides=112):
    vertices = [(r * math.cos(math.tau * i / sides), r * math.sin(math.tau * i / sides), z)
                for r, z in profile for i in range(sides)]
    faces = [tuple(reversed(range(sides)))]
    for row in range(len(profile) - 1):
        for i in range(sides):
            a, b = row * sides, (row + 1) * sides
            j = (i + 1) % sides
            faces.append((a + i, a + j, b + j, b + i))
    faces.append(tuple(range(len(vertices) - sides, len(vertices))))
    item = mesh(name, vertices, faces, surface)
    item.data.polygons[0].use_smooth = False
    item.data.polygons[-1].use_smooth = False
    return item


def bar(name, start, end, radius, surface):
    span = Vector(end) - Vector(start)
    bpy.ops.mesh.primitive_cylinder_add(vertices=48, radius=radius, depth=span.length,
                                       location=(Vector(start) + Vector(end)) / 2)
    item = bpy.context.object
    item.name = name
    item.rotation_euler = span.to_track_quat("Z", "Y").to_euler()
    item.data.materials.append(surface)
    bevel = item.modifiers.new("Rounded machined ends", "BEVEL")
    bevel.width, bevel.segments = radius * 0.33, 4
    for face in item.data.polygons:
        face.use_smooth = len(face.vertices) == 4
    return item


def area(name, location, target, power, size, color):
    light = bpy.data.lights.new(name, "AREA")
    light.energy = power
    light.shape = "RECTANGLE"
    light.size, light.size_y = size
    light.color = color
    obj = bpy.data.objects.new(name, light)
    bpy.context.collection.objects.link(obj)
    obj.location = location
    obj.rotation_euler = (Vector(target) - obj.location).to_track_quat("-Z", "Y").to_euler()
    return obj


def label(text, location, size, surface):
    shape = bpy.data.curves.new("Bottle lettering", "FONT")
    shape.body, shape.align_x, shape.size = text, "CENTER", size
    obj = bpy.data.objects.new(text, shape)
    bpy.context.collection.objects.link(obj)
    obj.location = location
    obj.rotation_euler = (math.pi / 2, 0, 0)
    shape.materials.append(surface)


def studio():
    scene = bpy.context.scene
    scene.name = "Backdrop Studio"
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)

    chrome = material("Polished silver", (0.70, 0.74, 0.81), 0.17, 1)
    matte = material("Matte porcelain · mineral blue", (0.047, 0.125, 0.16), 0.44)
    cap = material("Satin aluminum", (0.55, 0.59, 0.62), 0.29, 0.85)
    ink = material("Ivory ink", (0.81, 0.84, 0.72), 0.53)
    seal = material("Graphite seal", (0.020, 0.027, 0.033), 0.37)

    buckle = ring("Silver buckle · frame", 0.77, 0.69, 0.24, 0.12, chrome)
    buckle.location = (-0.91, 0.08, 1.37)
    buckle.rotation_mode = "QUATERNION"
    buckle.rotation_quaternion = Quaternion((0, 1, 0), math.radians(-18)) @ Quaternion((0, 0, 1), math.radians(-13))
    for name, start, end, width in (
        ("Silver buckle · crossbar", (-0.66, 0, -0.18), (0.66, 0, -0.18), 0.078),
        ("Silver buckle · prong", (-0.01, -0.03, -0.19), (0.08, -0.09, 0.63), 0.050),
    ):
        part = bar(name, start, end, width, chrome)
        part.parent = buckle

    bottle = lathe("Matte bottle", [
        (0.37, 0.27), (0.45, 0.29), (0.49, 0.33), (0.51, 0.40), (0.512, 0.49),
        (0.512, 1.91), (0.505, 2.02), (0.48, 2.11), (0.44, 2.18),
        (0.37, 2.24), (0.28, 2.29), (0.245, 2.34), (0.245, 2.51),
    ], matte)
    bottle.location = (0.76, 0.08, 0)
    collar = lathe("Bottle gasket", [(0.252, 2.38), (0.255, 2.39), (0.255, 2.44)], seal)
    collar.location = bottle.location
    top = lathe("Bottle cap", [
        (0.249, 2.43), (0.278, 2.45), (0.285, 2.50), (0.285, 2.76),
        (0.281, 2.80), (0.262, 2.825), (0.22, 2.833),
    ], cap)
    top.location = bottle.location
    label("M I N E R A L", (0.76, -0.438, 1.55), 0.081, ink)
    label("S T U D I O   0 1", (0.76, -0.436, 1.38), 0.044, ink)

    world = bpy.data.worlds.new("Studio original World")
    ambient = world.node_tree.nodes["Background"]
    ambient.inputs["Color"].default_value = (0.24, 0.29, 0.35, 1)
    ambient.inputs["Strength"].default_value = 0.27
    scene.world = world
    area("Key · large softbox", (-3.7, -4.7, 6), (0, 0, 1.4), 600, (3.4, 4.5), (1, 0.912, 0.80))
    area("Rim · vertical strip", (3.1, 0.3, 4.2), (0, 0, 1.4), 550, (1.4, 3.8), (0.78, 0.88, 1))
    area("Fill · front card", (1.8, -4.4, 1.85), (0, 0, 1.4), 125, (2.5, 3.2), (1, 1, 1))

    camera = bpy.data.cameras.new("Product camera")
    camera.type = "ORTHO"
    camera.ortho_scale = 4.6
    camera.passepartout_alpha = 1
    camera_object = bpy.data.objects.new("Product camera", camera)
    bpy.context.collection.objects.link(camera_object)
    camera_object.location = (0.58, -10, 3.25)
    camera_object.rotation_euler = (Vector((0, 0, 1.51)) - camera_object.location).to_track_quat("-Z", "Y").to_euler()
    scene.camera = camera_object

    for screen in bpy.data.screens:
        for view in [area.spaces.active for area in screen.areas if area.type == "VIEW_3D"]:
            view.camera = camera_object
            view.region_3d.view_perspective = "CAMERA"
            view.region_3d.view_camera_zoom = 11
            view.show_region_ui = True
            view.shading.use_compositor = "CAMERA"
            view.shading.use_scene_world_render = True
            view.shading.use_scene_lights_render = True

    scene.render.engine = "CYCLES"
    scene.cycles.samples = 24
    scene.cycles.preview_samples = 32
    scene.cycles.use_adaptive_sampling = False
    scene.cycles.use_denoising = False
    scene.cycles.seed = 11
    scene.render.resolution_x, scene.render.resolution_y = 2048, 1536
    scene.render.resolution_percentage = 100
    scene.render.image_settings.color_mode = "RGBA"
    scene.render.image_settings.file_format = "PNG"
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.look = "None"
    scene.view_settings.exposure = 0
    scene.view_settings.gamma = 1
    return scene


def studio_hdri(directory, name, warm=False):
    """Make a synthetic floating-point equirectangular studio map and pack it."""
    width, height = 512, 256
    u = (np.arange(width, dtype=np.float32) + 0.5) / width
    v = (np.arange(height, dtype=np.float32) + 0.5)[:, None] / height
    pixels = np.ones((height, width, 4), dtype=np.float32)
    pixels[:, :, :3] *= (0.025, 0.031, 0.043)

    def softbox(longitude, latitude, du, dv, rgb):
        distance = np.minimum(np.abs(u - longitude), 1 - np.abs(u - longitude))
        patch = np.exp(-((distance / du) ** 4 + ((v - latitude) / dv) ** 4))
        pixels[:, :, :3] += patch[:, :, None] * rgb

    if warm:
        softbox(0.69, 0.61, 0.12, 0.19, (9.2, 4.1, 1.7))
        softbox(0.24, 0.49, 0.08, 0.14, (1.2, 3.3, 5.8))
    else:
        softbox(0.19, 0.65, 0.105, 0.16, (4.9, 6.4, 9.5))
        softbox(0.64, 0.55, 0.06, 0.19, (6.3, 3.2, 1.0))
    image = bpy.data.images.new(name, width, height, alpha=True, float_buffer=True)
    image.pixels.foreach_set(pixels.ravel())
    image.file_format = "OPEN_EXR"
    image.filepath_raw = str(directory / (name + ".exr"))
    image.save()
    bpy.data.images.remove(image)
    image = bpy.data.images.load(str(directory / (name + ".exr")))
    image.pack()
    return image


def set_size(scene, width, height):
    scene.render.resolution_x = width
    scene.render.resolution_y = height
    scene.render.resolution_percentage = 100


def render(scene, path, depth="8"):
    scene.render.use_file_extension = True
    scene.render.image_settings.file_format = "OPEN_EXR" if path.suffix == ".exr" else "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    scene.render.image_settings.color_depth = "32" if path.suffix == ".exr" else depth
    scene.render.filepath = str(path)
    assert bpy.ops.render.render(write_still=True) == {"FINISHED"}
    assert path.is_file(), path


def make_demo(destination):
    scene = studio()
    scene.cycles.samples = 64
    scene.cycles.use_denoising = True
    scene.render.preview_pixel_size = "1"
    extension.enable(scene)
    extension.apply_factory(scene, "mist")
    scene.backdrop.hdri_image = studio_hdri(destination, "Backdrop Softboxes")
    scene.backdrop.hdri_image.use_fake_user = True
    extra = studio_hdri(destination, "Backdrop Color Wash", warm=True)
    extra.use_fake_user = True
    bpy.ops.object.select_all(action="DESELECT")
    scene.render.filepath = "//backdrop-render"
    bpy.ops.wm.save_as_mainfile(filepath=str(destination / "Backdrop Studio.blend"), compress=True)


if __name__ == "__main__":
    extension.register()
    make_demo(Path(sys.argv[-1]).resolve())
