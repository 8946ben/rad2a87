"""Tile the rendered prototype facings into one contact sheet."""
import glob
import os
import sys

from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

LABELS = ["N", "NW", "W", "SW", "S", "SE", "E", "NE"]


def main() -> int:
    source = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        ROOT, "tools", "blender_out", "a87proto")
    target = sys.argv[2] if len(sys.argv) > 2 else os.path.join(
        ROOT, "assets", "generated", "_proto_preview.png")
    zoom = int(sys.argv[3]) if len(sys.argv) > 3 else 2

    files = []
    for index in range(8):
        match = glob.glob(os.path.join(source, f"proto_f{index}_*.png"))
        if not match:
            raise SystemExit(f"missing facing {index} in {source}")
        files.append(match[0])

    images = [Image.open(path).convert("RGBA") for path in files]
    width, height = images[0].size
    tile_w, tile_h = width * zoom, height * zoom
    label_h = 22
    canvas = Image.new("RGB", (4 * tile_w, 2 * (tile_h + label_h)), (26, 28, 32))
    draw = ImageDraw.Draw(canvas)

    for index, image in enumerate(images):
        col, row = index % 4, index // 4
        ox, oy = col * tile_w, row * (tile_h + label_h)
        scaled = image.resize((tile_w, tile_h), Image.Resampling.LANCZOS)
        canvas.paste(scaled, (ox, oy), scaled)
        draw.text((ox + 8, oy + tile_h + 5), f"f{index} {LABELS[index]}",
                  fill=(235, 235, 225))

    canvas.save(target)
    print(f"[sheet] {target} {canvas.size}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
