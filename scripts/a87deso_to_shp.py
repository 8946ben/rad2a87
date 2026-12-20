"""Assemble the rendered A87 caster frames into a RA2 SHP.

    python scripts/a87deso_to_shp.py <frame_dir> <out.shp>

Geometry follows the retail Desolator it replaces, so the unit keeps the same
126x88 canvas and sits where the original art did:

  * canvas 126x88;
  * 322 action frames followed by 322 empty frames for the shadow slot,
    which is what deso.shp carries;
  * the content bottom lands on the foot line, measured from the retail
    sprite at y=50 of 88 (frame 0 sits at (53,13,20x34), bottom 47; the
    median across the whole action set is 50);
  * one common scale for every frame, driven by the tallest single frame -
    not by the union of all frames.  The union over-counts because every
    frame is anchored by its own feet, and using it makes the sprite small
    enough that it stops reading.

The dark outline is already in the render; this script only scales, quantises
against unittem.pal and writes the SHP.
"""
import json
import os
import sys

from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "tools", "py", "pkg"))

from a87proto_to_shp import (                         # noqa: E402
    load_palette, quantise, write_shp,
)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CANVAS_W, CANVAS_H = 126, 88
# The tallest frame maps to this many pixels.  The retail Desolator's Ready
# frame is 34 px tall and its walking peak is 38, so 37 puts this unit on the
# same scale; at 34 the Ready frame came out 31 px and the caster read as a
# smaller unit than the one it replaces.
SPRITE_HEIGHT = 37
# content bottom at 57 % of the canvas, matching the retail foot line of y=50
FOOT_LINE = 50


def main() -> int:
    if len(sys.argv) < 3:
        raise SystemExit("usage: a87deso_to_shp.py <frame_dir> <out.shp>")
    frame_dir, out_path = sys.argv[1], sys.argv[2]

    with open(os.path.join(frame_dir, "manifest.json"), encoding="utf-8") as fh:
        manifest = json.load(fh)

    palette = load_palette()
    print(f"[shp] {len(manifest)} frames, canvas {CANVAS_W}x{CANVAS_H}")

    raw = []
    for entry in manifest:
        raw.append(Image.open(os.path.join(frame_dir, entry["file"]))
                   .convert("RGBA"))
    working_w, working_h = raw[0].size

    tallest = 0
    widest = 0
    for image in raw:
        bbox = image.getbbox()
        if not bbox:
            continue
        tallest = max(tallest, bbox[3] - bbox[1])
        widest = max(widest, bbox[2] - bbox[0])
    tallest = max(1, tallest)
    scale = SPRITE_HEIGHT / tallest
    print(f"[shp] tallest {tallest}, widest {widest}, factor {scale:.4f}")

    frames = []
    placed = []
    for entry in manifest:
        image = raw[entry["index"]] if entry["index"] < len(raw) else raw[0]
        canvas = Image.new("RGBA", (CANVAS_W, CANVAS_H), (0, 0, 0, 0))
        bbox = image.getbbox()
        if bbox:
            cropped = image.crop(bbox)
            w = max(1, round(cropped.width * scale))
            h = max(1, round(cropped.height * scale))
            resized = cropped.resize((w, h), Image.Resampling.LANCZOS)
            x = (CANVAS_W - w) // 2
            y = max(0, FOOT_LINE - h)
            canvas.paste(resized, (x, y), resized)
            placed.append((entry["index"], entry["action"], w, h, x, y))
        frames.append(quantise(canvas, palette, CANVAS_W, CANVAS_H))

    frames.extend([None] * len(frames))
    count = write_shp(out_path, CANVAS_W, CANVAS_H, frames, palette)
    size = os.path.getsize(out_path)
    print(f"[shp] wrote {out_path}: {count} frames, {size} bytes")

    widths = [p[2] for p in placed]
    heights = [p[3] for p in placed]
    print(f"[shp] content w {min(widths)}..{max(widths)}, "
          f"h {min(heights)}..{max(heights)}")
    print(f"[shp] footprint at ready (f4): "
          f"{[p for p in placed if p[0] == 4]}")

    preview = os.path.join(ROOT, "assets", "generated", "_deso_shp_preview.png")
    os.makedirs(os.path.dirname(preview), exist_ok=True)
    picks = [0, 4, 32, 86, 134, 164, 292, 299]
    sheet = Image.new("RGB", (CANVAS_W * 4, CANVAS_H * 2), (24, 26, 30))
    slot = 0
    for index in picks:
        # a partial run (a probe subset) has no frame at every pick; skip
        # rather than crash so the same script serves both
        if index >= len(manifest):
            continue
        frame = frames[index]
        image = Image.new("RGBA", (CANVAS_W, CANVAS_H), (0, 0, 0, 0))
        image.putdata([(*palette[v], 0 if v == 0 else 255) for v in frame])
        sheet.paste(image, ((slot % 4) * CANVAS_W, (slot // 4) * CANVAS_H),
                    image)
        slot += 1
    sheet.save(preview)
    print(f"[shp] preview {preview}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
