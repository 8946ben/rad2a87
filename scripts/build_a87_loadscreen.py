# -*- coding: utf-8 -*-
"""Build the A87 skirmish loading screen and country flag.

Inputs
------
images/A87阵营地图.jpg   country map (cropped to the square map panel)
images/A87阵营标.jpg     faction emblem (background is cut out)
images/A87阵营旗帜.png   faction flag (inner field is used)
ls800ustates.shp + mplsu.pal from ra2md.mix/ra2.mix (layout template)

Outputs
-------
mod/ls800zjtr.shp   800x600, one frame, flags=0 raw pixels (480,032 B)
mod/mplszjtr.pal    768-byte 6-bit VGA palette for the above
mod/zjtri.pcx       45x21 8-bit PCX used by Ares File.Flag

Usage
-----
    python scripts/build_a87_loadscreen.py

Then regenerate rules/CSF and deploy:
    python scripts/build_a87_faction.py
    python scripts/build_zjtr_strings.py
    powershell -File scripts/deploy.ps1
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tools" / "py" / "pkg"))

from a87_loadscreen_gdi_text import render  # noqa: E402
from build_zjtr_mcv_assets import find_game_file  # noqa: E402

W, H = 800, 600
MAP_PATH = ROOT / "images" / "A87阵营地图.jpg"
EMBLEM_PATH = ROOT / "images" / "A87阵营标.jpg"
FLAG_PATH = ROOT / "images" / "A87阵营旗帜.png"
SHP_OUT = ROOT / "mod" / "ls800zjtr.shp"
PAL_OUT = ROOT / "mod" / "mplszjtr.pal"
PCX_OUT = ROOT / "mod" / "zjtri.pcx"
PREVIEW_OUT = ROOT / "docs" / "evidence" / "loadscreen" / "a87_loadscreen_preview.png"

SLOGAN = [
    ("只有我知道", "Microsoft YaHei", False),
    ("Only I know", "Arial", False),
    ("私だけが知っている", "Yu Gothic UI", False),
    ("나만 알고 있다", "Malgun Gothic", False),
    ("Moi seul sais", "Arial", False),
    ("Nur ich weiß es", "Arial", False),
    ("Только я знаю", "Arial", False),
    ("Solo yo lo sé", "Arial", False),
    ("Solo io lo so", "Arial", False),
    ("Só eu sei", "Arial", False),
    ("أنا فقط أعرف", "Segoe UI", True),
    ("Solus ego scio", "Arial", False),
    ("Μόνο εγώ ξέρω", "Arial", False),
    ("Alleen ik weet het", "Arial", False),
    ("Bara jag vet", "Arial", False),
    ("Tylko ja wiem", "Arial", False),
    ("Sadece player biliyorum", "Arial", False),
    ("Chỉ mình tôi biết", "Arial", False),
    ("มีแค่ฉันที่รู้", "Leelawadee UI", False),
    ("केवल मैं जानता हूँ", "Nirmala UI", False),
    ("Nur mi scias", "Arial", False),
]


def load_retail_base() -> Image.Image:
    """Render the retail US loading screen with its own palette as the layout base."""
    blob = find_game_file("ls800ustates.shp")
    palette_raw = find_game_file("mplsu.pal")
    _zero, canvas_w, canvas_h, _count = struct.unpack_from("<HHHH", blob, 0)
    _x, _y, width, height, flags = struct.unpack_from("<HHHHH", blob, 8)
    offset = struct.unpack_from("<I", blob, 28)[0]
    if flags != 0:
        raise SystemExit("unexpected retail loading-screen frame flags")
    palette = [tuple(min(255, channel * 4) for channel in palette_raw[i:i + 3])
               for i in range(0, 768, 3)]
    pixels = blob[offset:offset + width * height]
    image = Image.new("RGB", (canvas_w, canvas_h), (0, 0, 0))
    target = image.load()
    for row in range(height):
        base = row * width
        for col in range(width):
            index = pixels[base + col]
            if index:
                target[col, row] = palette[index]
    return image


def cut_emblem() -> Image.Image:
    """Flood-fill the flat white studio background, then soften the antialiased rim."""
    image = Image.open(EMBLEM_PATH).convert("RGBA")
    w, h = image.size
    for seed in [(0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1),
                 (w // 2, 0), (w // 2, h - 1), (0, h // 2), (w - 1, h // 2)]:
        ImageDraw.floodfill(image, seed, (255, 255, 255, 0), thresh=120)
    pixels = np.array(image)
    mask = pixels[:, :, 3] > 0
    background = Image.fromarray(((~mask) * 255).astype(np.uint8))
    near_background = np.array(background.filter(ImageFilter.MaxFilter(21))) > 0
    rim = mask & near_background
    minimum = pixels[:, :, :3].astype(np.float32).min(axis=2)
    soft = np.clip((240.0 - minimum) / 32.0, 0, 1) * 255
    alpha = np.where(rim, soft, np.where(mask, 255.0, 0.0)).astype(np.uint8)
    alpha = np.array(Image.fromarray(alpha).filter(ImageFilter.GaussianBlur(0.5)))
    pixels[:, :, 3] = alpha
    result = Image.fromarray(pixels)
    ys, xs = np.nonzero(pixels[:, :, 3] > 8)
    return result.crop((xs.min() - 3, ys.min() - 3, xs.max() + 4, ys.max() + 4))


def compose() -> Image.Image:
    base = load_retail_base().convert("RGB")
    draw = ImageDraw.Draw(base)

    # Clear the retail US art; keep the surrounding panel frames.
    draw.rectangle((232, 8, 428, 172), fill=(8, 8, 24))       # parachutes
    draw.rectangle((18, 238, 430, 566), fill=(8, 8, 24))     # allied eagle
    draw.rectangle((466, 40, 752, 330), fill=(6, 6, 18))     # country map
    draw.rectangle((487, 392, 727, 518), fill=(6, 6, 18))    # country flag

    # Magenta halo behind the emblem.
    glow = Image.new("RGBA", base.size, (0, 0, 0, 0))
    glow_draw = ImageDraw.Draw(glow)
    for radius, alpha in [(300, 26), (220, 30), (150, 34)]:
        glow_draw.ellipse([225 - radius, 410 - radius, 225 + radius, 410 + radius],
                          fill=(180, 40, 160, alpha))
    glow = glow.filter(ImageFilter.GaussianBlur(46))
    base = Image.alpha_composite(base.convert("RGBA"), glow).convert("RGB")

    # Country map, cropped square around the worm and fitted to the panel.
    # The engine stretches the 4:3 background horizontally, so a 4:3 map crop
    # displays as the source's native 16:9 on a 16:9 screen. Crop inside the
    # source's own green border to avoid a double frame.
    country_map = Image.open(MAP_PATH).convert("RGB")
    inner = country_map.crop((60, 50, country_map.width - 60, country_map.height - 50))
    inner_w, inner_h = inner.size
    crop_w = inner_h * 4 // 3
    left = max(0, min(inner_w - crop_w, (inner_w - crop_w) // 2))
    crop = inner.crop((left, 0, left + crop_w, inner_h)).resize((286, 214), Image.LANCZOS)
    base.paste(crop, (466, 78))

    # Faction flag (the engine's map preview covers this panel in-game).
    flag = Image.open(FLAG_PATH).convert("RGBA")
    flag = flag.crop((60, 60, flag.width - 60, flag.height - 60))
    flag_w, flag_h = flag.size
    scale = min(240 / flag_w, 124 / flag_h)
    flag = flag.resize((int(flag_w * scale), int(flag_h * scale)), Image.LANCZOS)
    base.paste(flag, ((487 + 727) // 2 - flag.width // 2,
                      (392 + 518) // 2 - flag.height // 2), flag)

    # Emblem.
    emblem = cut_emblem()
    emblem_height = 318
    emblem = emblem.resize((int(emblem.width * emblem_height / emblem.height), emblem_height),
                           Image.LANCZOS)
    emblem_x = 222 - emblem.width // 2
    emblem_y = 412 - emblem.height // 2
    pad = 160
    canvas = Image.new("RGBA", (emblem.width + pad * 2, emblem.height + pad * 2), (0, 0, 0, 0))
    canvas.alpha_composite(emblem, (pad, pad))
    emblem_alpha = canvas.split()[3]
    for blur, color, strength in [(40, (255, 60, 200), 0.55), (14, (255, 150, 235), 0.45)]:
        halo = Image.new("RGBA", canvas.size, color + (0,))
        halo.putalpha(emblem_alpha.point(lambda v: int(v * strength)))
        halo = halo.filter(ImageFilter.GaussianBlur(blur))
        layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
        layer.alpha_composite(halo, (emblem_x - pad, emblem_y - pad))
        base = Image.alpha_composite(base.convert("RGBA"), layer).convert("RGB")
    rgba = base.convert("RGBA")
    rgba.alpha_composite(emblem, (emblem_x, emblem_y))
    base = rgba.convert("RGB")

    # 21-language ribbon along the top edge (2 rows x 11 columns, 6px).
    ribbon = Image.new("RGBA", (800, 38), (4, 4, 14, 185))
    ribbon_draw = ImageDraw.Draw(ribbon)
    ribbon_draw.line([(0, 37), (799, 37)], fill=(220, 70, 190, 190), width=1)
    columns, cell_width, row_height = 7, 112, 12
    for index, (text, font, rtl) in enumerate(SLOGAN):
        line = None
        for size in (9, 8, 7):
            candidate = render(text, font, size * 4, 500, rtl)
            candidate = candidate.resize((max(1, candidate.width // 4),
                                          max(1, candidate.height // 4)), Image.LANCZOS)
            line = candidate
            if candidate.width <= cell_width - 8:
                break
        column, row = index % columns, index // columns
        tint = Image.new("RGBA", line.size, (245, 232, 250, 255))
        tint.putalpha(line.split()[3])
        ribbon.alpha_composite(tint, (8 + column * cell_width, row * row_height + 1))
    rgba = base.convert("RGBA")
    rgba.alpha_composite(ribbon, (0, 0))
    base = rgba.convert("RGB")

    # The engine draws the blue player list over this band; keep it dark enough to read.
    shadow = Image.new("RGBA", base.size, (0, 0, 0, 0))
    shadow_pixels = shadow.load()
    for y in range(210, 430):
        for x in range(0, 470):
            distance = ((x - 175) / 300.0) ** 2 + ((y - 318) / 110.0) ** 2
            if distance < 1:
                shadow_pixels[x, y] = (3, 3, 12, int(205 * (1 - distance) ** 1.1))
    shadow = shadow.filter(ImageFilter.GaussianBlur(14))
    return Image.alpha_composite(base.convert("RGBA"), shadow).convert("RGB")


def write_shp_and_palette(image: Image.Image) -> None:
    quantized = image.quantize(colors=256, method=Image.MEDIANCUT, dither=Image.FLOYDSTEINBERG)
    indices = quantized.tobytes()
    palette_8bit = quantized.getpalette()
    if len(indices) != W * H:
        raise SystemExit("quantized image has the wrong size")

    palette_6bit = bytearray()
    for index in range(256):
        red, green, blue = palette_8bit[index * 3:index * 3 + 3]
        palette_6bit += bytes((min(63, red * 63 // 255),
                               min(63, green * 63 // 255),
                               min(63, blue * 63 // 255)))
    PAL_OUT.write_bytes(palette_6bit)

    with SHP_OUT.open("wb") as handle:
        handle.write(struct.pack("<HHHH", 0, W, H, 1))
        handle.write(struct.pack("<HHHHH", 0, 0, W, H, 0))
        handle.write(b"\0" * 10)
        handle.write(struct.pack("<I", 32))
        handle.write(indices)


def write_flag_pcx() -> None:
    scale = 4
    size = (45 * scale, 21 * scale)
    icon = Image.new("RGBA", size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(icon)
    for y in range(size[1]):
        t = y / (size[1] - 1)
        draw.line([(0, y), (size[0], y)],
                  fill=(int(18 + 10 * t), int(14 + 8 * t), int(38 + 18 * t), 255))
    draw.polygon([(0, size[1]), (size[0] * 0.55, 0), (size[0] * 0.78, 0), (0, size[1] * 0.55)],
                 fill=(210, 50, 180, 55))
    draw.rectangle([0, 0, size[0] - 1, size[1] - 1], outline=(200, 200, 216, 255), width=scale)
    draw.rectangle([scale, scale, size[0] - 1 - scale, size[1] - 1 - scale],
                   outline=(220, 80, 200, 220), width=max(1, scale // 2))
    cx, cy, radius = 90, 48, 28
    draw.ellipse([cx - radius, cy - radius, cx + radius, cy + radius],
                 fill=(245, 242, 246, 255), outline=(30, 24, 36, 255), width=scale)
    for x0, y0, x1, y1 in [(74, 24, 62, 5), (104, 22, 114, 4)]:
        draw.line([(x0, y0), (x1, y1)], fill=(30, 24, 36, 255), width=3 * scale // 2)
        draw.ellipse([x1 - 5, y1 - 5, x1 + 5, y1 + 5],
                     fill=(245, 242, 246, 255), outline=(30, 24, 36, 255), width=scale)
    for eye_x in (76, 104):
        draw.ellipse([eye_x - 10, cy - 14, eye_x + 10, cy + 6],
                     fill=(255, 255, 255, 255), outline=(30, 24, 36, 255), width=scale)
        draw.ellipse([eye_x - 4, cy - 8, eye_x + 4, cy], fill=(48, 30, 24, 255))
        draw.ellipse([eye_x - 2, cy - 7, eye_x + 1, cy - 4], fill=(255, 255, 255, 255))
    draw.ellipse([62, cy + 4, 72, cy + 12], fill=(240, 170, 190, 140))
    draw.ellipse([108, cy + 4, 118, cy + 12], fill=(240, 170, 190, 140))
    draw.pieslice([78, cy + 2, 112, cy + 30], 0, 180,
                  fill=(120, 20, 35, 255), outline=(30, 24, 36, 255), width=scale)
    draw.pieslice([84, cy + 8, 106, cy + 26], 0, 180, fill=(225, 110, 125, 255))
    icon = icon.resize((45, 21), Image.LANCZOS)
    icon.convert("RGB").quantize(colors=256, method=Image.MEDIANCUT,
                                 dither=Image.FLOYDSTEINBERG).save(PCX_OUT)


def main() -> None:
    image = compose()
    PREVIEW_OUT.parent.mkdir(parents=True, exist_ok=True)
    image.save(PREVIEW_OUT)
    image.resize((1707, 1067), Image.LANCZOS).save(PREVIEW_OUT.with_name("a87_loadscreen_preview_16x10.png"))
    write_shp_and_palette(image)
    write_flag_pcx()
    print(f"wrote {SHP_OUT.name} ({SHP_OUT.stat().st_size} B), "
          f"{PAL_OUT.name} ({PAL_OUT.stat().st_size} B), "
          f"{PCX_OUT.name} ({PCX_OUT.stat().st_size} B)")


if __name__ == "__main__":
    main()
