"""Turn the raw 3D renders into the project's sticker art style.

The A87 style sheet (images/a87/a87_02_三视图.png) defines the target:

  * thin brown contour lines, not hard black
  * flat fill with a white -> faint pink gradient running down the body
  * no specular highlights, no texture
  * a single soft grey-purple contact shadow beneath the unit

Classification cannot be done on the lit render alone: white body, cream
sclera and pale pink blush all look alike once shaded.  So the renderer
produces a second, flat "id" pass in which every material is painted with a
unique pure colour; the styliser then matches those exact values to decide
what each pixel is, and takes only the shading from the beauty pass.

Pipeline: 4x render -> posterise into flat fills -> brown contour on the
silhouette and interior edges -> contact shadow -> downsample to game size.
"""
import os
import sys

from PIL import Image, ImageChops, ImageDraw, ImageFilter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# id colour -> (flat sticker colour, is_flat_shaded)
#
# The ids are pure, saturated colours that never appear in the beauty pass,
# so an exact match is unambiguous.
ID_MAP = {
    (16, 0, 0):   ((252, 250, 246), True),    # body
    (32, 0, 0):   ((250, 214, 220), True),    # pink underside
    (48, 0, 0):   ((246, 178, 180), False),   # blush
    (64, 0, 0):   ((255, 253, 248), False),   # teeth
    (80, 0, 0):   ((86, 58, 44), False),      # pupil
    (96, 0, 0):   ((150, 44, 44), False),     # mouth
    (112, 0, 0):  ((214, 92, 96), False),     # tongue
    (128, 0, 0):  ((96, 226, 222), False),    # energy core
    (144, 0, 0):  ((78, 62, 60), False),      # antenna
    (160, 0, 0):  ((250, 206, 210), False),   # feet
    (176, 0, 0):  ((96, 100, 112), False),    # carapace
    (192, 0, 0):  ((252, 250, 244), False),   # eye sclera
}
BODY_ID = (255, 0, 0)
PINK_ID = (255, 128, 0)

CONTOUR_RGB = (92, 62, 58)
SHADOW_RGB = (176, 166, 186)

BANDS = 4          # posterise steps for the body shading
GRADIENT = 0.34    # how much the body darkens towards the belly


def _posterise(value: float) -> float:
    value = min(1.0, max(0.0, value))
    return round(value * (BANDS - 1)) / (BANDS - 1)


def _nearest_id(rgb):
    """Nearest id colour.

    The id pass is rendered with anti-aliasing, so edge pixels are blends of
    two ids.  Matching has to be exact first (a pixel that equals an id is
    that id), then fall back to nearest neighbour with a tight tolerance so
    two saturated ids never steal each other's pixels.
    """
    if rgb in ID_MAP:
        return rgb
    best = None
    best_distance = None
    for key in ID_MAP:
        distance = (rgb[0] - key[0]) ** 2 + (rgb[1] - key[1]) ** 2 \
            + (rgb[2] - key[2]) ** 2
        if best_distance is None or distance < best_distance:
            best_distance = distance
            best = key
    # only accept blends that are genuinely close to one id
    if best_distance > 90 * 90:
        return None
    return best


