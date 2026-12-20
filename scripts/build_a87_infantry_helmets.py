# -*- coding: utf-8 -*-
"""Stamp the A87 helmet onto any retail infantry SHP.

Generalises ``build_a87n_infantry_helmets`` so the rest of the faction can wear
the same gear as the recruit. Everything is derived from the source SHP:

  * canvas size and action-frame count come from the SHP header
  * dying frames come from the art section's Sequence (Die1..Die5)
  * helmet width scales with the measured head width of each frame

Default is a dry run that only writes previews; ``--write`` puts the SHP files
into mod/.

    python scripts/build_a87_infantry_helmets.py --all
    python scripts/build_a87_infantry_helmets.py --type A87ENGINEER --write
"""
from __future__ import annotations

import argparse
import struct
import sys
from functools import lru_cache
import numpy as np
from pathlib import Path

from PIL import Image


ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools" / "py" / "pkg"))
sys.path.insert(0, str(ROOT / "scripts"))

import ra2mix  # noqa: E402
from build_zjtr_mcv_assets import nearest_index, write_shp_frames  # noqa: E402


GAME = ROOT / "rad2"
MOD = ROOT / "mod"
PREVIEW_DIR = ROOT / "assets" / "generated"
TOP_MIXES = ("ra2md.mix", "ra2.mix", "langmd.mix", "language.mix")

HELMET_RGB = (88, 96, 112)
HELMET_HI_RGB = (134, 144, 166)
HELMET_RIM_RGB = (36, 40, 48)
ANTENNA_RGB = (104, 104, 112)
FACTION_LAMP = (74, 232, 232)      # teal: the A87 tech glow from the concept art

TARGETS = {
    **{"A87"+name: (name, (255, 220, 64), "黄灯")
       for name in ("DOG", "ENGINEER", "SNIPE", "SPY", "IVAN", "TANY")},
}
FORCED_MODE = "antenna"


# --------------------------------------------------------------------------- #
# assets
# --------------------------------------------------------------------------- #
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


@lru_cache(None)
def find_asset(name: str):
    for top in TOP_MIXES:
        path = GAME / top
        if not path.exists():
            continue
        found = walk(path.read_bytes(), name)
        if found:
            return found
    raise SystemExit(f"{name} not found in the game MIX files")


def art_sections(art_path: Path) -> dict[str, dict[str, str]]:
    sections: dict[str, dict[str, str]] = {}
    current = None
    for line in art_path.read_text(encoding="utf-8", errors="replace").splitlines():
        stripped = line.strip()
        if stripped.startswith("[") and "]" in stripped:
            current = stripped[1 : stripped.index("]")].upper()
            sections[current] = {}
            continue
        if current and "=" in stripped and not stripped.startswith(";"):
            key, _, value = stripped.partition("=")
            sections[current][key.strip().upper()] = value.strip()
    return sections


def span_of(value: str):
    """Parse 'start,frames,stride' from a Sequence line into a frame span."""
    if not value:
        return None
    parts = [part.strip() for part in value.split(",")]
    if len(parts) < 2 or not parts[0].isdigit() or not parts[1].isdigit():
        return None
    start, frames = int(parts[0]), int(parts[1])
    stride = int(parts[2]) if len(parts) > 2 and parts[2].lstrip("-").isdigit() else 0
    if start == 0:
        return None
    return start, start + (stride * 8 if stride > 0 else frames)


def low_stance_ranges(sequence: dict[str, str]) -> list[tuple[int, int]]:
    """Prone / crawl / prone-firing spans, where the topmost pixel is a rifle.

    The slave miner lists Crawl=8,... (the same start as Walk) because it cannot
    crawl; anything starting at or before the walk block is ignored.
    """
    walk = span_of(sequence.get("WALK", ""))
    floor = walk[0] if walk else 0
    spans = []
    for key in ("CRAWL", "FIREPRONE"):
        span = span_of(sequence.get(key, ""))
        if span and span[0] > floor and span != span_of(sequence.get("FIREUP", "")):
            spans.append(span)
    return spans


def death_range(sequence: dict[str, str]) -> tuple[int, int] | None:
    spans = []
    for key in ("DIE1", "DIE2", "DIE3", "DIE4", "DIE5"):
        value = sequence.get(key)
        if not value:
            continue
        parts = [part.strip() for part in value.split(",")]
        if len(parts) < 2 or not parts[0].isdigit() or not parts[1].isdigit():
            continue
        start, frames = int(parts[0]), int(parts[1])
        if start == 0 or frames <= 1:      # Die3..Die5 often point back at frame 0
            continue
        spans.append((start, start + frames))
    if not spans:
        return None
    return min(span[0] for span in spans), max(span[1] for span in spans)


