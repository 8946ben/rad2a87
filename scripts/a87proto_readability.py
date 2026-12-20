"""Readability check for the A87 prototype sprites.

    python scripts/a87proto_readability.py <png_dir> <out.png> <frame...>

Each frame is shown twice: at the size it will actually occupy on screen
(40x51 px content, nearest-neighbour upscaled for viewing) and at a large
size, so it is obvious which details survive sprite resolution.

The pass/fail criterion is deliberately blunt: at 40x51 the unit has to keep
a white plump body, two light sclera discs with dark pupils, a dark red mouth
band, and two antennae.  Big-render beauty does not count.
"""
import os
import sys

from PIL import Image

CONTENT_H = 51
CONTENT_W = 40
SCALE = 4
TILE_W, TILE_H = 170, 500
PAPER = (238, 238, 238)


def load_frame(path):
    im = Image.open(path).convert("RGBA")
    box = im.getbbox()
    if box is None:
        return None
    return im.crop(box)


def fit_content(im, budget_w=CONTENT_W, budget_h=CONTENT_H):
    """Scale the sprite content into the retail pixel budget, keeping aspect."""
    w, h = im.size
    ratio = min(budget_w / w, budget_h / h)
    return im.resize((max(1, round(w * ratio)), max(1, round(h * ratio))),
                     Image.LANCZOS)


def tile(actual, big):
    canvas = Image.new("RGB", (TILE_W, TILE_H), PAPER)
    # actual-size sprite, nearest upscale so pixels stay square
    up = actual.resize((actual.width * SCALE, actual.height * SCALE),
                       Image.NEAREST)
    canvas.paste(up, ((TILE_W - up.width) // 2, 12), up)
    # large reference render underneath
    bw = min(TILE_W - 10, big.width)
    scaled = big.resize((bw, round(big.height * bw / big.width)), Image.LANCZOS)
    if scaled.height > TILE_H - 250:
        scaled = scaled.resize((round(scaled.width * (TILE_H - 250) / scaled.height),
                                TILE_H - 250), Image.LANCZOS)
    canvas.paste(scaled, ((TILE_W - scaled.width) // 2, 250), scaled)
    return canvas


def main():
    argv = sys.argv[1:]
    src_dir, out_path = argv[0], argv[1]
    frames = [int(a) for a in argv[2:]] or [0, 2, 4]
    tiles = []
    for index in frames:
        path = os.path.join(src_dir, f"frame_{index:03d}.png")
        big = load_frame(path)
        if big is None:
            continue
        actual = fit_content(big)
        tiles.append(tile(actual, big))
        print(f"frame {index}: content {big.width}x{big.height} "
              f"-> sprite {actual.width}x{actual.height}")
    if not tiles:
        print("no frames")
        return 1
    sheet = Image.new("RGB", (TILE_W * len(tiles), TILE_H), PAPER)
    for i, t in enumerate(tiles):
        sheet.paste(t, (i * TILE_W, 0))
    sheet.save(out_path)
    print(f"saved {out_path} {sheet.size}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
