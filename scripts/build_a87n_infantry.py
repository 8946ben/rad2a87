# -*- coding: utf-8 -*-
"""Give the vanilla GI sprite an A87 helmet with two antennae and a signal lamp.

The base art is the retail ``gi.shp`` taken from the game MIX files.  Every
action frame is decoded, a helmet is stamped over the crown, and the frames are
re-encoded as RLE-Zero.  The frame order is untouched, so ``GISequence`` still
applies as-is and no new sequence has to be authored.

Three variants are produced, one per A87 card type:

    a87n.shp        green  lamp   - A87N   recruit
    a87blue.shp     blue   lamp   - A87BLUE  blue card
    a87yellow.shp   yellow lamp   - A87YELLOW yellow card

Death frames (134..163) are left alone: the helmet is gone once the soldier is
dying, and the frames tumble too far for a fixed anchor to make sense.

Usage:
    python scripts/build_a87n_infantry.py
    python scripts/build_a87n_infantry.py --dry-run --preview-only
"""
from __future__ import annotations

import argparse
import struct
import sys
from pathlib import Path

from PIL import Image


ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools" / "py" / "pkg"))
sys.path.insert(0, str(ROOT / "scripts"))

from build_zjtr_mcv_assets import find_game_file, nearest_index, write_shp_frames  # noqa: E402


MOD = ROOT / "mod"
PREVIEW_DIR = ROOT / "assets" / "generated"

# Frame ranges from GISequence (mod/artmd.ini).  Dying frames are skipped.
DEATH_RANGE = (134, 164)
ACTION_COUNT = 372          # frames 372..743 are empty placeholders in gi.shp

HELMET_RGB = (88, 96, 112)      # cold steel blue-grey: reads against the olive uniform
HELMET_HI_RGB = (134, 144, 166)  # top highlight
HELMET_RIM_RGB = (36, 40, 48)   # dark brim so the dome does not melt into the head
ANTENNA_RGB = (104, 104, 112)   # mid grey: reads against both dark and grass
LAMPS = {
    "green": ((74, 250, 96), "a87n.shp", "A87N"),
    "blue": ((74, 140, 255), "a87blue.shp", "A87BLUE"),
    "yellow": ((255, 220, 64), "a87yellow.shp", "A87YELLOW"),
}


# --------------------------------------------------------------------------- #
# SHP reading (mirrors scripts/_probe_gi_frames.py, kept local so this script
# can run on its own)
# --------------------------------------------------------------------------- #
def load_shp(blob: bytes):
    zero, width, height, count = struct.unpack_from("<HHHH", blob, 0)
    frames = []
    for i in range(count):
        base = 8 + i * 24
        x, y, fw, fh = struct.unpack_from("<HHHH", blob, base)
        flags = struct.unpack_from("<I", blob, base + 8)[0]
        offset = struct.unpack_from("<I", blob, base + 20)[0]
        frames.append((x, y, fw, fh, flags, offset))
    return width, height, frames


def decode(blob: bytes, frame, width: int, height: int) -> bytearray:
    x, y, fw, fh, flags, offset = frame
    canvas = bytearray(width * height)
    if not (fw and fh and offset):
        return canvas

    pixels = bytearray(fw * fh)
    if flags == 1:
        raw = blob[offset : offset + fw * fh]
        pixels[: len(raw)] = raw
    elif flags == 3:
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
                    run = blob[pos]
                    pos += 1
                    col += run
    else:
        raise SystemExit(f"unsupported compression flags {flags} at frame {frame}")
    for row in range(fh):
        base = row * fw
        for col in range(fw):
            value = pixels[base + col]
            if value:
                gx, gy = x + col, y + row
                if gx < width and gy < height:
                    canvas[gy * width + gx] = value
    return canvas


def top_anchor(frame: bytearray, width: int, height: int, band: int = 3):
    """Centre of the opaque pixels in the topmost `band` rows, plus that row."""
    top = None
    for y in range(height):
        row = frame[y * width : (y + 1) * width]
        if any(row):
            top = y
            break
    if top is None:
        return None
    xs = []
    for y in range(top, min(top + band, height)):
        for x in range(width):
            if frame[y * width + x]:
                xs.append(x)
    if not xs:
        return None
    return (min(xs) + max(xs)) // 2, top, min(xs), max(xs)


# --------------------------------------------------------------------------- #
# helmet stamping
# --------------------------------------------------------------------------- #
def put(canvas: bytearray, width: int, height: int, x: int, y: int, colour: int) -> None:
    if 0 <= x < width and 0 <= y < height:
        canvas[y * width + x] = colour


