"""Run with Blender -b --factory-startup -t 8 -P tools/acceptance.py -- MODE OUTPUT."""

import math
from pathlib import Path
import sys

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from studio import extension, render, set_size, studio


def announce(message):
    print("BACKDROP", message, flush=True)


def exr(path):
    image = bpy.data.images.load(str(path))
    image.alpha_mode = "PREMUL"
    width, height = image.size
    pixels = np.empty(width * height * 4, dtype=np.float32)
    image.pixels.foreach_get(pixels)
    bpy.data.images.remove(image)
    return pixels.reshape(height, width, 4)


def choose(scene, **values):
    for field, value in values.items():
        setattr(scene.backdrop, field, value)


def compare_modes(scene, out, quality):
    set_size(scene, *quality)
    original = scene.world
    render(scene, out / "01-original-world.exr")
    scene.render.film_transparent = True
    render(scene, out / "02-product-rgba.exr")
    scene.render.film_transparent = False
    extension.enable(scene)
    extension.apply_factory(scene, "mist")
    render(scene, out / "03-background-ice-mist.exr")
    render(scene, out / "03-background-ice-mist.png")
    extension.apply_factory(scene, "saffron")
    render(scene, out / "04-background-saffron.exr")
    render(scene, out / "04-background-saffron.png")
    assert scene.world == original

    assert not scene.backdrop.affect_object_lighting
    choose(scene, affect_object_lighting=True)
    render(scene, out / "05-lit-saffron.exr")
    render(scene, out / "05-lit-saffron.png")
    extension.apply_factory(scene, "mist")
    render(scene, out / "06-lit-ice-mist.exr")
    render(scene, out / "06-lit-ice-mist.png")
    extension.apply_factory(scene, "saffron")
    choose(scene, affect_object_lighting=False)
    assert scene.world == original
    render(scene, out / "09-return-to-background.exr")
    extension.disable(scene)
    assert scene.world == original and not scene.render.film_transparent
    render(scene, out / "10-restored-original.exr")

    foreground = exr(out / "02-product-rgba.exr")
    cool, warm = [exr(out / name) for name in ("03-background-ice-mist.exr", "04-background-saffron.exr")]
    alpha = foreground[:, :, 3]
    clear, inner = alpha < 1e-7, alpha > 1 - 1e-7
    edge = (alpha > 0.005) & (alpha < 0.995)
    assert inner.any() and edge.any() and clear.any()
    # Use a separate render of the native group with no geometry to sample exact background at every pixel.
    for item in scene.objects:
        if item.type in {"MESH", "FONT"}:
            item.hide_render = True
    extension.enable(scene)
    extension.apply_factory(scene, "saffron")
    render(scene, out / "11-gradient-reference.exr")
    background = exr(out / "11-gradient-reference.exr")
    assert np.max(np.abs(warm[clear] - background[clear])) < 2e-6
    expected = foreground[edge, :3] + (1 - alpha[edge, None]) * background[edge, :3]
    edge_error = np.max(np.abs(warm[edge, :3] - expected))
    assert edge_error < 5e-6, edge_error
    products_error = np.max(np.abs(cool[inner, :3] - warm[inner, :3]))
    foreground_error = np.max(np.abs(foreground[inner, :3] - warm[inner, :3]))
    assert products_error < 2e-6 and foreground_error < 2e-6
    assert np.min(warm[:, :, 3]) == 1 and np.max(warm[:, :, 3]) == 1
    assert np.max(np.abs(cool[clear, :3] - warm[clear, :3])) > 0.15
    announce(f"{scene.render.engine} opaque interior {inner.sum()} px; background swap max {products_error:.8f}; "
             f"foreground max {foreground_error:.8f}; {edge.sum()} fractional edges max {edge_error:.8f}; alpha 1")

    lit_warm = exr(out / "05-lit-saffron.exr")
    lit_cool = exr(out / "06-lit-ice-mist.exr")
    for before, after in ((warm, lit_warm), (cool, lit_cool)):
        assert np.max(np.abs(before[clear] - after[clear])) < 2e-6
    x = np.indices(alpha.shape, sparse=True)[1]
    metal = inner & (x < alpha.shape[1] * 0.50)
    matte = inner & (x > alpha.shape[1] * 0.57)
    for name, before, after in (("enable", warm, lit_warm), ("change preset", lit_warm, lit_cool)):
        assert metal.any() and matte.any()
        metal_delta = np.mean(np.abs(before[metal, :3] - after[metal, :3]))
        matte_delta = np.mean(np.abs(before[matte, :3] - after[matte, :3]))
        assert metal_delta > 0.001 and matte_delta > 0.001, (name, metal_delta, matte_delta)
        announce(f"{scene.render.engine} gradient lighting {name}: mean |delta| metal={metal_delta:.5f} matte={matte_delta:.5f}")
    reverted = exr(out / "09-return-to-background.exr")
    restored = exr(out / "10-restored-original.exr")
    assert np.max(np.abs(reverted - warm)) < 2e-6
    assert np.max(np.abs(restored - exr(out / "01-original-world.exr"))) < 2e-6
    announce(f"{scene.render.engine} exact return to background and original output (tolerance 2e-6)")


