"""Assemble the rendered A87 prototype frames into a RA2 SHP.

    python scripts/a87proto_to_shp.py <frame_dir> <out.shp> [canvas_w] [canvas_h]

The frames arrive at a large working resolution.  They get scaled down with
one common factor, dropped into a canvas that follows the retail Brute
geometry, and then stored with the retail layout: 285 action frames in
facing-major order followed by 285 empty frames the engine uses as the
shadow slot.

Retail geometry, measured from the vanilla MIX files:

  * frames are cropped to their own content and carry the offset of that
    content inside the canvas - the retail GI has frame 0 at
    (32, 7, 13x29) and frame 1 at (27, 9, 18x27);
  * the content sits horizontally centred on the canvas;
  * the content bottom lands at roughly 57% of the canvas height
    (GI 56%, Snipe 57%, Brute 59%, Tanya 57%), which is where the engine
    expects the unit's feet;
  * a retail infantry sprite is small - the GI is 13x29 px, the Brute
    38x34 px - so the prototype is scaled to the same order of magnitude
    instead of filling the canvas.
"""
import json
import os
import struct
import sys

from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "tools", "py", "pkg"))

from build_zjtr_mcv_assets import (                   # noqa: E402
    find_game_file, nearest_index, rle_zero_ts,
)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# house colour range in unittem.pal; the grub must not be tinted by it
HOUSE_RANGE = range(16, 32)

# How tall the common bounding box of all 285 frames maps to on screen, in
# pixels.
#
# This must stay <= the foot line (canvas_h * FOOT_LINE_RATIO), otherwise
# `origin_y = foot_line - target_h` clamps to 0 and the content starts at the
# top of the canvas with its feet near the bottom edge.  At 84 against a
# foot line of 56 that put every frame ~20% lower than retail.
SPRITE_HEIGHT = 56

# Where the sprite's feet go, measured from the top of the canvas.  The
# retail units put their content bottom at 55-59% of the canvas height.
FOOT_LINE_RATIO = 0.58


def load_palette():
    raw = find_game_file("unittem.pal")
    return [tuple(min(255, c * 4) for c in raw[i:i + 3]) for i in range(0, 768, 3)]


def quantise(image: Image.Image, palette, width: int, height: int) -> bytearray:
    """Convert an RGBA frame into indexed pixels."""
    pixels = bytearray(width * height)
    cache: dict[tuple[int, int, int], int] = {}
    house = set(HOUSE_RANGE)
    for index, (r, g, b, a) in enumerate(image.getdata()):
        if a < 72:
            continue
        key = (r, g, b)
        value = cache.get(key)
        if value is None:
            value = nearest_index((r, g, b), palette)
            # the grub is cream and pink; a house colour would ruin it
            while value in house:
                value = (value + 1) % 256
                if value in house:
                    value = 32
            cache[key] = value
        pixels[index] = value
    return pixels


def frame_crop(frame: bytearray, width: int, height: int):
    """Bounding box of the non-transparent pixels, plus the cropped data."""
    min_x, min_y = width, height
    max_x = max_y = -1
    for y in range(height):
        base = y * width
        for x in range(width):
            if frame[base + x]:
                if x < min_x:
                    min_x = x
                if x > max_x:
                    max_x = x
                if y < min_y:
                    min_y = y
                if y > max_y:
                    max_y = y
    if max_x < 0:
        return 0, 0, 0, 0, b""
    x0, y0 = min_x, min_y
    w = max_x - min_x + 1
    h = max_y - min_y + 1
    cropped = bytearray(w * h)
    for y in range(h):
        source = (y0 + y) * width + x0
        cropped[y * w:(y + 1) * w] = frame[source:source + w]
    return x0, y0, w, h, bytes(cropped)


def write_shp(path: str, width: int, height: int, frames, palette) -> int:
    """Write a TS/RA2 SHP with RLE-Zero frames.

    Frames are cropped to their own content and stored with the offset of
    that content inside the canvas, exactly like the retail sprites.

    Every frame must contribute a full 24-byte header entry.  The colour
    field is always four bytes wide, so an empty shadow slot still has to
    carry four zero bytes; writing a short tuple there shrinks the header
    table below header_size and shifts every frame offset, which corrupts
    every frame in the file.
    """
    header_size = 8 + len(frames) * 24
    payload = bytearray()
    infos = []
    for frame in frames:
        if frame is None:
            infos.append((0, 0, 0, 0, 0, b"\x00\x00\x00\x00", 0, 0))
            continue
        x, y, fw, fh, crop = frame_crop(frame, width, height)
        while (header_size + len(payload)) % 8:
            payload.append(0)
        offset = header_size + len(payload) if crop else 0
        encoded = rle_zero_ts(crop, fw, fh) if crop else b""
        payload.extend(encoded)
        opaque = [palette[value] for value in crop if value and value != 1]
        if opaque:
            avg = tuple(sum(pixel[channel] for pixel in opaque) // len(opaque)
                        for channel in range(3))
        else:
            avg = (0, 0, 0)
        infos.append((x, y, fw, fh, 3, bytes((*avg, 0)), 0, offset))

    data = bytearray(struct.pack("<HHHH", 0, width, height, len(frames)))
    for x, y, w, h, flags, colour, reserved, offset in infos:
        data.extend(struct.pack("<HHHHI", x, y, w, h, flags))
        data.extend(colour)
        data.extend(struct.pack("<II", reserved, offset))
    data.extend(payload)

    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data)
    return len(frames)