# --------------------------------------------------------------------------- #
# SHP io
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
                    col += blob[pos]
                    pos += 1
    else:
        raise SystemExit(f"unsupported compression flags {flags}")
    for row in range(fh):
        base = row * fw
        for col in range(fw):
            value = pixels[base + col]
            if value:
                gx, gy = x + col, y + row
                if gx < width and gy < height:
                    canvas[gy * width + gx] = value
    return canvas


def signal_anchor(frame, width, height, image, index):
    pixels = np.frombuffer(frame, dtype=np.uint8).reshape(height, width)
    yy, xx = np.nonzero(pixels)
    if not len(xx):
        return None
    # A rifle muzzle, thrown charge or shovel can be far above the head.
    # Ignore isolated pixels until a full head-sized region is present.
    mask = (pixels!=0).astype(int)
    sums = np.pad(mask,((1,0),(1,0))).cumsum(0).cumsum(1)
    density = sums[5:,5:]-sums[5:,:-5]-sums[:-5,5:]+sums[:-5,:-5]
    valid = np.where(density>=17)[0]
    y0 = max(6,int(valid.min())-1 if len(valid) else int(yy.min()))
    # Look for a solid crown, ignoring narrow tools and raised hands.
    gaps = np.where(np.diff(np.unique(yy))>1)[0]
    if len(gaps):
        blocks = np.split(np.unique(yy),gaps+1)
        body = max(blocks,key=lambda block:mask[block].sum())
        y0 = max(y0,int(body[0]))
    candidates = []
    hx = None
    if image == "DOG":
        collar = np.where((pixels>=16)&(pixels<=31))[1]
        if len(collar):
            if index < 56:
                face = index if index<8 else (index-8)//6
            elif 116 <= index < 164:
                face = (index-116)//6
            else:
                face = 4 if index < 71 else 6
            hx = np.median(collar) + (0,-3,-4,-3,0,3,4,3)[face]
    for x in range(int(xx.min()), int(xx.max())+1):
        rows = np.flatnonzero(pixels[y0:,x])+y0
        if not len(rows):
            continue
        y = int(rows[0])
        if y > y0 + 14:
            continue
        block = pixels[y:y+5,x-2:x+3]
        score = np.count_nonzero(block) - 2*(y-y0) - abs(x-width/2)*.35
        if image == "SLAV":
            # Brown hair remains visible even when the shovel crosses the crown.
            score += 4*np.count_nonzero((block>=159)&(block<=167))
            score += 2*np.count_nonzero(block==127)
        elif hx is not None:
            score -= 6*abs(x-hx)
        candidates.append((score, x, y))
    if not candidates:
        return None
    _, x, y = max(candidates)
    return x, y, 5


def top_anchor(frame: bytearray, width: int, height: int, band: int = 3):
    """Crown of the head, found from the first solid block at the top of the sprite.

    Neither "topmost pixel" nor "median of the whole sprite" works here: the
    miner raises a pickaxe above the hat and the mining frames put a wide pit
    floor at the bottom, so both heuristics drag the anchor sideways. A column
    that stays solid for several rows below the top edge is body, not tool, so
    the first contiguous run of such columns is the head.
    """
    rows = [y for y in range(height) if any(frame[y * width : (y + 1) * width])]
    if not rows:
        return None
    top = rows[0]

    solid = []
    for x in range(width):
        length = 0
        y = top
        while y < height and frame[y * width + x]:
            length += 1
            y += 1
        if length >= 3:
            solid.append(x)

    if solid:
        runs = []
        current = [solid[0]]
        for x in solid[1:]:
            if x == current[-1] + 1:
                current.append(x)
            else:
                runs.append(current)
                current = [x]
        runs.append(current)
        run = runs[0]
        return (run[0] + run[-1]) // 2, top, len(run)

    # fallback for sprites that are solid only one row deep
    row_xs = [x for x in range(width) if frame[top * width + x]]
    if not row_xs:
        return None
    return (row_xs[0] + row_xs[-1]) // 2, top, len(row_xs)


# --------------------------------------------------------------------------- #
# drawing
# --------------------------------------------------------------------------- #
def put(canvas: bytearray, width: int, height: int, x: int, y: int, colour: int) -> None:
    if 0 <= x < width and 0 <= y < height:
        canvas[y * width + x] = colour


def fill_span(canvas: bytearray, width: int, height: int, y: int, x0: int, x1: int, colour: int) -> None:
    for x in range(x0, x1 + 1):
        put(canvas, width, height, x, y, colour)


