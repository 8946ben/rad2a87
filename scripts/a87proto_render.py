"""Render the eight facings of the A87 prototype to PNG.

    blender --background --factory-startup \
        --python scripts/a87proto_render.py -- <out_dir> [facing ...]

The camera always looks north along +Y; the model root is yawed instead.
Facing index i corresponds to world yaw 180 - 45 * i degrees, which reproduces
the retail GI frame order N, NW, W, SW, S, SE, E, NE.

Styling happens inside Blender: flat toon materials plus a Freestyle contour
pass, so a single render already looks like the project's sticker art.
"""
import os
import sys

import bpy
from mathutils import Euler

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import a87proto_model                                    # noqa: E402
from a87proto_model import build, ROOT, OUT, TMP        # noqa: E402

# The prototype is a tall, reared-up grub, so it needs more vertical room
# than the retail Brute's 134x96 canvas.
RES_X, RES_Y = 134, 128
SUPERSAMPLE = 4

FACING_LABELS = ["N", "NW", "W", "SW", "S", "SE", "E", "NE"]


def setup_render():
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_EEVEE_NEXT"
    scene.render.resolution_x = RES_X * SUPERSAMPLE
    scene.render.resolution_y = RES_Y * SUPERSAMPLE
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    scene.render.film_transparent = True
    scene.eevee.taa_render_samples = 16
    scene.view_settings.view_transform = "Standard"
    scene.view_settings.look = "None"


def render_facing(root, index, out_path):
    root.rotation_euler = Euler((0.0, 0.0, a87proto_model.facing_yaw(index)))
    bpy.context.view_layer.update()
    bpy.context.scene.render.filepath = out_path
    bpy.ops.render.render(write_still=True)


def main() -> int:
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if argv:
        out_dir = argv[0]
        if not os.path.isabs(out_dir):
            out_dir = os.path.join(ROOT, out_dir)
    else:
        out_dir = os.path.join(OUT, "a87proto")
    out_dir = os.path.abspath(out_dir)
    os.makedirs(out_dir, exist_ok=True)
    os.makedirs(TMP, exist_ok=True)
    os.environ["TMPDIR"] = TMP
    os.environ["TEMP"] = TMP

    wanted = [int(a) for a in argv[1:]] if len(argv) > 1 else list(range(8))

    root, _joints = build()
    setup_render()

    import time
    for index in wanted:
        start = time.time()
        name = f"proto_f{index}_{FACING_LABELS[index]}.png"
        path = os.path.join(out_dir, name)
        render_facing(root, index, path)
        print(f"[render] f{index} {FACING_LABELS[index]} "
              f"{time.time() - start:.2f}s -> {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