def pass_through(scene, name, opaque=False):
    tree = bpy.data.node_groups.new(name, "CompositorNodeTree")
    tree.allow_usage_in_scene_compositor_effect = True
    tree.interface.new_socket(name="Image", in_out="INPUT", socket_type="NodeSocketColor")
    tree.interface.new_socket(name="Image", in_out="OUTPUT", socket_type="NodeSocketColor")
    source = tree.nodes.new("NodeGroupInput")
    sink = tree.nodes.new("NodeGroupOutput")
    if opaque:
        sink.inputs[0].default_value = (0.2, 0.1, 0.05, 1)
    else:
        tree.links.new(source.outputs[0], sink.inputs[0])
    effect = scene.compositor_effects.new(name)
    effect.node_group = tree
    return effect


def value(scene, name):
    effect = extension.compositor.effect_for(scene)
    socket = next(socket for socket in effect.node_group.interface.items_tree
                  if socket.name == name and socket.in_out == "INPUT")
    return getattr(effect.properties.inputs, socket.identifier).value


def state(scene, out):
    original = scene.world
    opaque = pass_through(scene, "Opaque user effect", True)
    shared = opaque.node_group
    digest = shared.deep_hash
    scene.render.use_compositing = True
    set_size(scene, 192, 144)
    render(scene, out / "opaque-before.exr")
    extension.enable(scene)
    render(scene, out / "opaque-append.exr")
    assert opaque.enable_for_render and opaque.enable_for_preview
    assert np.max(np.abs(exr(out / "opaque-before.exr") - exr(out / "opaque-append.exr"))) < 1e-6
    assert bpy.ops.backdrop.stack() == {"FINISHED"}
    assert not opaque.enable_for_render and not opaque.enable_for_preview
    render(scene, out / "opaque-isolated.exr")
    assert np.max(np.abs(exr(out / "opaque-before.exr") - exr(out / "opaque-isolated.exr"))) > 0.1
    assert shared.deep_hash == digest and scene.compositor_effects.active == opaque

    settings = scene.backdrop
    choose(scene, affect_object_lighting=True)
    extension.apply_factory(scene, "mist")
    effect = extension.compositor.effect_for(scene)
    group = effect.node_group
    node_ids = tuple(node.as_pointer() for node in group.nodes)
    source_inputs = tuple(value(scene, "Start"))
    assert bpy.ops.backdrop.custom_preset(action="SAVE", preset_name="Metal Test") == {"FINISHED"}
    assert bpy.ops.backdrop.custom_preset(action="RENAME", preset_name="Silver Test") == {"FINISHED"}
    assert settings.saved_presets[0].name == "Silver Test"
    assert settings.saved_presets[0].source_space == "scene_linear"
    assert bpy.ops.backdrop.apply_factory(key="slate") == {"FINISHED"}
    assert bpy.ops.backdrop.custom_preset(action="APPLY") == {"FINISHED"}
    assert np.max(np.abs(np.array(settings.start) - source_inputs[:3])) < 1e-6
    assert tuple(node.as_pointer() for node in group.nodes) == node_ids

    copy = scene.copy()
    copy.name = "Backdrop Scene Copy"
    existing_flags = [
        (effect.enable_for_preview, effect.enable_for_render) for effect in scene.compositor_effects
    ]
    assert copy.world == scene.world and copy.backdrop.original_world == original
    assert copy.compositor_effects[0].node_group == shared
    extension.apply_factory(copy, "blush")
    assert scene.world != copy.world
    assert tuple(scene.world.node_tree.nodes["Gradient stops"].color_ramp.elements[0].color) == source_inputs
    assert tuple(value(scene, "Start")) == source_inputs and tuple(value(copy, "Start")) != source_inputs
    extension.disable(copy)
    assert copy.world == original and not copy.render.film_transparent
    assert copy.compositor_effects[0].node_group == shared
    assert copy.compositor_effects[0].enable_for_preview and copy.compositor_effects[0].enable_for_render
    assert [(e.enable_for_preview, e.enable_for_render) for e in scene.compositor_effects] == existing_flags
    assert shared.deep_hash == digest
    bpy.data.scenes.remove(copy)
    announce("shared group, scene copy and shared World detached on edit; existing opaque graph preserved")

    scene.render.filepath = "//reopen-backdrop"
    path = out / "saved-state.blend"
    assert bpy.ops.wm.save_as_mainfile(filepath=str(path), compress=True) == {"FINISHED"}
    assert bpy.ops.wm.open_mainfile(filepath=str(path)) == {"FINISHED"}
    scene = bpy.context.scene
    settings = scene.backdrop
    assert settings.enabled and settings.affect_object_lighting and scene.world == settings.gradient_world
    assert tuple(value(scene, "Start")) == source_inputs
    assert settings.saved_presets[0].name == "Silver Test"
    assert scene.world != settings.original_world
    assert bpy.ops.backdrop.custom_preset(action="DELETE") == {"FINISHED"}
    assert len(settings.saved_presets) == 0
    assert bpy.ops.backdrop.disable() == {"FINISHED"}
    assert scene.world.name == "Studio original World" and not scene.render.film_transparent
    assert scene.render.use_compositing and len(scene.compositor_effects) == 1
    assert scene.compositor_effects[0].enable_for_render and scene.compositor_effects[0].enable_for_preview
    render(scene, out / "opaque-restored.exr")
    assert np.max(np.abs(exr(out / "opaque-before.exr") - exr(out / "opaque-restored.exr"))) < 1e-6
    announce("native save/reopen, gradient World, custom preset CRUD and exact original compositor restoration")


