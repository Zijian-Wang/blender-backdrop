"""Check saved Blender PNGs and make a contact sheet for offline acceptance."""

from pathlib import Path
import struct
import sys

from PIL import Image, ImageChops, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
PRESETS = ("paper", "mist", "sage", "slate", "blue", "ocean", "daylight", "saffron", "blush")


def inspect_sizes(evidence):
    for name, dimensions in (("2k-landscape", (2048, 1152)), ("4k-portrait", (2160, 3840)),
                             ("8k-landscape", (8192, 4608))):
        path = evidence / "sizes" / f"{name}.png"
        with path.open("rb") as file:
            header = file.read(26)
        assert header[:16] == b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR"
        width, height, depth, color_type = struct.unpack(">IIBB", header[16:])
        assert (width, height) == dimensions and (depth, color_type) == (16, 6)
        with Image.open(path) as image:
            x, y = round(width * 0.035), round(height * 0.92)
            step = round(min(width, height) * 0.05)
            base, right, up = (image.getpixel(pt) for pt in ((x, y), (x + step, y), (x, y - step)))
            assert base[3] == right[3] == up[3] == 255
            assert right[0] > base[0] + 1
            error = max(abs(a - b) for a, b in zip(right, up))
            assert error <= 1, (name, base, right, up)
        print(f"PASS {name}: {width}x{height}, RGBA {depth}-bit, 45° equal-axis samples {right}/{up} (±{error} 8-bit)")


def inspect_thumbnails(evidence):
    render_dir = evidence / "thumbnails"
    installed = ROOT / "extension" / "thumbnails"
    for look in PRESETS:
        assert (render_dir / f"{look}.png").read_bytes() == (installed / f"{look}.png").read_bytes()
    with Image.open(render_dir / "mist.png") as icon, Image.open(render_dir / "mist-repeat.png") as repeat:
        assert ImageChops.difference(icon.convert("RGB"), repeat.convert("RGB")).getbbox() is None
        color_steps = ((0.05, 0.08), (0.48, 0.08), (0.94, 0.08), (0.06, 0.90), (0.93, 0.90))
        with Image.open(evidence / "cycles" / "03-background-cool-mist.png") as png:
            deltas = []
            for u, v in color_steps:
                a = icon.getpixel((round(u * (icon.width - 1)), round(v * (icon.height - 1))))
                b = png.getpixel((round(u * (png.width - 1)), round(v * (png.height - 1))))
                deltas.append(max(abs(left - right) for left, right in zip(a, b)))
        assert max(deltas) <= 2, deltas
    print(f"PASS all 9 installed PNGs equal their Blender renders; Cool Mist RGB repeat exact; AgX full PNG sample deltas {deltas}")


def contact_sheet(evidence, target):
    rows = (
        ("01   Background only", ("03-background-cool-mist", "04-background-saffron"),
         ("Cool Mist", "Saffron")),
        ("02   Environment override", ("04-background-saffron", "05-background-hdri"),
         ("Original World", "Cool softboxes · HDRI")),
        ("03   Independent HDRI controls", ("06-hdri-rotation", "07-hdri-strength", "08-hdri-image"),
         ("Rotation · 112°", "Strength · 0.20", "Alternate HDRI")),
    )
    try:
        title = ImageFont.truetype("DejaVuSans.ttf", 26)
        label = ImageFont.truetype("DejaVuSans.ttf", 17)
    except OSError:
        title, label = ImageFont.load_default(size=26), ImageFont.load_default(size=17)
    sheet = Image.new("RGB", (1104, 938), "#151a21")
    draw = ImageDraw.Draw(sheet)
    for index, (heading, sources, labels) in enumerate(rows):
        y = 24 + index * 303
        draw.text((25, y), heading, font=title, fill="#f5f5f0")
        for column, (name, caption) in enumerate(zip(sources, labels)):
            x = 25 + column * 358
            with Image.open(evidence / "cycles" / f"{name}.png") as source:
                tile = source.convert("RGB")
                tile.thumbnail((330, 225), Image.Resampling.LANCZOS)
                sheet.paste(tile, (x, y + 43))
            draw.text((x, y + 271), caption, font=label, fill="#c8d0db")
    sheet.save(target)


if __name__ == "__main__":
    evidence = Path(sys.argv[1]).resolve()
    inspect_sizes(evidence)
    inspect_thumbnails(evidence)
    contact_sheet(evidence, evidence / "Backdrop comparisons.png")