def draw_helmet(canvas, width, height, cx, top, helmet_w, colours, mode: str = "helmet",
                head_w: int = 6) -> None:
    helmet, highlight, rim, antenna, lamp = colours
    if mode == "antenna":
        bright, dim = lamp
        assert top >= 6 and 4 <= cx < width-4
        for side in (-1, 1):
            ax = cx + 3*side
            # Join both stalks to a known opaque pixel on the crown.
            for dx,dy in ((1,0),(1,-1),(2,-1),(2,-2),(3,-2),(3,-3)):
                pos = (top+dy)*width+cx+dx*side
                if not canvas[pos]:
                    canvas[pos] = antenna
            for dy in (-1,0,1):
                for dx in (-1,0,1):
                    put(canvas,width,height,ax+dx,top-5+dy,dim if dx and dy else bright)
        return
    # antenna-only mode keeps the stalks tight to the real head, not the dome rim
    # antenna-only: keep a fixed minimum spread so the two stalks never merge
    half = max(3, head_w // 2) if mode == "antenna" else (helmet_w // 2)

    if mode == "helmet":
        # Dome height follows width: a fixed 4 rows turns into a flat slab on
        # wide heads like the brute's, and a tower on narrow ones.
        rows = 4 if helmet_w <= 8 else (5 if helmet_w <= 11 else 6)
        widths = [max(3, half - (rows - 2) + i) for i in range(rows - 1)] + [half]
        for i, span in enumerate(widths):
            y = top - (rows - 2) + i
            colour = highlight if i == 0 else (rim if i == rows - 1 else helmet)
            fill_span(canvas, width, height, y, cx - span, cx + span, colour)
    else:
        # Antenna-only mode: leave the unit's own headgear alone and just grow
        # the stalks out of the crown as a faction marker.
        pass

    lamp_span = 1 if (helmet_w if mode == "helmet" else head_w) < 13 else 2
    stalk_x = half + 1
    stalk_len = 3 if top >= 7 else (2 if top >= 5 else 1)
    for side in (-1, 1):
        ax = cx + side * stalk_x
        for i in range(stalk_len):
            put(canvas, width, height, ax, top - 1 - i, antenna)
        cy = top - 1 - stalk_len
        for dy in range(-lamp_span, lamp_span + 1):
            for dx in range(-lamp_span, lamp_span + 1):
                put(canvas, width, height, ax + dx, cy + dy, lamp)


# --------------------------------------------------------------------------- #
# build
# --------------------------------------------------------------------------- #
def build(type_id: str, image: str, lamp_rgb, art, palette, write: bool, preview_scale: int,
          mode: str = "helmet"):
    blob = find_asset(image.lower() + ".shp")
    width, height, frames = load_shp(blob)
    action_count = sum(1 for f in frames if f[2])
    section = art.get(image.upper(), {})
    sequence_name = section.get("SEQUENCE", "").split(";")[0].strip().upper()
    sequence = art.get(sequence_name, {})
    die = death_range(sequence)
    low = low_stance_ranges(sequence)
    print(f"[{type_id}] {image.lower()}.shp {width}x{height} {len(frames)} frames "
          f"({action_count} filled) sequence={sequence_name} die={die} low={low}")

    def skip(index: int) -> bool:
        if die and die[0] <= index < die[1]:
            return True
        return any(start <= index < end for start, end in low)

    helmet = nearest_index(HELMET_RGB, palette)
    highlight = nearest_index(HELMET_HI_RGB, palette)
    rim = nearest_index(HELMET_RIM_RGB, palette)
    antenna = nearest_index(ANTENNA_RGB, palette)
    lamp = nearest_index(lamp_rgb, palette)
    dim = nearest_index(tuple(c//2 for c in lamp_rgb), palette)
    colours = (helmet, highlight, rim, antenna, (lamp,dim) if mode=="antenna" else lamp)

    # Pass 1: measure head widths so one helmet size is used for the whole unit.
    # Per-frame sizing makes the dome grow and shrink between directions.
    histogram: dict[int, int] = {}
    anchors: dict[int, tuple[int, int]] = {}
    for index, frame in enumerate(frames):
        if not frame[2] or index >= len(frames)//2 or skip(index) or (image=="TANY" and 322<=index<362):
            continue
        canvas = decode(blob, frame, width, height)
        anchor = signal_anchor(canvas,width,height,image,index) if mode=="antenna" else top_anchor(canvas,width,height)
        if anchor:
            cx, top, head_w = anchor
            if head_w < 1:
                continue
            histogram[head_w] = histogram.get(head_w, 0) + 1
            anchors[index] = (cx, top)
    if not histogram:
        print("    no usable head anchors, skipping")
        return False
    head_w = max(histogram, key=histogram.get)
    helmet_w = max(7, min(15, head_w + 2))
    if helmet_w % 2 == 0:
        helmet_w += 1               # keep the dome symmetric about cx
    print(f"    head-width histogram={sorted(histogram.items(), key=lambda kv: -kv[1])[:5]} "
          f"-> helmet {helmet_w}px on {len(anchors)} frames")

    out: list[bytes] = []
    stamped = 0
    for index, frame in enumerate(frames):
        canvas = decode(blob, frame, width, height)
        anchor = anchors.get(index)
        if anchor:
            cx, top = anchor
            draw_helmet(canvas, width, height, cx, top, helmet_w, colours, mode, head_w)
            stamped += 1
        out.append(bytes(canvas))
    print(f"    stamped={stamped} lamp={lamp}{palette[lamp]} rim={rim} helmet={helmet}")

    if write:
        target = MOD / f"{type_id.lower()}.shp"
        w, h, count = write_shp_frames(target, width, height, out, palette)
        check = target.read_bytes()
        ww,hh,records = load_shp(check)
        assert (ww,hh,len(records)) == (width,height,len(frames))
        assert all(decode(check,f,ww,hh)==raw for f,raw in zip(records,out))
        print(f"    [write] {target.relative_to(ROOT)} {w}x{h} {count} frames {target.stat().st_size}B")

    picks = [i for i in (0, 8, 30, 60, 120, 180, 240, 300) if i < action_count]
    cols = len(picks)
    sheet = Image.new("RGBA", (cols * width * preview_scale // 2, height * preview_scale // 2), (26, 26, 26, 255))
    for slot, index in enumerate(picks):
        cell = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        cell.putdata([(*palette[v], 0 if v == 0 else 255) for v in out[index]])
        sheet.alpha_composite(
            cell.resize((width * preview_scale // 2, height * preview_scale // 2), Image.Resampling.NEAREST),
            (slot * width * preview_scale // 2, 0))
    PREVIEW_DIR.mkdir(parents=True, exist_ok=True)
    path = PREVIEW_DIR / f"helmets_{type_id.lower()}.png"
    sheet.save(path)
    print(f"    [preview] {path.relative_to(ROOT)} picks={picks}")
    return {"type": type_id, "frames": out, "width": width, "height": height, "picks": picks}


def build_sheet(results: list[dict], palette, picks_count: int = 4, target_h: int = 150) -> Path:
    """One row per unit, same frames, height-normalised so rows line up."""
    rows = []
    for item in results:
        picks = [0, 8, 20, 60][:picks_count]
        cell_scale = max(1, target_h // item["height"])
        rows.append((item, picks, cell_scale))

    width = max(len(picks) * item["width"] * scale for item, picks, scale in rows) + 16
    height = sum(item["height"] * scale for item, _p, scale in rows) + 8 * (len(rows) + 1)
    sheet = Image.new("RGBA", (width, height), (26, 26, 26, 255))

    y = 8
    for item, picks, scale in rows:
        for slot, index in enumerate(picks):
            if index >= len(item["frames"]):
                continue
            cell = Image.new("RGBA", (item["width"], item["height"]), (0, 0, 0, 0))
            cell.putdata([(*palette[v], 0 if v == 0 else 255) for v in item["frames"][index]])
            sheet.alpha_composite(
                cell.resize((item["width"] * scale, item["height"] * scale), Image.Resampling.NEAREST),
                (8 + slot * item["width"] * scale, y))
        y += item["height"] * scale + 8

    path = PREVIEW_DIR / "helmets_all.png"
    sheet.save(path)
    return path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--type", action="append", help="type id, e.g. A87ENGINEER")
    parser.add_argument("--all", action="store_true", help="every type in TARGETS")
    parser.add_argument("--write", action="store_true", help="write mod/<type>.shp (default: preview only)")
    parser.add_argument("--scale", type=int, default=4, help="preview magnification (default 4)")
    parser.add_argument("--sheet", action="store_true", help="also write one all-units overview")
    parser.add_argument("--mode", choices=("helmet", "antenna"), default="helmet",
                        help="helmet: replace the headgear; antenna: only grow stalks")
    args = parser.parse_args()

    wanted = list(TARGETS) if args.all else (args.type or [])
    if not wanted:
        parser.error("give --type or --all")
    unknown = [t for t in wanted if t not in TARGETS]
    if unknown:
        raise SystemExit(f"unknown type(s): {unknown}; known: {list(TARGETS)}")

    art = art_sections(ROOT / "mod" / "artmd.ini")
    pal_raw = find_asset("unittem.pal")
    palette = [tuple(min(255, c * 4) for c in pal_raw[i : i + 3]) for i in range(0, 768, 3)]

    results = []
    for type_id in wanted:
        image, lamp_rgb, _note = TARGETS[type_id]
        mode = FORCED_MODE or args.mode
        built = build(type_id, image, lamp_rgb, art, palette, args.write, args.scale, mode)
        if built:
            results.append(built)

    if args.sheet and results:
        path = build_sheet(results, palette)
        print(f"[sheet] {path.relative_to(ROOT)} rows={len(results)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
