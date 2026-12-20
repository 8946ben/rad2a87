"""Render SHP frames back to PNG for visual inspection.

RA2's unit palette reserves index 0 for "transparent", but that slot still
carries a visible RGB colour.  A naive RGBA export therefore shows the whole
silhouette painted in that colour, so the frames are composited over an
opaque background instead of being written out with an alpha channel.
"""
import os
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "tools", "py", "pkg"))

from build_zjtr_mcv_assets import find_game_file          # noqa: E402
from PIL import Image, ImageDraw                          # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_palette():
    raw = find_game_file("unittem.pal")
    return [tuple(min(255, c * 4) for c in raw[i:i + 3]) for i in range(0, 768, 3)]


def read_frames(blob: bytes):
    _zero, _cw, _ch, count = struct.unpack_from("<HHHH", blob, 0)
    out = []
    for index in range(count):
        base = 8 + index * 24
        x, y, w, h, flags = struct.unpack_from("<HHHHH", blob, base)
        offset = struct.unpack_from("<I", blob, base + 20)[0]
        pixels = bytearray(w * h)
        if flags == 3:
            pos = offset
            for row in range(h):
                if pos + 2 > len(blob):
                    break
                length = struct.unpack_from("<H", blob, pos)[0]
                pos += 2
                end = min(len(blob), pos + length - 2)
                col = 0
                while pos < end and col < w:
                    value = blob[pos]
                    pos += 1
                    if value:
                        pixels[row * w + col] = value
                        col += 1
                    else:
                        if pos >= len(blob):
                            break
                        col += blob[pos]
                        pos += 1
        elif flags == 1:
            pixels[:w * h] = blob[offset:offset + w * h]
        out.append((x, y, w, h, pixels))
    return out


def frame_image(entry, palette, canvas_w, canvas_h, background=(236, 238, 242)):
    x, y, w, h, pixels = entry
    image = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    image.putdata([(*palette[v], 0 if v == 0 else 255) for v in pixels])
    canvas = Image.new("RGBA", (canvas_w, canvas_h), (*background, 255))
    canvas.alpha_composite(image, (x, y))
    return canvas.convert("RGB")


def main() -> int:
    if len(sys.argv) < 2:
        raise SystemExit("usage: a87proto_sheet_from_shp.py <shp> [out.png] [frames]")
    shp_path = sys.argv[1]
    out_path = sys.argv[2] if len(sys.argv) > 2 else os.path.join(
        ROOT, "assets", "generated", "_proto_from_shp.png")
    picks = [int(a) for a in sys.argv[3:]] if len(sys.argv) > 3 else \
        [0, 4, 32, 37, 56, 90, 120, 160]

    with open(shp_path, "rb") as fh:
        blob = fh.read()
    _zero, canvas_w, canvas_h, count = struct.unpack_from("<HHHH", blob, 0)
    frames = read_frames(blob)
    palette = load_palette()

    zoom = 3
    cell_w, cell_h = canvas_w * zoom, canvas_h * zoom
    cols = min(4, len(picks))
    rows = (len(picks) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * cell_w, rows * (cell_h + 18)), (22, 24, 28))
    draw = ImageDraw.Draw(sheet)

    for slot, index in enumerate(picks):
        if index >= count:
            continue
        image = frame_image(frames[index], palette, canvas_w, canvas_h)
        zoomed = image.resize((cell_w, cell_h), Image.Resampling.NEAREST)
        ox = (slot % cols) * cell_w
        oy = (slot // cols) * (cell_h + 18) + 18
        sheet.paste(zoomed, (ox, oy))
        draw.text((ox + 6, oy - 15), f"f{index}", fill=(235, 235, 225))

    sheet.save(out_path)
    print(f"[sheet] {out_path} {sheet.size} from {shp_path} "
          f"({count} frames, canvas {canvas_w}x{canvas_h})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