def fill_span(canvas: bytearray, width: int, height: int, y: int, x0: int, x1: int, colour: int) -> None:
    for x in range(x0, x1 + 1):
        put(canvas, width, height, x, y, colour)


def draw_helmet(
    canvas: bytearray,
    width: int,
    height: int,
    cx: int,
    top: int,
    helmet: int,
    highlight: int,
    rim: int,
    antenna: int,
    lamp: int,
    lamp_dim: int,
) -> None:
    """Stamp a dome helmet, two angled antennae and a round lamp above the head.

    Geometry, relative to the crown row ``top`` (the topmost opaque pixel):

        top-2          ..[hi]...            3 px highlight cap
        top-1        .[helmet]...          5 px dome
        top          [helmet ]....          7 px dome
        top+1      [   brim    ]            9 px dark brim

    The antennae leave the dome shoulder at (cx-2 / cx+2, top-1) and angle
    outwards, each ending in a 3x3 round lamp.  The face stays below ``top+2``.
    """
    fill_span(canvas, width, height, top - 2, cx - 1, cx + 1, highlight)
    fill_span(canvas, width, height, top - 1, cx - 2, cx + 2, helmet)
    fill_span(canvas, width, height, top, cx - 3, cx + 3, helmet)
    fill_span(canvas, width, height, top + 1, cx - 3, cx + 3, rim)

    # Antenna height adapts to the free rows above the crown: cheer and firing
    # frames sit near the top of the canvas and would otherwise clip.
    for side in (-1, 1):
        ax = cx + side * 3
        if top >= 7:
            stalk = (top - 1, top - 2, top - 3)
            lamp_cy, lamp_size = top - 5, 3
        elif top >= 5:
            stalk = (top - 1, top - 2)
            lamp_cy, lamp_size = top - 4, 3
        else:
            stalk = (top - 1,)
            lamp_cy, lamp_size = top - 3, 2
        for y in stalk:
            put(canvas, width, height, ax, y, antenna)
        if lamp_size == 3:
            # bright cross over a dimmed frame, so it reads as a sphere
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    corner = dx and dy
                    put(canvas, width, height, ax + dx, lamp_cy + dy, lamp_dim if corner else lamp)
        else:
            lx = ax - (1 if side < 0 else 0)
            for dy in (0, 1):
                put(canvas, width, height, lx, lamp_cy - dy, lamp)
                put(canvas, width, height, lx + 1, lamp_cy - dy, lamp)


# --------------------------------------------------------------------------- #
# build
# --------------------------------------------------------------------------- #
def build_variant(
    blob: bytes,
    width: int,
    height: int,
    frames,
    palette,
    lamp_rgb: tuple[int, int, int],
    stats: dict,
) -> list[bytes]:
    helmet = nearest_index(HELMET_RGB, palette)
    highlight = nearest_index(HELMET_HI_RGB, palette)
    rim = nearest_index(HELMET_RIM_RGB, palette)
    antenna = nearest_index(ANTENNA_RGB, palette)
    lamp = nearest_index(lamp_rgb, palette)
    lamp_dim = nearest_index(tuple(int(c * 0.5) for c in lamp_rgb), palette)
    stats.setdefault("indices", {}).update(
        helmet=helmet, highlight=highlight, rim=rim, antenna=antenna, lamp=lamp, lamp_dim=lamp_dim,
        helmet_rgb=palette[helmet], highlight_rgb=palette[highlight], rim_rgb=palette[rim],
        antenna_rgb=palette[antenna], lamp_rgb=palette[lamp], lamp_dim_rgb=palette[lamp_dim],
    )

    out: list[bytes] = []
    stamped = 0
    for index, frame in enumerate(frames):
        canvas = decode(blob, frame, width, height)
        skip = DEATH_RANGE[0] <= index < DEATH_RANGE[1]
        if index < ACTION_COUNT and not skip:
            anchor = top_anchor(canvas, width, height)
            if anchor:
                cx, top, _x0, _x1 = anchor
                draw_helmet(canvas, width, height, cx, top, helmet, highlight, rim, antenna, lamp, lamp_dim)
                stamped += 1
        out.append(bytes(canvas))
    stats["stamped_frames"] = stamped
    return out


