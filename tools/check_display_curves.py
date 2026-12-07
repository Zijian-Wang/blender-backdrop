"""Audit real reference / previous / current camera frames in 8-bit display RGB."""
import json
import math
from pathlib import Path
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont


def source(path):
    return np.asarray(Image.open(path).convert("RGB"), dtype=float)


def sample(a, x, y):
    """Bilinear read in normalized upper-left image coordinates, at pixel centers."""
    h, w = a.shape[:2]
    x = np.clip(np.asarray(x) * w - .5, 0, w - 1)
    y = np.clip(np.asarray(y) * h - .5, 0, h - 1)
    i, j = x.astype(int), y.astype(int)
    dx, dy = (x-i)[..., None], (y-j)[..., None]
    a0 = a[j, i] * (1-dx) + a[j, np.minimum(i+1, w-1)] * dx
    a1 = a[np.minimum(j+1, h-1), i] * (1-dx) + a[np.minimum(j+1, h-1), np.minimum(i+1, w-1)] * dx
    return a0 * (1-dy) + a1 * dy


def reference(card, i):
    x, y = 32 + 310*(i % 4), 117 + 224*(i//4)
    return card[y:y+142, x+12:x+280]


def error(delta):
    absolute = np.abs(delta)
    return dict(mae=round(float(absolute.mean()), 2), p95=round(float(np.percentile(absolute, 95)), 2),
                maximum=round(float(absolute.max()), 2))


def halfway(rgb, ys):
    mid, end = (np.array([np.interp(t, ys, c) for c in rgb.T]) for t in (.5, 1))
    axis = end - mid
    projection = (rgb - mid) @ axis / (axis @ axis)
    return round(float(np.interp(.5, projection[ys >= .5], ys[ys >= .5])), 3)


def visualize(items, labels, dest):
    panel_w, panel_h, gap = 204, 102, 4
    canvas = Image.new("RGB", (2*(panel_w*3+gap*2+24)+24, 6*(panel_h+54)+24), "#202125")
    draw = ImageDraw.Draw(canvas)
    for i, (name, rows) in enumerate(items):
        x, y = 16+(i % 2)*(panel_w*3+gap*2+24), 12+(i//2)*(panel_h+54)
        draw.text((x, y), name, fill="white", font=ImageFont.load_default(size=18))
        for j, (label, a) in enumerate(zip(labels, rows)):
            at = x+j*(panel_w+gap)
            draw.text((at, y+24), label, fill="#d4d4d4", font=ImageFont.load_default(size=14))
            tile = Image.fromarray(a.astype(np.uint8)).resize((panel_w, panel_h), Image.Resampling.BILINEAR)
            canvas.paste(tile, (at, y+43))
    canvas.save(dest)


def curves(root, card, looks):
    ys = (np.arange(201)+.5)/201
    display = []
    rows = {}
    raw = ["preset,y,reference_r,reference_g,reference_b,old_r,old_g,old_b,new_r,new_g,new_b"]
    for i, look in enumerate(looks):
        key = look["key"]
        arrays = [reference(card, i), source(root/"old"/f"{key}.png"), source(root/"new"/f"{key}.png")]
        assert all(np.ptp(a, axis=1).max() == 0 for a in arrays)
        ref, old, new = [sample(a, .5, ys) for a in arrays]
        lower = (ys >= .5) & (ys <= .95)
        stats = {"old": error(old-ref), "new": error(new-ref),
                 "old_50_95": error((old-ref)[lower]), "new_50_95": error((new-ref)[lower])}
        if key in ("blue", "ocean"):
            stats["halfway_reference_old_new"] = [halfway(rgb, ys) for rgb in (ref, old, new)]
        rows[key] = stats
        display.append((look["name"], arrays))
        for t, a, b, c in zip(ys, ref, old, new):
            raw.append(",".join([key, f"{t:.5f}"]+[f"{v:.2f}" for v in (*a, *b, *c)]))
    (root/"dense-rgb.csv").write_text("\n".join(raw)+"\n")
    visualize(display, ("Approved reference", "Previous Blender render",
              "1.1 Blender render"), root/"12-gradients.png")
    return rows


def framegrid(root, card):
    base = source(root/"new"/"blue.png")
    x, y = np.meshgrid(np.linspace(.015, .985, 37), np.linspace(.015, .985, 43))
    result = {}
    for w, h, aspect in ((960, 540, "landscape"), (540, 960, "portrait")):
        for angle in (-90, -45, 45):
            name = f"blue-{aspect}-{angle}"
            a = source(root/"new"/(name+".png"))
            dx, dy = np.cos(np.deg2rad(angle))*w, np.sin(np.deg2rad(angle))*h
            t = .5+((x-.5)*dx+(.5-y)*dy)/(abs(dx)+abs(dy))
            actual = sample(a, x, y)
            result[name] = {"geometry_vs_vertical": error(actual-sample(base, .5, t)),
                            "appearance_vs_reference": error(actual-sample(reference(card, 0), .5, t))}
            assert result[name]["geometry_vs_vertical"]["maximum"] < 3
    return result


def live(root):
    results = {}
    for label, aspect, ang in (("landscape-base", "landscape", -90), ("landscape-zoom-pan", "landscape", -90),
                               ("portrait-base", "portrait", -90), ("portrait-zoom-pan", "portrait", -90),
                               ("landscape-angle", "landscape", 45), ("portrait-angle", "portrait", -45)):
        info = json.loads((root/"frame"/(label+"-frame.json")).read_text())
        left, top, right, bottom = info["screen_frame"]
        left, top, right, bottom = math.floor(left), math.floor(top), math.ceil(right), math.ceil(bottom)
        gui = source(root/"frame"/(label+".png"))
        center = (left+right)//2
        assert np.all(gui[[top-1, bottom], center, :] == 63)
        assert np.all(np.any(gui[[top, bottom-1], center, :] != 63, axis=1))
        render = source(root/"new"/f"blue-{aspect}-{ang}.png")
        x, y = np.meshgrid(np.linspace(.025, .975, 37), np.linspace(.025, .975, 43))
        sx, sy = left+x*(right-left), top+y*(bottom-top)
        window = (sx > 75) & (sx < 1550) & (sy > 95) & (sy < 1060)
        delta = sample(gui, sx[window]/gui.shape[1], sy[window]/gui.shape[0]) - \
            sample(render, x[window], y[window])
        results[label] = {"points": int(window.sum()), **error(delta)}
        assert results[label]["p95"] <= 1.5 and results[label]["maximum"] < 4, (label, results[label])
    return results


def product_comparison(root, card, previous):
    old = Image.open(previous).convert("RGB")
    new = Image.open(root/"gui"/"Blue-Hour.png").convert("RGB")
    old.save(root/"gui"/"Previous-Blue-Hour.png")
    panel = Image.new("RGB", (1578, 373), "#202125")
    draw = ImageDraw.Draw(panel)
    reference_tile = Image.fromarray(reference(card, 0).astype(np.uint8))
    bounds = (315, 203, 1263, 914)
    pictures = (("Approved Blue Hour", reference_tile), ("Previous camera preview", old.crop(bounds)),
                ("1.1 camera preview", new.crop(bounds)), ("1.1 Cycles render", Image.open(root/"new"/"blue-product.png")))
    for i, (name, im) in enumerate(pictures):
        x = 12+i*392
        draw.text((x, 12), name, font=ImageFont.load_default(size=20), fill="white")
        panel.paste(im.convert("RGB").resize((383, 288), Image.Resampling.LANCZOS), (x, 49))
    draw.text((12, 347), "Camera content shown at equal frame size. Full 1920 × 1200 GUI captures are included separately.",
              font=ImageFont.load_default(size=15), fill="#dddddd")
    panel.save(root/"Blue-Hour-camera.png")
    coordinates = []
    for percent in (5, 25, 50, 60, 70, 80, 90, 95):
        t = percent/100
        y = round(203+710*t)
        coordinates.append({"percent": percent, "reference": card[round(118+139*t), 180].astype(int).tolist(),
                            "old": old.getpixel((1170, y)), "new": new.getpixel((1170, y))})
    return coordinates


if __name__ == "__main__":
    root = Path(sys.argv[1])
    card = source(sys.argv[2])
    looks = json.loads(Path(__file__).with_name("reference_samples.json").read_text())["looks"]
    stats = {"profiles": curves(root, card, looks), "grids": framegrid(root, card)}
    if (root/"frame"/"portrait-angle.png").exists():
        stats["viewport"] = live(root)
    if len(sys.argv) > 3:
        stats["product_camera"] = product_comparison(root, card, sys.argv[3])
    for key, row in stats["profiles"].items():
        assert row["new"]["mae"] < row["old"]["mae"], (key, row)
        if key in ("blue", "ocean"):
            assert row["new_50_95"]["mae"] < 6
            ref, _, actual = row["halfway_reference_old_new"]
            assert abs(ref-actual) < .03
    (root/"curve-metrics.json").write_text(json.dumps(stats, indent=2)+"\n")
    print(json.dumps(stats, indent=2))
