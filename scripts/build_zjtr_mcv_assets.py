# -*- coding: utf-8 -*-
"""Build the White Grub MCV VXL/HVA and deployed construction-yard SHP.

The mobile model is authored procedurally as a MagicaVoxel source and then
converted with Vengi so the game receives proper RA2 palette mapping and
surface normals.  The deployed source is the transparent building render; this
script reduces it to the RA2 unit palette and writes a TS/RA2 RLE-Zero SHP.

Usage:
    python scripts/build_zjtr_mcv_assets.py
"""
from __future__ import annotations

import math
import os
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter


ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools" / "py" / "pkg"))

import ra2mix  # noqa: E402


GAME = ROOT / "rad2"
SOURCE_DIR = ROOT / "assets" / "game-art-source"
MOD_DIR = ROOT / "mod"
VOX_SOURCE = SOURCE_DIR / "zjtrmcv.vox"
VXL_OUTPUT = MOD_DIR / "zjtrmcv.vxl"
HVA_OUTPUT = MOD_DIR / "zjtrmcv.hva"
SHP_OUTPUT = MOD_DIR / "zjtrcy.shp"
BUILDUP_OUTPUT = MOD_DIR / "zjtrcymk.shp"
ACTIVE_OUTPUT = MOD_DIR / "zjtrcy_a.shp"
PRODUCTION_OUTPUT = MOD_DIR / "zjtrcy_b.shp"
SHP_PREVIEW = SOURCE_DIR / "zjtrcy_ingame_preview.png"
VENGI = (
    ROOT
    / "tools"
    / "downloads"
    / "vengi"
    / "portable"
    / "vengi"
    / "voxconvert"
    / "vengi-voxconvert.exe"
)


COLORS: dict[str, tuple[int, int, int, int]] = {
    "ivory": (232, 221, 198, 255),
    "ivory_hi": (255, 246, 221, 255),
    "pink": (222, 151, 160, 255),
    "pink_dark": (169, 94, 110, 255),
    "track": (39, 44, 48, 255),
    "metal": (78, 84, 87, 255),
    "steel": (154, 166, 183, 255),
    "navy": (41, 52, 74, 255),
    "cyan": (30, 225, 234, 255),
    "cyan_dark": (8, 91, 112, 255),
    "hazard": (244, 178, 31, 255),
    "team": (238, 28, 36, 255),
}


def chunk(tag: bytes, content: bytes, children: bytes = b"") -> bytes:
    return tag + struct.pack("<II", len(content), len(children)) + content + children


def add_box(
    solid: dict[tuple[int, int, int], str],
    x0: int,
    x1: int,
    y0: int,
    y1: int,
    z0: int,
    z1: int,
    material: str,
) -> None:
    for z in range(z0, z1 + 1):
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                solid[(x, y, z)] = material