def undo(scene, out):
    set_size(scene, 192, 144)
    bpy.context.preferences.edit.use_global_undo = True
    assert bpy.ops.ed.undo_push(message="Baseline") == {"FINISHED"}
    assert bpy.ops.backdrop.enable() == {"FINISHED"}
    assert bpy.ops.ed.undo_push(message="Enable") == {"FINISHED"}
    assert bpy.ops.backdrop.apply_factory(key="saffron") == {"FINISHED"}
    assert bpy.ops.ed.undo_push(message="Factory") == {"FINISHED"}
    scene = bpy.context.scene
    applied = tuple(value(scene, "Start"))
    old_angle = scene.backdrop.angle
    scene.backdrop.angle = math.radians(44)
    assert bpy.ops.ed.undo_push(message="Angle edit") == {"FINISHED"}
    assert bpy.ops.ed.undo() == {"FINISHED"}
    scene = bpy.context.scene
    assert abs(scene.backdrop.angle - old_angle) < 1e-6 and tuple(value(scene, "Start")) == applied
    assert bpy.ops.ed.undo() == {"FINISHED"}
    scene = bpy.context.scene
    assert scene.backdrop.enabled and tuple(value(scene, "Start")) != applied
    assert bpy.ops.ed.redo() == {"FINISHED"}
    scene = bpy.context.scene
    assert tuple(value(scene, "Start")) == applied

    scene.backdrop.affect_object_lighting = True
    assert bpy.ops.ed.undo_push(message="Gradient lighting") == {"FINISHED"}
    assert bpy.ops.ed.undo() == {"FINISHED"}
    scene = bpy.context.scene
    assert not scene.backdrop.affect_object_lighting and scene.world.name == "Studio original World"
    assert bpy.ops.ed.redo() == {"FINISHED"}
    scene = bpy.context.scene
    assert scene.backdrop.affect_object_lighting and scene.world == scene.backdrop.gradient_world
    assert bpy.ops.backdrop.disable() == {"FINISHED"}
    assert bpy.ops.ed.undo_push(message="Restore") == {"FINISHED"}
    assert not scene.backdrop.enabled
    assert bpy.ops.ed.undo() == {"FINISHED"}
    scene = bpy.context.scene
    assert scene.backdrop.enabled and tuple(value(scene, "Start")) == applied
    assert scene.world == scene.backdrop.gradient_world
    render(scene, out / "undo-result.png")
    announce("global undo/redo restored gradient edit, applied preset, and Disable and Restore")