def flatten(beauty: Image.Image, ids: Image.Image) -> Image.Image:
    """Replace every pixel with its flat sticker colour."""
    width, height = beauty.size
    src = beauty.convert("RGB").load()
    id_px = ids.convert("RGB").load()
    out = Image.new("RGB", (width, height), (0, 0, 0))
    dst = out.load()

    for y in range(height):
        # vertical gradient: white at the top, faint pink at the belly
        vertical = 1.0 - GRADIENT * (y / max(1, height - 1))
        for x in range(width):
            key = _nearest_id(id_px[x, y])
            entry = ID_MAP.get(key) if key else None
            if entry is None:
                dst[x, y] = (0, 0, 0)
                continue
            base, shaded = entry
            if not shaded:
                dst[x, y] = base
                continue
            pixel = src[x, y]
            luminance = (pixel[0] * 299 + pixel[1] * 587 + pixel[2] * 114) // 1000
            peak = max(1, (base[0] * 299 + base[1] * 587 + base[2] * 114) // 1000)
            level = _posterise(luminance / peak) * vertical + (1.0 - vertical) * 0.55
            level = min(1.0, max(0.0, level))
            dst[x, y] = tuple(min(255, int(c * level)) for c in base)
    return out


def _silhouette(alpha: Image.Image) -> Image.Image:
    mask = alpha.point(lambda v: 255 if v > 96 else 0)
    eroded = mask.filter(ImageFilter.MinFilter(3))
    return ImageChops.subtract(mask, eroded)


def _interior_edges(alpha: Image.Image) -> Image.Image:
    """Edges between different id regions, so the face keeps its lines."""
    return None


def add_contour(rgb: Image.Image, alpha: Image.Image, ids: Image.Image) -> Image.Image:
    """Paint brown contour lines on the silhouette and around face parts."""
    width, height = rgb.size
    mask = alpha.point(lambda v: 255 if v > 96 else 0)

    outline = _silhouette(mask)

    # interior: a pixel whose id differs from its right or lower neighbour
    id_px = ids.convert("RGB").load()
    interior = Image.new("L", (width, height), 0)
    interior_px = interior.load()
    for y in range(height - 1):
        for x in range(width - 1):
            here = _nearest_id(id_px[x, y])
            if here is None:
                continue
            if here != _nearest_id(id_px[x + 1, y]) or here != _nearest_id(id_px[x, y + 1]):
                interior_px[x, y] = 255

    lines = ImageChops.lighter(outline, interior)
    out = rgb.copy()
    out.paste(Image.new("RGB", rgb.size, CONTOUR_RGB), (0, 0), lines)
    return out


def contact_shadow(rgb: Image.Image, alpha: Image.Image) -> Image.Image:
    shadow = alpha.filter(ImageFilter.GaussianBlur(4)).point(lambda v: int(v * 0.34))
    pool = Image.new("RGB", rgb.size, SHADOW_RGB)
    out = rgb.copy()
    out.paste(pool, (0, 0), shadow)
    return out


def stylise(beauty_path: str, id_path: str, target_path: str, scale: int = 4) -> None:
    beauty = Image.open(beauty_path).convert("RGBA")
    ids = Image.open(id_path).convert("RGB")
    alpha = beauty.getchannel("A")

    flat = flatten(beauty, ids)
    shaded = contact_shadow(flat, alpha)
    lined = add_contour(shaded, alpha, ids)

    result = lined.convert("RGBA")
    result.putalpha(alpha.point(lambda v: 255 if v > 110 else 0))

    width, height = result.size
    small = result.resize((width // scale, height // scale), Image.Resampling.LANCZOS)
    small.putalpha(small.getchannel("A").point(lambda v: 255 if v > 80 else 0))
    small.save(target_path)


def main() -> int:
    if len(sys.argv) < 3:
        raise SystemExit(
            "usage: a87proto_stylise.py <beauty_dir> <id_dir> <target_dir> [scale]")
    beauty_dir, id_dir, target_dir = sys.argv[1], sys.argv[2], sys.argv[3]
    scale = int(sys.argv[4]) if len(sys.argv) > 4 else 4
    os.makedirs(target_dir, exist_ok=True)

    count = 0
    for name in sorted(os.listdir(beauty_dir)):
        if not name.endswith(".png"):
            continue
        stem = os.path.splitext(name)[0]
        id_file = os.path.join(id_dir, name)
        if not os.path.exists(id_file):
            continue
        stylise(os.path.join(beauty_dir, name), id_file,
                os.path.join(target_dir, f"{stem}.png"), scale)
        count += 1
    print(f"[stylise] {count} frames -> {target_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
