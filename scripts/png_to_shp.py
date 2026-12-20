# -*- coding: utf-8 -*-
"""Convert PNG frames into a TS/RA2 (Red Alert 2 / Yuri's Revenge) SHP.

Two input shapes are supported:

    # one PNG per animation frame, sorted naturally by filename
    python scripts/png_to_shp.py --frames images/a87/unit/recruit \
        --canvas 78x66 --out mod/a87n.shp

    # a single sprite sheet, sliced row-major (or column-major) into frames
    python scripts/png_to_shp.py --sheet images/a87/unit/sheet.png \
        --cols 8 --rows 6 --canvas 78x66 --out mod/a87n.shp

What this does and does not do:

    * Quantises RGBA to the game palette (default ``unittem.pal`` taken from
      ``rad2/ra2.mix``), alpha below the cutoff becomes index 0 (transparent).
    * Reserves palette indexes 16-31 (the house-colour ramp) by default, so a
      pale-pink body never gets recoloured by the player's side colour.  Pass
      ``--house-marker FF00FF`` to paint explicit accents with the side colour.
    * Optionally appends one shadow frame per action frame (index 1), which is
      the layout retail infantry SHP files use (``gi.shp`` = 372 actions + 372
      shadows).  ``--no-shadow`` skips it.
    * Writes RLE-Zero frames with per-frame crop rectangles, so canvas size
      only has to cover the artwork.

It does NOT invent animation timing: the ``Sequence`` table in ``artmd.ini``
still has to index the frames in the same order they appear here.
"""
from __future__ import annotations

import argparse
import re
import struct
import sys
from pathlib import Path

from PIL import Image


ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools" / "py" / "pkg"))
sys.path.insert(0, str(ROOT / "scripts"))

import ra2mix  # noqa: E402
from build_zjtr_mcv_assets import (  # noqa: E402
    find_game_file,
    nearest_index,
    write_shp_frames,
)


CANVAS = (78, 66)          # retail gi.shp frame, a sane infantry default
ALPHA_CUTOFF = 72          # below this the pixel is treated as fully transparent
SHADOW_INDEX = 1           # retail convention: palette index 1 is the shadow colour
SHADOW_OFFSET = (9, 13)    # same diagonal retail infantry shadows use


# --------------------------------------------------------------------------- #
# frame input
# --------------------------------------------------------------------------- #
def natural_key(path: Path) -> list[object]:
    return [int(part) if part.isdigit() else part.lower() for part in re.split(r"(\d+)", path.name)]


def load_from_dir(directory: Path, exclude: set[Path] | None = None) -> list[Image.Image]:
    exclude = {path.resolve() for path in (exclude or set())}
    files = [path for path in sorted(directory.glob("*.png"), key=natural_key)
             if path.resolve() not in exclude]
    if not files:
        raise SystemExit(f"no PNG frames in {directory}")
    print(f"[input] {len(files)} frames from {directory}")
    return [Image.open(path).convert("RGBA") for path in files]


def load_from_sheet(path: Path, cols: int, rows: int, order: str) -> list[Image.Image]:
    sheet = Image.open(path).convert("RGBA")
    fw, fh = sheet.width // cols, sheet.height // rows
    if fw <= 0 or fh <= 0:
        raise SystemExit(f"sheet too small for {cols}x{rows} cells")
    print(f"[input] sheet {sheet.width}x{sheet.height} -> {cols}x{rows} cells of {fw}x{fh}")
    frames: list[Image.Image] = []
    if order == "row":
        for row in range(rows):
            for col in range(cols):
                frames.append(sheet.crop((col * fw, row * fh, (col + 1) * fw, (row + 1) * fh)))
    else:
        for col in range(cols):
            for row in range(rows):
                frames.append(sheet.crop((col * fw, row * fh, (col + 1) * fw, (row + 1) * fh)))
    return frames


# --------------------------------------------------------------------------- #
# quantisation
# --------------------------------------------------------------------------- #
def parse_hex(value: str) -> tuple[int, int, int]:
    text = value.strip().lstrip("#")
    if len(text) != 6:
        raise SystemExit(f"expected RRGGBB, got {value!r}")
    return tuple(int(text[i : i + 2], 16) for i in (0, 2, 4))