def preset_selection(scene, out):
    extension.enable(scene)
    settings = scene.backdrop
    for index, _look in enumerate(extension.presets.LOOKS):
        settings.factory_index = index
        assert settings.factory_index == index
    assert settings.factory_index == len(extension.presets.LOOKS) - 1
    original = settings.position
    settings.position = 0.63
    assert settings.factory_index == -1
    assert bpy.ops.backdrop.custom_preset(action="SAVE", preset_name="Position edit") == {"FINISHED"}
    settings.position = original
    assert settings.factory_index == len(extension.presets.LOOKS) - 1
    settings.position = 0.63
    path = out / "manual-edit.blend"
    assert bpy.ops.wm.save_as_mainfile(filepath=str(path), compress=True) == {"FINISHED"}
    assert bpy.ops.wm.open_mainfile(filepath=str(path)) == {"FINISHED"}
    settings = bpy.context.scene.backdrop
    assert settings.factory_index == -1 and abs(settings.position - 0.63) < 1e-6
    assert settings.saved_presets[0].name == "Position edit"
    settings.position = original
    assert settings.factory_index == len(extension.presets.LOOKS) - 1
    announce("all 12 factory selections, exact re-match, manual edit, and reopen with custom preset")


def dimensions(scene, out):
    extension.enable(scene)
    scene.cycles.samples = 3
    choose(scene, angle=math.pi / 4, width=0.95, position=0.5, start=(0.08, 0.08, 0.08),
           end=(0.82, 0.82, 0.82), use_middle=False)
    for name, width, height in (
        ("2k-landscape", 2048, 1152), ("4k-portrait", 2160, 3840), ("8k-landscape", 8192, 4608),
    ):
        set_size(scene, width, height)
        render(scene, out / f"{name}.png", depth="16")
        announce(f"{name} render {width}x{height}, percentage=100")
    set_size(scene, 640, 480)
    scene.render.pixel_aspect_x = 2
    render(scene, out / "anamorphic.exr")
    pixels = exr(out / "anamorphic.exr")
    dy = pixels[61, 51, 0] - pixels[60, 51, 0]
    dx = pixels[60, 52, 0] - pixels[60, 51, 0]
    assert abs(dx / dy - 2) < 0.002, dx / dy
    announce(f"2:1 pixel aspect: raster X/Y slope ratio {dx / dy:.6f}, display angle 45°")


def full_frame(scene, out):
    for obj in scene.objects:
        if obj.type in {"MESH", "FONT"}:
            obj.hide_render = True
            obj.hide_viewport = True
    extension.enable(scene)
    extension.apply_factory(scene, "blue")
    assert scene.backdrop.width == 1.0 and scene.backdrop.position == 0.5
    scene.cycles.samples = 1
    scene.render.dither_intensity = 0
    for name, size in (("landscape", (960, 540)), ("portrait", (540, 960))):
        set_size(scene, *size)
        render(scene, out / f"F12-{name}.png")
    set_size(scene, 960, 540)
    scene.backdrop.width = 0.6
    assert scene.backdrop.factory_index == -1
    render(scene, out / "F12-manual-width.png")
    choose(scene, width=1.0, angle=math.pi / 4, start=(0.08,) * 3, end=(0.82,) * 3, use_middle=False)
    for name, size in (("landscape", (960, 540)), ("portrait", (540, 960))):
        set_size(scene, *size)
        render(scene, out / f"F12-45-{name}.png")
    set_size(scene, 960, 540)
    extension.apply_factory(scene, "blue")
    scene.render.filepath = "//uv-proof"
    assert bpy.ops.wm.save_as_mainfile(filepath=str(out / "UV Proof.blend"), compress=True) == {"FINISHED"}
    announce("factory full-frame landscape/portrait and separate intentional width control reference")


def thumbnails(scene, out):
    for obj in scene.objects:
        if obj.type in {"MESH", "FONT"}:
            obj.hide_render = True
    extension.enable(scene)
    scene.cycles.samples = 1
    scene.render.dither_intensity = 0
    set_size(scene, 160, 129)
    for look in extension.presets.LOOKS:
        extension.apply_factory(scene, look.key)
        render(scene, out / f"{extension.presets.thumbnail_key(look.key)}.png")
    extension.apply_factory(scene, "mist")
    render(scene, out / "mist-repeat.png")
    announce("all 12 cards rendered as pure gradients from native compositor with AgX")


def main():
    mode = sys.argv[-2]
    out = Path(sys.argv[-1]).resolve()
    out.mkdir(exist_ok=True, parents=True)
    extension.register()
    scene = studio()
    if mode == "eevee":
        scene.render.engine = "BLENDER_EEVEE"
        scene.eevee.taa_render_samples = 16
        compare_modes(scene, out, (640, 480))
    elif mode == "cycles":
        scene.cycles.samples = 12
        compare_modes(scene, out, (1280, 960))
    else:
        {"state": state, "undo": undo, "sizes": dimensions, "thumbnails": thumbnails, "selection": preset_selection, "frame": full_frame}[mode](scene, out)
    announce(f"PASS {mode} Blender {bpy.app.version_string} {bpy.app.build_hash.decode()}")


if __name__ == "__main__":
    main()
