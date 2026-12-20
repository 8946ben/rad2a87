# -*- coding: utf-8 -*-
"""Build A87 infantry sidebar cameos from the retail GI icon.

The Traditional-Chinese release bakes the unit name into the cameo artwork
(``giicon.shp`` literally has the four glyphs for "American GI" drawn into the
bottom rows), so swapping the CSF label is not enough - the picture has to be
redrawn.

Output: mod/a87nicon.shp, mod/a87blueicon.shp, mod/a87yellowicon.shp
        60x48 single-frame TS/RA2 SHP, cameo.pal, RLE-Zero.

Usage:
    python scripts/build_a87n_cameo.py
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools" / "py" / "pkg"))
sys.path.insert(0, str(ROOT / "scripts"))

import ra2mix  # noqa: E402
from build_zjtr_mcv_assets import write_shp_frames  # noqa: E402


GAME = ROOT / "rad2"
MOD = ROOT / "mod"
PREVIEW_DIR = ROOT / "assets" / "generated"
TOP_MIXES = ("ra2md.mix", "ra2.mix", "langmd.mix", "language.mix")

CANVAS = (60, 48)
LABEL_TOP = 35              # first row of the flat label strip
LABEL_RGB = (24, 26, 30)
TEXT_RGB = (246, 246, 242)
SHADOW_RGB = (8, 8, 10)
# Latin glyphs at the same size as the CJK ones look shrunken in a 60px cameo
# (a 12px capital is only ~8px tall). Render "A87" one step larger in a bold
# face and align both runs on the same baseline.
FONT_CN = "C:/Windows/Fonts/msyhbd.ttc"
FONT_NUM = "C:/Windows/Fonts/arialbd.ttf"
SIZE_CN = 12
SIZE_NUM = 14

VARIANTS = {
    "green": (("新兵", "A87"), (74, 250, 96), "a87nicon.shp"),
    "blue": (("藍牌", "A87"), (74, 140, 255), "a87blueicon.shp"),
    "yellow": (("黃牌", "A87"), (255, 220, 64), "a87yellowicon.shp"),
}


def walk(blob: bytes, wanted: str, depth: int = 0):
    try:
        files = ra2mix.read(mix_data=blob)
    except Exception:
        return None
    for filename, data in files.items():
        if filename.lower() == wanted:
            return data
        if filename.lower().endswith(".mix") and depth < 3:
            found = walk(data, wanted, depth + 1)
            if found is not None:
                return found
    return None


def find_asset(name: str):
    for top in TOP_MIXES:
        path = GAME / top
        if not path.exists():
            continue
        found = walk(path.read_bytes(), name)
        if found:
            return found
    raise SystemExit(f"{name} not found in the game MIX files")


def decode_single(blob: bytes):
    zero, width, height, count = struct.unpack_from("<HHHH", blob, 0)
    x, y, fw, fh = struct.unpack_from("<HHHH", blob, 8)
    flags = struct.unpack_from("<I", blob, 16)[0]
    offset = struct.unpack_from("<I", blob, 28)[0]
    pixels = bytearray(fw * fh)
    if flags == 1:
        raw = blob[offset : offset + fw * fh]
        pixels[: len(raw)] = raw
    else:
        pos = offset
        for row in range(fh):
            line_len = struct.unpack_from("<H", blob, pos)[0]
            pos += 2
            end = pos + line_len - 2
            col = 0
            while pos < end and col < fw:
                value = blob[pos]
                pos += 1
                if value:
                    pixels[row * fw + col] = value
                    col += 1
                else:
                    col += blob[pos]
                    pos += 1
    return width, height, fw, fh, bytes(pixels)


def nearest(palette, rgb) -> int:
    best, best_distance = 1, 1 << 62
    for index, (pr, pg, pb) in enumerate(palette[1:], 1):
        distance = 3 * (rgb[0] - pr) ** 2 + 4 * (rgb[1] - pg) ** 2 + 2 * (rgb[2] - pb) ** 2
        if distance < best_distance:
            best, best_distance = index, distance
    return best


def quantize(image: Image.Image, palette) -> bytes:
    out = bytearray(image.width * image.height)
    cache: dict[tuple[int, int, int], int] = {}
    pixels = image.get_flattened_data() if hasattr(image, "get_flattened_data") else image.getdata()
    for index, (r, g, b, a) in enumerate(pixels):
        if a < 64:
            continue
        key = (r, g, b)
        if key not in cache:
            cache[key] = nearest(palette, key)
        out[index] = cache[key]
    return bytes(out)


def helmet_antennae(draw: ImageDraw.ImageDraw, colour, top_y: int = 7,
                    left_x: int = 24, right_x: int = 38) -> None:
    """Grow the two antennae out of the soldier's helmet, matching the SHP art.

    The cameo is a head-and-shoulders portrait, so the antennae get 7 rows above
    the crown instead of the 6 the in-game sprite has. Stalks are mid grey (the
    sky behind them is pale), lamps are 3x3 with dimmed corners.
    """
    stalk = (96, 98, 104, 255)
    for x in (left_x, right_x):
        for y in range(top_y - 3, top_y + 1):
            draw.point((x, y), fill=stalk)
        cy = top_y - 5
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                draw.point((x + dx, cy + dy), fill=(*colour, 255))
        # bright core so the lamp reads as a lit bulb at 1:1
        draw.point((x, cy), fill=(255, 255, 255, 255))


def draw_label(draw: ImageDraw.ImageDraw, cjk: str, latin: str,
               cn_font: ImageFont.FreeTypeFont, num_font: ImageFont.FreeTypeFont) -> None:
    """Draw the name as one baseline-aligned run, centred in the icon."""
    cn_w = cn_font.getlength(cjk)
    num_w = num_font.getlength(latin)
    gap = -1                                    # pull the digits back under the CJK
    total = cn_w + num_w + gap
    x0 = (CANVAS[0] - total) / 2
    baseline = CANVAS[1] - 2
    for dx, dy, fill in ((1, 1, SHADOW_RGB), (0, 0, TEXT_RGB)):
        draw.text((x0 + dx, baseline + dy), cjk, font=cn_font, fill=(*fill, 255), anchor="ls")
        draw.text((x0 + cn_w + gap + dx, baseline + dy), latin, font=num_font,
                  fill=(*fill, 255), anchor="ls")


def build_variant(base: Image.Image, palette, label, colour) -> Image.Image:
    cjk, latin = label
    image = base.copy()
    draw = ImageDraw.Draw(image)

    # flat label strip so the old baked-in name never bleeds through
    draw.rectangle((0, LABEL_TOP, CANVAS[0] - 1, CANVAS[1] - 1), fill=(*LABEL_RGB, 255))
    draw.line((0, LABEL_TOP, CANVAS[0] - 1, LABEL_TOP), fill=(*colour, 255))

    cn_font = ImageFont.truetype(FONT_CN, SIZE_CN)
    num_font = ImageFont.truetype(FONT_NUM, SIZE_NUM)
    draw_label(draw, cjk, latin, cn_font, num_font)

    helmet_antennae(draw, colour)
    return image


def main() -> int:
    icon_blob = find_asset("giicon.shp")
    pal_raw = find_asset("cameo.pal")
    if len(pal_raw) != 768:
        raise SystemExit(f"unexpected cameo.pal size {len(pal_raw)}")
    palette = [tuple(min(255, c * 4) for c in pal_raw[i : i + 3]) for i in range(0, 768, 3)]

    width, height, fw, fh, pixels = decode_single(icon_blob)
    print(f"[base] giicon.shp canvas={width}x{height} frame={fw}x{fh}")
    base = Image.new("RGBA", (fw, fh), (0, 0, 0, 0))
    base.putdata([(*palette[v], 0 if v == 0 else 255) for v in pixels])

    built = []
    for name, (label, colour, filename) in VARIANTS.items():
        image = build_variant(base, palette, label, colour)
        indices = quantize(image, palette)
        target = MOD / filename
        w, h, count = write_shp_frames(target, fw, fh, [indices], palette)
        print(f"[{name}] {target.relative_to(ROOT)} {w}x{h} {count} frame "
              f"{target.stat().st_size}B label={''.join(label)}")
        built.append((name, image))

    PREVIEW_DIR.mkdir(parents=True, exist_ok=True)
    sheet = Image.new("RGBA", (len(built) * (fw * 4 + 8) + 8, fh * 4 + 16), (28, 28, 32, 255))
    for slot, (name, image) in enumerate(built):
        sheet.alpha_composite(image.resize((fw * 4, fh * 4), Image.Resampling.NEAREST),
                              (8 + slot * (fw * 4 + 8), 8))
    preview = PREVIEW_DIR / "a87n_cameo_preview.png"
    sheet.save(preview)
    print(f"[preview] {preview.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