def house_slot(colour: tuple[int, int, int]) -> int:
    """Map an accent colour onto the house-colour ramp by luminance."""
    r, g, b = colour
    luminance = (3 * r + 6 * g + b) // 10
    return 16 + min(15, max(0, luminance * 16 // 256))


def to_index_frame(
    image: Image.Image,
    width: int,
    height: int,
    palette: list[tuple[int, int, int]],
    house_marker: tuple[int, int, int] | None,
) -> bytes:
    if image.width > width or image.height > height:
        raise SystemExit(
            f"frame is {image.width}x{image.height}, larger than the {width}x{height} canvas; "
            "raise --canvas instead of letting it clip"
        )
    canvas = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    canvas.alpha_composite(image, ((width - image.width) // 2, (height - image.height) // 2))

    out = bytearray(width * height)
    cache: dict[tuple[int, int, int], int] = {}
    # Pillow 11 renamed getdata(); keep both so the tool does not depend on one build.
    pixels = canvas.get_flattened_data() if hasattr(canvas, "get_flattened_data") else canvas.getdata()
    for index, (r, g, b, a) in enumerate(pixels):
        if a < ALPHA_CUTOFF:
            continue
        rgb = (r, g, b)
        if house_marker is not None and _close(rgb, house_marker, 12):
            out[index] = house_slot(rgb)
            continue
        if rgb not in cache:
            cache[rgb] = nearest_index(rgb, palette)
        out[index] = cache[rgb]
    return bytes(out)


def _close(a: tuple[int, int, int], b: tuple[int, int, int], tolerance: int) -> bool:
    return all(abs(a[i] - b[i]) <= tolerance for i in range(3))


def shadow_of(frame: bytes, width: int, height: int) -> bytes:
    dx, dy = SHADOW_OFFSET
    shadow = bytearray(width * height)
    for sy in range(height - dy):
        row = sy * width
        for sx in range(width - dx):
            if frame[row + sx]:
                shadow[row + sx + dx + dy * width] = SHADOW_INDEX
    return bytes(shadow)


# --------------------------------------------------------------------------- #
# output
# --------------------------------------------------------------------------- #
def verify(path: Path, expected_frames: int, width: int, height: int) -> None:
    data = path.read_bytes()
    zero, fw, fh, count = struct.unpack_from("<HHHH", data, 0)
    problems: list[str] = []
    if zero != 0:
        problems.append(f"header zero field is {zero}, expected 0")
    if (fw, fh) != (width, height):
        problems.append(f"header canvas {fw}x{fh} != requested {width}x{height}")
    if count != expected_frames:
        problems.append(f"header frame count {count} != {expected_frames}")
    header_end = 8 + count * 24
    if header_end > len(data):
        problems.append("frame table runs past end of file")
    else:
        for i in range(count):
            base = 8 + i * 24
            _x, _y, cell_w, cell_h, flags = struct.unpack_from("<HHHHH", data, base)
            reserved, offset = struct.unpack_from("<II", data, base + 16)
            if flags != 3:
                problems.append(f"frame {i}: flags={flags}, expected 3 (RLE-Zero)")
            if cell_w and cell_h:
                if offset < header_end or offset >= len(data):
                    problems.append(f"frame {i}: data offset {offset} outside payload")
            elif offset != 0:
                problems.append(f"frame {i}: empty frame with non-zero offset {offset}")
            if reserved != 0:
                problems.append(f"frame {i}: reserved={reserved}, expected 0")
    if problems:
        for item in problems[:20]:
            print(f"[verify] FAIL {item}")
        raise SystemExit(f"{len(problems)} structural problem(s) in {path}")
    print(f"[verify] OK {fw}x{fh} {count} frames, {len(data)} bytes, payload starts at {header_end}")


def write_preview(
    path: Path,
    frames: list[bytes],
    width: int,
    height: int,
    palette: list[tuple[int, int, int]],
    columns: int,
) -> None:
    rows = (len(frames) + columns - 1) // columns
    sheet = Image.new("RGBA", (columns * width, rows * height), (32, 32, 32, 255))
    for index, frame in enumerate(frames):
        cell = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        # Index 1 is the shadow marker; the engine paints it as translucent black,
        # so preview it that way instead of showing the palette's own colour there.
        cell.putdata([
            (0, 0, 0, 110) if value == SHADOW_INDEX else (*palette[value], 0 if value == 0 else 255)
            for value in frame
        ])
        sheet.alpha_composite(cell, ((index % columns) * width, (index // columns) * height))
    path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(path)
    print(f"[preview] {path}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--frames", type=Path, help="directory of numbered PNG frames")
    source.add_argument("--sheet", type=Path, help="single sprite sheet PNG")
    parser.add_argument("--cols", type=int, default=1, help="sheet columns (with --sheet)")
    parser.add_argument("--rows", type=int, default=1, help="sheet rows (with --sheet)")
    parser.add_argument("--order", choices=("row", "column"), default="row", help="sheet slicing order")
    parser.add_argument("--canvas", default=f"{CANVAS[0]}x{CANVAS[1]}", help="frame canvas WxH")
    parser.add_argument("--out", type=Path, required=True, help="output .shp path")
    parser.add_argument("--palette", default="unittem.pal", help="palette name inside the game MIX files")
    parser.add_argument("--palette-file", type=Path, help="read a loose .pal instead of the MIX copy")
    parser.add_argument("--house-marker", help="RRGGBB colour in the PNG that should become side colour")
    parser.add_argument("--shadow", dest="shadow", action="store_true", default=False,
                        help="append one baked shadow frame per action frame (structures only; "
                             "RA2 draws infantry shadows itself)")
    parser.add_argument("--no-shadow", dest="shadow", action="store_false")
    parser.add_argument("--pad-empty", dest="pad_empty", action="store_true", default=True,
                        help="pad to 2x the action frame count with empty frames (infantry layout)")
    parser.add_argument("--no-pad-empty", dest="pad_empty", action="store_false")
    parser.add_argument("--preview", type=Path, help="write a PNG contact sheet of the quantised frames")
    parser.add_argument("--preview-columns", type=int, default=8)
    args = parser.parse_args()

    try:
        width, height = (int(value) for value in args.canvas.lower().split("x"))
    except ValueError:
        raise SystemExit(f"bad --canvas {args.canvas!r}, expected e.g. 78x66")

    if args.palette_file:
        raw = args.palette_file.read_bytes()
    else:
        raw = find_game_file(args.palette)
    if len(raw) != 768:
        raise SystemExit(f"unexpected palette size {len(raw)} (expected 768 bytes)")
    palette = [tuple(min(255, channel * 4) for channel in raw[i : i + 3]) for i in range(0, 768, 3)]

    images = (
        load_from_dir(args.frames, {args.preview} if args.preview else None)
        if args.frames
        else load_from_sheet(args.sheet, args.cols, args.rows, args.order)
    )

    marker = parse_hex(args.house_marker) if args.house_marker else None
    actions = [to_index_frame(image, width, height, palette, marker) for image in images]
    frames = list(actions)
    if args.shadow:
        frames.extend(shadow_of(frame, width, height) for frame in actions)
    if args.pad_empty:
        # Infantry SHP files in the retail game keep a second copy of the frame
        # count as empty slots (gi.shp: 744 frames, 0..371 filled, 372..743 empty).
        # The engine derives its shadow offset from that layout, so fill it.
        frames.extend(b"" for _ in actions)

    written_w, written_h, count = write_shp_frames(args.out, width, height, frames, palette)
    tail = count - len(actions)
    tail_kind = "shadow" if args.shadow else "empty"
    print(f"[write] {args.out} {written_w}x{written_h} {count} frames "
          f"({len(actions)} action + {tail} {tail_kind})")
    verify(args.out, count, written_w, written_h)

    if args.preview:
        write_preview(args.preview, frames, written_w, written_h, palette, max(1, args.preview_columns))

    opaque = sum(1 for frame in actions for value in frame if value)
    print(f"[stats] opaque pixels across action frames: {opaque}")
    if args.shadow:
        print("[note] shadow frames are appended after the action frames "
              "(retail layout: shadow index = action index + action count)")
    elif args.pad_empty:
        print("[note] action frames are followed by the same number of empty slots, "
              "matching how retail infantry SHP files are laid out")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