def main() -> int:
    if len(sys.argv) < 3:
        raise SystemExit(
            "usage: a87proto_to_shp.py <frame_dir> <out.shp> [canvas_w] [canvas_h]")
    frame_dir = sys.argv[1]
    out_path = sys.argv[2]
    canvas_w = int(sys.argv[3]) if len(sys.argv) > 3 else 134
    canvas_h = int(sys.argv[4]) if len(sys.argv) > 4 else 96

    with open(os.path.join(frame_dir, "manifest.json"), encoding="utf-8") as fh:
        manifest = json.load(fh)

    palette = load_palette()
    print(f"[shp] {len(manifest)} frames, canvas {canvas_w}x{canvas_h}")

    # 1. load every frame at working resolution
    raw = []
    for entry in manifest:
        path = os.path.join(frame_dir, entry["file"])
        raw.append(Image.open(path).convert("RGBA"))
    working_w, working_h = raw[0].size

    # 2. find the common bounding box so every frame shares one scale
    min_x, min_y = working_w, working_h
    max_x = max_y = -1
    for image in raw:
        bbox = image.getbbox()
        if not bbox:
            continue
        min_x = min(min_x, bbox[0])
        min_y = min(min_y, bbox[1])
        max_x = max(max_x, bbox[2])
        max_y = max(max_y, bbox[3])
    box_w = max(1, max_x - min_x)
    box_h = max(1, max_y - min_y)
    print(f"[shp] common bbox {min_x},{min_y} .. {max_x},{max_y} = {box_w}x{box_h}")

    # 3. one common scale for every frame, so the animation stays coherent.
    #
    # Driven by the tallest SINGLE frame, not by the union box: since each
    # frame is placed by its own feet, the union height over-counts and the
    # scale comes out too small (which is what pushed the sprite down to
    # 25x33 while the Brute sits at 39x31).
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
    print(f"[shp] tallest frame {tallest}, widest {widest}, "
          f"factor {scale:.4f} -> tallest on screen {SPRITE_HEIGHT}px")

    # 4. the retail foot line every frame's content bottom sits on
    foot_line = int(round(canvas_h * FOOT_LINE_RATIO))
    print(f"[shp] foot line {foot_line} ({FOOT_LINE_RATIO:.0%} of {canvas_h})")

    # 5. crop, paste and quantise every frame into the same canvas
    #
    # Each frame is cropped on its own and placed by its own feet, the way
    # the retail sprites are built: the common bbox above only fixes the
    # scale, it does not fix the position.  Placing every frame at the same
    # origin instead leaves the feet scattered between 43% and 58% of the
    # canvas, because different facings project the body to different depths
    # and the unit visibly bobs when it turns.
    frames = []
    for entry in manifest:
        image = raw[entry["index"]] if entry["index"] < len(raw) else raw[0]
        canvas = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
        bbox = image.getbbox()
        if bbox:
            cropped = image.crop(bbox)
            w = max(1, round(cropped.width * scale))
            h = max(1, round(cropped.height * scale))
            resized = cropped.resize((w, h), Image.Resampling.LANCZOS)
            x = (canvas_w - w) // 2
            y = max(0, foot_line - h)
            canvas.paste(resized, (x, y), resized)
        frames.append(quantise(canvas, palette, canvas_w, canvas_h))

    # 6. append the empty shadow frames the engine expects
    frames.extend([None] * len(frames))

    count = write_shp(out_path, canvas_w, canvas_h, frames, palette)
    size = os.path.getsize(out_path)
    print(f"[shp] wrote {out_path}: {count} frames, {size} bytes")

    preview = os.path.join(ROOT, "assets", "generated", "_proto_shp_preview.png")
    os.makedirs(os.path.dirname(preview), exist_ok=True)
    sheet = Image.new("RGB", (canvas_w * 4, canvas_h * 2), (24, 26, 30))
    picks = [0, 4, 32, 37, 60, 90, 120, 160]
    for slot, index in enumerate(picks):
        frame = frames[index]
        image = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
        image.putdata([(*palette[v], 0 if v == 0 else 255) for v in frame])
        sheet.paste(image, ((slot % 4) * canvas_w, (slot // 4) * canvas_h), image)
    sheet.save(preview)
    print(f"[shp] preview {preview}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
