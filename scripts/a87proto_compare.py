"""Side-by-side size check: A87 prototype vs the retail Brute.

    python scripts/a87proto_compare.py [out.png] [frames...]

Both sheets are drawn at the same zoom on the same canvas, so any difference
in size, foot position or silhouette line is real rather than an artefact of
how the preview was cropped.  This is the check that decides whether the
prototype is in the same size class as the unit it replaces.
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "tools", "py", "pkg"))

from build_zjtr_mcv_assets import find_game_file          # noqa: E402
from a87proto_sheet_from_shp import (                      # noqa: E402
    frame_image, load_palette, read_frames,
)
from PIL import Image, ImageDraw                           # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ZOOM = 3
LABEL = 16


def sheet_of(blob):
    _zero, w, h, count = struct.unpack_from("<HHHH", blob, 0)
    return read_frames(blob), w, h, count


def main():
    argv = sys.argv[1:]
    out = argv[0] if argv else os.path.join(ROOT, "assets", "generated",
                                            "_proto_vs_brute.png")
    picks = [int(a) for a in argv[1:]] or [0, 2, 4, 6, 8, 10, 12, 14]

    palette = load_palette()
    with open(os.path.join(ROOT, "mod", "a87proto.shp"), "rb") as fh:
        proto_blob = fh.read()
    ours, cw, ch, ocount = sheet_of(proto_blob)
    brute, bw, bh, bcount = sheet_of(find_game_file("brute.shp"))
    canvas_w = max(cw, bw)
    canvas_h = max(ch, bh)
    print(f"[cmp] proto {cw}x{ch} ({ocount} frames) vs brute {bw}x{bh} ({bcount} frames)")

    cell_w, cell_h = canvas_w * ZOOM, canvas_h * ZOOM
    sheet = Image.new("RGB", (len(picks) * cell_w, cell_h * 2 + LABEL * 2),
                      (26, 28, 32))
    draw = ImageDraw.Draw(sheet)
    draw.text((6, 2), "retail BRUTE", fill=(232, 226, 214))
    draw.text((6, cell_h + LABEL + 2), "A87 PROTOTYPE", fill=(232, 226, 214))

    for slot, index in enumerate(picks):
        ox = slot * cell_w
        if index < bcount:
            image = frame_image(brute[index], palette, canvas_w, canvas_h)
            sheet.paste(image.resize((cell_w, cell_h), Image.Resampling.NEAREST),
                        (ox, LABEL))
            x, y, w, h, _px = brute[index]
            draw.text((ox + 4, LABEL + cell_h - 12), f"{w}x{h} b{y + h}",
                      fill=(255, 236, 196))
        if index < ocount:
            image = frame_image(ours[index], palette, canvas_w, canvas_h)
            sheet.paste(image.resize((cell_w, cell_h), Image.Resampling.NEAREST),
                        (ox, cell_h + LABEL * 2))
            x, y, w, h, _px = ours[index]
            draw.text((ox + 4, cell_h + LABEL * 2 + cell_h - 12),
                      f"{w}x{h} b{y + h}", fill=(196, 236, 255))

    sheet.save(out)
    print(f"[cmp] {out} {sheet.size}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