def preview(variants: dict[str, list[bytes]], width: int, height: int, palette, picks,
            scale: int = 8, name: str = "a87n_infantry_preview.png") -> Path:
    out_dir = PREVIEW_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = list(variants.items())
    sheet = Image.new("RGBA", (len(picks) * width * scale, len(rows) * height * scale), (26, 26, 26, 255))
    for row, (_name, frames) in enumerate(rows):
        for slot, index in enumerate(picks):
            cell = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            cell.putdata([(*palette[v], 0 if v == 0 else 255) for v in frames[index]])
            sheet.alpha_composite(
                cell.resize((width * scale, height * scale), Image.Resampling.NEAREST),
                (slot * width * scale, row * height * scale),
            )
    path = out_dir / name
    sheet.save(path)
    return path


def zoom(variants: dict[str, list[bytes]], width: int, height: int, palette, index: int, scale: int = 24) -> Path:
    """One frame per variant, cropped to the head and blown up."""
    out_dir = PREVIEW_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    first = next(iter(variants.values()))[index]
    anchor = top_anchor(bytearray(first), width, height)
    if anchor:
        cx, top = anchor[0], anchor[1]
        box = (max(0, cx - 11), max(0, top - 9), min(width, cx + 11), min(height, top + 11))
    else:
        box = (0, 0, width, height)
    cw, ch = box[2] - box[0], box[3] - box[1]
    sheet = Image.new("RGBA", (len(variants) * cw * scale, ch * scale), (26, 26, 26, 255))
    for slot, (name, frames) in enumerate(variants.items()):
        cell = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        cell.putdata([(*palette[v], 0 if v == 0 else 255) for v in frames[index]])
        crop = cell.crop(box)
        sheet.alpha_composite(
            crop.resize((cw * scale, ch * scale), Image.Resampling.NEAREST),
            (slot * cw * scale, 0),
        )
    path = out_dir / f"a87n_zoom_{index}.png"
    sheet.save(path)
    return path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--only", choices=tuple(LAMPS), action="append",
                        help="build only these variants (default: all three)")
    parser.add_argument("--dry-run", action="store_true", help="do not write mod/*.shp")
    parser.add_argument("--no-preview", action="store_true")
    parser.add_argument("--compare", action="store_true", help="also render a stock-GI vs variants comparison")
    parser.add_argument("--zoom-scale", type=int, default=24, help="magnification for --zoom (default 24)")
    parser.add_argument("--zoom", type=int, action="append",
                        help="also write a blown-up single-frame comparison (repeatable)")
    args = parser.parse_args()

    blob = find_game_file("gi.shp")
    width, height, frames = load_shp(blob)
    if len(frames) != ACTION_COUNT * 2:
        raise SystemExit(f"expected {ACTION_COUNT * 2} frames in gi.shp, got {len(frames)}")

    pal_raw = find_game_file("unittem.pal")
    palette = [tuple(min(255, c * 4) for c in pal_raw[i : i + 3]) for i in range(0, 768, 3)]

    wanted = args.only or list(LAMPS)
    variants: dict[str, list[bytes]] = {}
    for name in wanted:
        lamp_rgb, filename, type_id = LAMPS[name]
        stats: dict = {}
        painted = build_variant(blob, width, height, frames, palette, lamp_rgb, stats)
        variants[name] = painted
        indices = stats["indices"]
        print(f"[{name}] frames stamped={stats['stamped_frames']} "
              f"helmet={indices['helmet']}{indices['helmet_rgb']} "
              f"rim={indices['rim']}{indices['rim_rgb']} "
              f"antenna={indices['antenna']}{indices['antenna_rgb']} "
              f"lamp={indices['lamp']}{indices['lamp_rgb']}")
        if not args.dry_run:
            target = MOD / filename
            w, h, count = write_shp_frames(target, width, height, painted, palette)
            print(f"[write] {target.relative_to(ROOT)} {w}x{h} {count} frames "
                  f"{target.stat().st_size}B  ({type_id})")

    if not args.no_preview:
        picks = [0, 1, 2, 3, 8, 20, 56, 86, 100, 164, 180, 212, 230, 364]
        path = preview(variants, width, height, palette, picks)
        print(f"[preview] {path.relative_to(ROOT)} picks={picks}")
        if args.compare:
            stock = {"GI (stock)": [bytes(decode(blob, frame, width, height)) for frame in frames]}
            merged = {**stock, **variants}
            path = preview(merged, width, height, palette, [0, 2, 8, 20, 86, 164],
                           scale=7, name="a87n_compare.png")
            print(f"[compare] {path.relative_to(ROOT)} rows=stock+{'+'.join(variants)}")
    for index in args.zoom or []:
        path = zoom(variants, width, height, palette, index, scale=args.zoom_scale)
        print(f"[zoom] {path.relative_to(ROOT)} frame={index}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