def add_ellipsoid(
    solid: dict[tuple[int, int, int], str],
    center: tuple[float, float, float],
    radii: tuple[float, float, float],
    material: str,
) -> None:
    cx, cy, cz = center
    rx, ry, rz = radii
    for z in range(max(0, math.floor(cz - rz)), math.ceil(cz + rz) + 1):
        for y in range(max(0, math.floor(cy - ry)), math.ceil(cy + ry) + 1):
            for x in range(max(0, math.floor(cx - rx)), math.ceil(cx + rx) + 1):
                value = ((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2 + ((z - cz) / rz) ** 2
                if value <= 1.0:
                    solid[(x, y, z)] = material


def build_mobile_voxels() -> tuple[tuple[int, int, int], dict[tuple[int, int, int], str]]:
    """Return a RA2-scaled model with the vehicle's long axis on VXL X."""
    size = (77, 31, 34)
    solid: dict[tuple[int, int, int], str] = {}

    def box(*args):
        add_box(solid, *args)

    def ball(center, radii, color):
        add_ellipsoid(solid, center, radii, color)

    # Twin crawler bogies, independent hubs and articulated side skirts.
    box(5, 72, 5, 25, 6, 12, "metal")
    for side in (-1, 1):
        def band(x0, x1, a, b, z0, z1, material):
            y0, y1 = sorted((15+side*a, 15+side*b))
            box(x0, x1, y0, y1, z0, z1, material)

        band(7, 69, 8, 13, 1, 9, "track")
        for x in (7, 69):
            ball((x,15+11*side,5), (5,3,4), "track")
        for x in range(8, 70, 10):
            ball((x,15+13*side,5), (4,1,3.8), "metal")
            band(x-1,x+1,14,14,4,6,"steel")
        for x in range(6, 71, 4):
            band(x,x+1,10,14,0,1,"metal")
        band(4,72,9,14,10,12,"steel")
        for x in (6,19,32,45,58):
            band(x,x+10,12,14,11,14,"navy")
            band(x+1,x+9,13,14,14,15,"ivory")
            band(x+2,x+4,14,14,12,13,"hazard")
        # Hinged outriggers and striped jacking feet.
        for x in (20,58):
            band(x,x+5,11,14,9,19,"metal")
            band(x+1,x+4,13,14,12,18,"hazard")
            band(x+1,x+4,13,14,14,15,"track")

    # Faceted command cab. The windshield slopes back towards the antenna pods.
    for z in range(12,25):
        nose = 3+max(0,z-16)//2
        r = 11-max(0,z-21)//2
        box(nose,21,15-r,15+r,z,z,"ivory" if z<24 else "ivory_hi")
        if 16<=z<=21:
            box(nose-1,16,15-r,15+r,z,z,"navy")
            for side in (-1,1):
                a,b = sorted((15+side*2,15+side*9))
                box(nose-1,nose,a,b,z,z,"cyan_dark" if z<20 else "cyan")
                box(9,14,15+side*r,15+side*r,z,z,"cyan_dark")
    box(1,5,4,26,9,12,"metal")
    box(0,3,9,21,10,14,"track")
    for y in (5,21):
        box(1,4,y,y+4,13,15,"hazard")
        box(0,2,y+1,y+3,14,15,"ivory_hi")
    for side in (-1,1):
        y=15+side*7
        box(15,20,y-2,y+2,24,25,"team")
        for z in range(25,32):
            y=15+side*(6+(z-25)//2)
            box(16,17,y-1,y+1,z,z,"metal")
        ball((16,y,31),(2.7,2.7,2.3),"cyan")
        box(15,16,y-1,y,33,33,"ivory_hi")

    # Three curved shells carry the folded yard. Raised ribs are remappable.
    for x in range(22,60):
        for y in range(3,28):
            r=abs(y-15)
            top=round(15+9*math.sqrt(1-(r/12.5)**2))
            mat="ivory_hi" if r<7 else "ivory"
            if x in (22,23,34,35,46,47,58,59):
                mat="metal"
            if x in (25,26,27,53,54,55):
                mat="team"
                top+=1
            box(x,x,y,y,12,top,mat)
    for y in (4,25):
        box(37,44,y,y+1,16,20,"navy")
        for x in (38,41,44):
            box(x,x,y,y+1,17,19,"steel")
    # Turret ring, rear radiator, counterweight, telescoping truss and piston.
    box(60,73,5,25,12,18,"navy")
    for y in range(6,26,3):
        box(71,74,y,y,13,17,"steel")
    for y in (6,21):
        box(61,70,y,y+3,18,20,"team")
        box(72,74,y,y+3,10,12,"pink_dark")
    ball((65,15,21),(7,8,4),"steel")
    box(62,69,10,20,21,29,"hazard")
    for y in (9,19):
        box(62,68,y,y+2,23,27,"track")
        box(64,66,y,y+2,24,26,"steel")
    for x in range(28,65):
        z=26+(64-x)//8
        box(x,x,12,18,z-1,z+1,"navy")
        box(x,x,13,17,z+2,z+2,"steel")
        if x in (28,29,30,43,44,57,58):
            box(x,x,11,19,z-2,z+2,"hazard")
        for y in (10,19):
            if 35<=x<=60:
                box(x,x,y,y+1,z-2,z-1,"steel" if x<48 else "metal")
    box(28,31,14,16,25,28,"track")
    assert all(0<=v<limit for point in solid for v,limit in zip(point,size))

    # Only surface voxels are needed.  Keep coloured panels even when embedded.
    protected = {"cyan", "cyan_dark", "hazard", "team"}
    surface: dict[tuple[int, int, int], str] = {}
    neighbours = ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1))
    for position, material in solid.items():
        x, y, z = position
        if material in protected or any((x + dx, y + dy, z + dz) not in solid for dx, dy, dz in neighbours):
            surface[position] = material
    return size, surface


def render_mobile_preview(voxels: dict[tuple[int, int, int], str]) -> None:
    """Render a small deterministic isometric authoring preview."""
    projected = [((x - y) * 3, (x + y) * 2 - z * 4) for x, y, z in voxels]
    min_x = min(point[0] for point in projected) - 6
    max_x = max(point[0] for point in projected) + 6
    min_y = min(point[1] for point in projected) - 6
    max_y = max(point[1] for point in projected) + 9
    preview = Image.new("RGBA", (max_x - min_x + 1, max_y - min_y + 1), (0, 0, 0, 0))
    draw = ImageDraw.Draw(preview)

    def shade(rgb: tuple[int, int, int, int], factor: float) -> tuple[int, int, int, int]:
        return tuple(min(255, round(channel * factor)) for channel in rgb[:3]) + (255,)

    for (x, y, z), material in sorted(voxels.items(), key=lambda item: sum(item[0])):
        sx = (x - y) * 3 - min_x
        sy = (x + y) * 2 - z * 4 - min_y
        colour = COLORS[material]
        draw.polygon(((sx, sy - 4), (sx + 3, sy - 2), (sx, sy), (sx - 3, sy - 2)), fill=shade(colour, 1.10))
        draw.polygon(((sx - 3, sy - 2), (sx, sy), (sx, sy + 4), (sx - 3, sy + 2)), fill=shade(colour, 0.72))
        draw.polygon(((sx + 3, sy - 2), (sx, sy), (sx, sy + 4), (sx + 3, sy + 2)), fill=shade(colour, 0.88))

    preview.thumbnail((220, 180), Image.Resampling.LANCZOS)
    preview.save(SOURCE_DIR / "zjtrmcv_ingame_preview.png")


def write_magica_vox(path: Path) -> int:
    size, voxels = build_mobile_voxels()
    names = list(COLORS)
    indices = {name: i + 1 for i, name in enumerate(names)}
    ordered = sorted(voxels.items(), key=lambda item: (item[0][2], item[0][1], item[0][0]))
    xyzi = struct.pack("<I", len(ordered)) + b"".join(
        struct.pack("<BBBB", x, y, z, indices[material])
        for (x, y, z), material in ordered
    )
    palette = [COLORS[name] for name in names]
    palette.extend([(0, 0, 0, 0)] * (256 - len(palette)))
    rgba = b"".join(struct.pack("<BBBB", *entry) for entry in palette)
    children = (
        chunk(b"SIZE", struct.pack("<III", *size))
        + chunk(b"XYZI", xyzi)
        + chunk(b"RGBA", rgba)
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"VOX " + struct.pack("<I", 150) + chunk(b"MAIN", b"", children))
    return len(ordered)


def run_vengi() -> None:
    if not VENGI.exists():
        raise SystemExit(f"missing Vengi converter: {VENGI}")
    home = SOURCE_DIR / ".vengi"
    home.mkdir(parents=True, exist_ok=True)
    HVA_OUTPUT.unlink(missing_ok=True)
    # A direct VOX -> VXL conversion writes normal index 0 for every voxel.
    # Round-trip through a marching-cubes OBJ so Vengi has actual surface
    # normals to map onto the RA2 normal table during the second conversion.
    with tempfile.TemporaryDirectory(prefix="zjtrmcv-", dir=home) as temporary:
        mesh = Path(temporary) / "zjtrmcv.obj"
        commands = (
            [
                str(VENGI),
                "-set",
                "voxformat_meshmode",
                "1",
                "-set",
                "voxformat_withnormals",
                "true",
                "-set",
                "voxformat_reusevertices",
                "true",
                "--force",
                "--input",
                str(VOX_SOURCE),
                "--output",
                str(mesh),
            ],
            [
                str(VENGI),
                "-set",
                "palette",
                "built-in:redalert2",
                "-set",
                "normalpalette",
                "built-in:redalert2",
                "-set",
                "voxformat_createpalette",
                "false",
                "-set",
                "voxformat_voxelsize",
                "75",
                "--surface-only",
                "--force",
                "--input",
                str(mesh),
                "--output",
                str(VXL_OUTPUT),
            ],
        )
        for command in commands:
            result = subprocess.run(command, cwd=VENGI.parent, text=True, capture_output=True)
            if result.returncode:
                raise SystemExit(result.stdout + result.stderr)
    normalize_vxl(VXL_OUTPUT, "BODY")
    extend_mcv_antennae(VXL_OUTPUT)
    # This model has one rigid section, so an identity HVA is both sufficient
    # and avoids converter-specific translation matrices moving it underground.
    write_identity_hva(HVA_OUTPUT, "BODY")
    render_vxl_preview()


def normalize_vxl(path: Path, section: str) -> None:
    """Match stock RA2 vehicle bounds and remove converter-origin offsets."""
    data = bytearray(path.read_bytes())
    source_palette = [tuple(data[34 + index * 3 : 37 + index * 3]) for index in range(256)]
    stock_mcv = find_game_file("mcv.vxl")
    game_palette = [tuple(stock_mcv[34 + index * 3 : 37 + index * 3]) for index in range(256)]
    colour_map = [nearest_index(colour, game_palette) for colour in source_palette]
    colour_map[37] = 23  # explicit red clamps become house-colour accents
    data[34:802] = stock_mcv[34:802]
    limbs, _tailers, body_size = struct.unpack_from("<III", data, 20)
    if limbs != 1:
        raise SystemExit("ZJTR MCV must remain a single-section VXL")
    tailer = 802 + limbs * 28 + body_size
    data[802:818] = section.encode("ascii")[:15].ljust(16, b"\0")
    identity = (1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0)
    struct.pack_into("<12f", data, tailer + 16, *identity)
    # Keep the world-space footprint close to the stock AMCV even though the
    # smooth remesh uses a few more samples than the original voxel grid.
    struct.pack_into("<6f", data, tailer + 64, -38.5, -15.5, 0.0, 38.5, 15.5, 34.0)

    # Vengi's built-in palette has a different index ordering than YR's actual
    # unittem palette.  The game renders by index, so remap every voxel into the
    # stock MCV palette; only explicit red clamps enter the house-colour ramp.
    span_start_offset, span_end_offset, span_data_offset = struct.unpack_from("<III", data, tailer)
    size_x, size_y, size_z = data[tailer + 88 : tailer + 91]
    columns = size_x * size_y
    body_base = 802 + limbs * 28
    starts = struct.unpack_from(f"<{columns}i", data, body_base + span_start_offset)
    ends = struct.unpack_from(f"<{columns}i", data, body_base + span_end_offset)
    span_base = body_base + span_data_offset
    for start, end in zip(starts, ends):
        if start < 0:
            continue
        cursor = span_base + start
        limit = span_base + end
        z = 0
        while cursor <= limit and z < size_z:
            skip, count = data[cursor : cursor + 2]
            cursor += 2
            z += skip
            if not count:
                break
            for _ in range(count):
                data[cursor] = colour_map[data[cursor]]
                cursor += 2
                z += 1
            cursor += 1
    path.write_bytes(data)


def extend_mcv_antennae(path: Path) -> None:
    """Apply option A after remeshing so the vehicle retains its original scale."""
    data = path.read_bytes()
    tail = bytearray(data[-92:])
    width, height, depth = tail[88:91]
    if (width, height, depth) != (78, 32, 37):
        raise ValueError("Expected the base MCV mesh before antenna extension")
    start, end, spans = struct.unpack_from("<III", tail)
    count = width * height
    columns = [{} for _ in range(count)]
    for j, offset in enumerate(struct.unpack_from(f"<{count}i", data, 830 + start)):
        if offset < 0:
            continue
        pos = 830 + spans + offset
        z = 0
        while z < depth:
            skip, length = data[pos:pos+2]
            pos += 2
            z += skip
            if not length:
                break
            for _ in range(length):
                # Shift both pods, including their highlights and normals.
                target, level = j, z
                if j % width >= 55 and z >= 30:
                    target += (2 if j // width >= 16 else -2) * width
                    level += 8
                columns[target][level] = data[pos:pos+2]
                pos += 2
                z += 1
            pos += 1

    for side, center in ((-1, 8), (1, 23)):
        for x in (58, 59):
            for dy in (-1, 0, 1):
                j = x + (center + dy) * width
                # The remeshed stem is hollow. Sample the corresponding outer face.
                metal = columns[(58 if x == 58 else 60) + (center + dy) * width][29]
                for step in range(1, 9):
                    columns[j + side * (step // 4) * width][29 + step] = metal

    # VXL stores inclusive offsets into variable-length vertical spans.
    body = bytearray(data[830:830+spans])
    for j, column in enumerate(columns):
        first = len(body) - spans
        z = 0
        if column:
            while z < depth + 8:
                base = z
                while z < depth + 8 and z not in column:
                    z += 1
                bottom = z
                while z in column:
                    z += 1
                body.extend((bottom - base, z - bottom))
                for level in range(bottom, z):
                    body.extend(column[level])
                body.append(z - bottom)
        struct.pack_into("<i", body, start + j*4, first if column else -1)
        struct.pack_into("<i", body, end + j*4, len(body)-spans-1 if column else -1)
    header = bytearray(data[:830])
    struct.pack_into("<I", header, 28, len(body))
    tail[90] = depth + 8
    struct.pack_into("<f", tail, 84, 34.0 * (depth + 8) / depth)
    path.write_bytes(header + body + tail)


def render_vxl_preview() -> None:
    command = [
        str(VENGI),
        "--image",
        "--isometric",
        "--force",
        "--input",
        str(VXL_OUTPUT),
        "--output",
        str(SOURCE_DIR / "zjtrmcv_ingame_preview.png"),
    ]
    result = subprocess.run(command, cwd=VENGI.parent, text=True, capture_output=True)
    if result.returncode:
        raise SystemExit(result.stdout + result.stderr)


def section_name_from_vxl(path: Path) -> str:
    data = path.read_bytes()
    if data[:15] != b"Voxel Animation" or len(data) < 830:
        raise SystemExit(f"invalid VXL output: {path}")
    return data[802:818].split(b"\0", 1)[0].decode("ascii") or "Body"


def write_identity_hva(path: Path, section: str, model: str = "ZJTRMCV") -> None:
    name = section.encode("ascii")[:15].ljust(16, b"\0")
    identity = (1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0)
    path.write_bytes(model.encode("ascii").ljust(16, b"\0") + struct.pack("<II", 1, 1) + name + struct.pack("<12f", *identity))


def find_game_file(name: str) -> bytes:
    wanted = name.lower()

    def walk(blob: bytes) -> bytes | None:
        try:
            files = ra2mix.read(mix_data=blob)
        except Exception:  # noqa: BLE001 - corrupt/non-MIX nested resources are ignored
            return None
        for filename, data in files.items():
            if filename.lower() == wanted:
                return data
            if filename.lower().endswith(".mix"):
                found = walk(data)
                if found is not None:
                    return found
        return None

    for top in ("ra2.mix", "ra2md.mix"):
        found = walk((GAME / top).read_bytes())
        if found is not None:
            return found
    raise SystemExit(f"could not find {name} in game MIX files")


def palette24() -> tuple[bytes, list[tuple[int, int, int]]]:
    raw = find_game_file("unittem.pal")
    if len(raw) != 768:
        raise SystemExit(f"unexpected unittem.pal size: {len(raw)}")
    # Westwood PAL channels are six-bit.  Preserve the bytes for game indexes,
    # but expand to 8-bit for colour-distance calculations and previews.
    rgb = [tuple(min(255, channel * 4) for channel in raw[i : i + 3]) for i in range(0, 768, 3)]
    return raw, rgb


def nearest_index(rgb: tuple[int, int, int], palette: list[tuple[int, int, int]]) -> int:
    r, g, b = rgb
    best_index = 1
    best_distance = 1 << 62
    for index, (pr, pg, pb) in enumerate(palette[1:], 1):
        if 16 <= index <= 31:  # reserve the house-colour ramp for explicit accents
            continue
        distance = 3 * (r - pr) ** 2 + 4 * (g - pg) ** 2 + 2 * (b - pb) ** 2
        if distance < best_distance:
            best_distance = distance
            best_index = index
    return best_index


def yard_colour(rgb: tuple[int, int, int], palette: list[tuple[int, int, int]],
                cache: dict[tuple[int, int, int], int]) -> int:
    if rgb not in cache:
        r, g, b = rgb
        if r > 55 and r > g * 1.65 and r > b * 1.45 and b >= g * 0.60:
            # The house ramp runs from bright (16) to dark (31).
            cache[rgb] = 31 - min(15, r * 16 // 256)
        else:
            cache[rgb] = nearest_index(rgb, palette)
    return cache[rgb]


def prepare_building_frames() -> tuple[int, int, list[bytes], list[tuple[int, int, int]], Image.Image]:
    source_path = SOURCE_DIR / "a87_construction_yard.png"
    image = Image.open(source_path).convert("RGBA")
    alpha = image.getchannel("A")
    bbox = alpha.point(lambda value: 255 if value >= 16 else 0).getbbox()
    if bbox is None:
        raise SystemExit(f"source has no opaque pixels: {source_path}")
    image = image.crop(bbox)
    image.thumbnail((212, 148), Image.Resampling.LANCZOS)
    image = image.filter(ImageFilter.UnsharpMask(radius=1.0, percent=120, threshold=3))

    width, height = 284, 226
    canvas = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    x = (width - image.width) // 2
    y = 222 - image.height
    canvas.alpha_composite(image, (x, y))

    _raw_palette, palette = palette24()
    cache: dict[tuple[int, int, int], int] = {}

    def quantize(frame: Image.Image) -> bytes:
        out = bytearray(width * height)
        for i, (r, g, b, a) in enumerate(frame.get_flattened_data()):
            if a < 72:
                continue
            out[i] = yard_colour((r, g, b), palette, cache)
        return bytes(out)

    normal = quantize(canvas)
    damaged_img = ImageEnhance.Brightness(ImageEnhance.Color(canvas).enhance(0.72)).enhance(0.78)
    critical_img = ImageEnhance.Brightness(ImageEnhance.Color(canvas).enhance(0.50)).enhance(0.60)
    # Visible scorch marks and missing edge pieces make damage states readable
    # at game scale instead of being brightness-only copies.
    for frame, severity in ((damaged_img, 1), (critical_img, 2)):
        draw = ImageDraw.Draw(frame, "RGBA")
        draw.ellipse(
            (
                x + image.width * 0.50,
                y + image.height * 0.36,
                x + image.width * 0.70,
                y + image.height * 0.62,
            ),
            fill=(15, 9, 8, 115 + severity * 35),
        )
        draw.polygon(
            (
                (x + image.width * 0.19, y + image.height * 0.70),
                (x + image.width * 0.30, y + image.height * 0.58),
                (x + image.width * 0.36, y + image.height * 0.88),
            ),
            fill=(20, 12, 10, 105 + severity * 30),
        )
        frame.putalpha(canvas.getchannel("A"))
        if severity == 2:
            damage_alpha = frame.getchannel("A")
            alpha_draw = ImageDraw.Draw(damage_alpha)
            alpha_draw.polygon(
                (
                    (x + image.width * 0.78, y + image.height * 0.30),
                    (x + image.width * 0.94, y + image.height * 0.42),
                    (x + image.width * 0.88, y + image.height * 0.59),
                ),
                fill=0,
            )
            frame.putalpha(damage_alpha)
    main_frames = [normal, quantize(damaged_img), quantize(critical_img)]
    shadows: list[bytes] = []
    for main in main_frames:
        shadow = bytearray(width * height)
        for sy in range(height - 13):
            for sx in range(width - 9):
                if main[sy * width + sx]:
                    tx = sx + 9
                    ty = sy + 13
                    shadow[ty * width + tx] = 1
        shadows.append(bytes(shadow))
    return width, height, main_frames + shadows, palette, canvas


def rle_zero_ts(frame: bytes, width: int, height: int) -> bytes:
    output = bytearray()
    for y in range(height):
        row = frame[y * width : (y + 1) * width]
        encoded = bytearray()
        x = 0
        while x < width:
            value = row[x]
            if value:
                encoded.append(value)
                x += 1
                continue
            run = 1
            while x + run < width and row[x + run] == 0 and run < 255:
                run += 1
            encoded.extend((0, run))
            x += run
        output.extend(struct.pack("<H", len(encoded) + 2))
        output.extend(encoded)
    return bytes(output)


def frame_crop(frame: bytes, width: int, height: int) -> tuple[int, int, int, int, bytes]:
    xs: list[int] = []
    ys: list[int] = []
    for i, value in enumerate(frame):
        if value:
            xs.append(i % width)
            ys.append(i // width)
    if not xs:
        return 0, 0, 0, 0, b""
    x0, x1 = min(xs), max(xs)
    y0, y1 = min(ys), max(ys)
    crop_width = x1 - x0 + 1
    crop_height = y1 - y0 + 1
    crop = b"".join(frame[y * width + x0 : y * width + x1 + 1] for y in range(y0, y1 + 1))
    return x0, y0, crop_width, crop_height, crop


def write_shp_frames(
    path: Path,
    width: int,
    height: int,
    frames: list[bytes],
    palette: list[tuple[int, int, int]],
    preview_path: Path | None = None,
) -> tuple[int, int, int]:
    header_size = 8 + len(frames) * 24
    payload = bytearray()
    infos: list[tuple[int, int, int, int, int, bytes, int, int]] = []
    for frame in frames:
        x, y, fw, fh, crop = frame_crop(frame, width, height)
        while (header_size + len(payload)) % 8:
            payload.append(0)
        offset = header_size + len(payload) if crop else 0
        encoded = rle_zero_ts(crop, fw, fh) if crop else b""
        payload.extend(encoded)
        opaque = [palette[value] for value in crop if value and value != 1]
        if opaque:
            avg = tuple(sum(pixel[channel] for pixel in opaque) // len(opaque) for channel in range(3))
        else:
            avg = (0, 0, 0)
        infos.append((x, y, fw, fh, 3, bytes((*avg, 0)), 0, offset))

    data = bytearray(struct.pack("<HHHH", 0, width, height, len(frames)))
    for x, y, fw, fh, flags, frame_color, reserved, offset in infos:
        data.extend(struct.pack("<HHHHI", x, y, fw, fh, flags))
        data.extend(frame_color)
        data.extend(struct.pack("<II", reserved, offset))
    data.extend(payload)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)

    # Save exactly what the first frame will look like with unittem.pal.
    if preview_path is not None:
        preview = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        preview.putdata([(*palette[value], 0 if value == 0 else 255) for value in frames[0]])
        preview.save(preview_path)
    return width, height, len(frames)


def shadow_frame(main: bytes, width: int, height: int, dx: int = 9, dy: int = 13) -> bytes:
    shadow = bytearray(width * height)
    for sy in range(height - dy):
        for sx in range(width - dx):
            if main[sy * width + sx]:
                shadow[(sy + dy) * width + sx + dx] = 1
    return bytes(shadow)


def make_buildup_frames(
    canvas: Image.Image,
    width: int,
    height: int,
    palette: list[tuple[int, int, int]],
) -> list[bytes]:
    cache: dict[tuple[int, int, int], int] = {}

    def quantize(frame: Image.Image) -> bytes:
        out = bytearray(width * height)
        for i, (r, g, b, a) in enumerate(frame.get_flattened_data()):
            if a < 72:
                continue
            out[i] = yard_colour((r, g, b), palette, cache)
        return bytes(out)

    bbox = canvas.getchannel("A").getbbox()
    if bbox is None:
        raise SystemExit("empty construction-yard canvas")
    source = canvas.crop(bbox)
    frames: list[bytes] = []
    steps = 24
    for index in range(steps):
        progress = (index + 1) / steps
        scale = 0.18 + progress * 0.82
        scaled = source.resize(
            (max(1, round(source.width * scale)), max(1, round(source.height * scale))),
            Image.Resampling.LANCZOS,
        )
        reveal = max(1, round(scaled.height * min(1.0, progress * 1.35)))
        scaled = scaled.crop((0, scaled.height - reveal, scaled.width, scaled.height))
        frame = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        frame.alpha_composite(scaled, ((width - scaled.width) // 2, 222 - reveal))
        frames.append(quantize(frame))
    return frames + [shadow_frame(frame, width, height) for frame in frames]


def make_light_frames(
    main: bytes,
    width: int,
    height: int,
    palette: list[tuple[int, int, int]],
    count: int,
) -> list[bytes]:
    mask = [
        bool(value and palette[value][1] > palette[value][0] + 24 and palette[value][2] > palette[value][0] + 24)
        for value in main
    ]
    frames: list[bytes] = []
    for damaged in (False, True):
        for index in range(count):
            pulse = (math.sin(index * math.tau / count) + 1.0) / 2.0
            strength = (0.55 + pulse * 0.45) * (0.65 if damaged else 1.0)
            colour = nearest_index(
                (round(35 * strength), round(235 * strength), round(245 * strength)), palette
            )
            out = bytearray(width * height)
            for pixel, enabled in enumerate(mask):
                if enabled and (not damaged or (pixel + index) % 5):
                    out[pixel] = colour
            frames.append(bytes(out))
    return frames


def write_all_shp() -> tuple[int, int, int]:
    width, height, frames, palette, canvas = prepare_building_frames()
    result = write_shp_frames(SHP_OUTPUT, width, height, frames, palette, SHP_PREVIEW)
    buildup = make_buildup_frames(canvas, width, height, palette)
    write_shp_frames(BUILDUP_OUTPUT, width, height, buildup, palette)
    write_shp_frames(
        ACTIVE_OUTPUT,
        width,
        height,
        make_light_frames(frames[0], width, height, palette, 6),
        palette,
    )
    write_shp_frames(
        PRODUCTION_OUTPUT,
        width,
        height,
        make_light_frames(frames[0], width, height, palette, 12),
        palette,
    )
    return result


def main() -> None:
    SOURCE_DIR.mkdir(parents=True, exist_ok=True)
    MOD_DIR.mkdir(parents=True, exist_ok=True)
    voxel_count = write_magica_vox(VOX_SOURCE)
    run_vengi()
    width, height, frame_count = write_all_shp()
    print(
        f"OK: voxels={voxel_count}; VXL={VXL_OUTPUT.stat().st_size}B; "
        f"HVA={HVA_OUTPUT.stat().st_size}B; SHP={width}x{height}/{frame_count} frames/"
        f"{SHP_OUTPUT.stat().st_size}B; buildup={BUILDUP_OUTPUT.stat().st_size}B"
    )


if __name__ == "__main__":
    main()
