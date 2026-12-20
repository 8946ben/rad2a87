"""Render the full 285-frame A87 prototype animation.

    blender --background --factory-startup \
        --python scripts/a87proto_render_anim.py -- <out_dir>

Frames land in the retail BruteSequence layout (see scripts/a87proto_anim.py),
so the unit can reuse that action table unchanged:

    Ready 0..7, Walk 8..55, Idle1 56..70, Idle2 71..85, Die1 86..100,
    Die2 101..115, FireUp 116..195, SecondaryFire 196..275,
    Cheer 276..283, Paradrop 284

Each frame is written as PNG plus a JSON sidecar describing the action it
belongs to, which scripts/a87proto_to_shp.py uses to assemble the SHP.
"""
import json
import math
import os
import sys
import time

import bpy
from mathutils import Euler

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import a87proto_anim                                    # noqa: E402
import a87proto_model                                    # noqa: E402
from a87proto_model import ROOT, OUT, TMP                # noqa: E402

# The prototype is a tall, reared-up grub, so it needs more vertical room
# than the retail Brute's 134x96 canvas.  Frames are rendered large and
# cropped to a common bounding box afterwards, so the working resolution
# has to hold the most extreme pose of the whole animation.
RES_X, RES_Y = 160, 160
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


def apply_pose(root, joints, pose):
    """Write a pose onto the joint chain."""
    root.location = (0.0, 0.0, pose.get("body_z", 0.0))
    root.scale = (1.0, 1.0, pose.get("squash", 1.0))
    for index, joint in enumerate(joints):
        pitch, yaw, roll = pose["joints"].get(index, (0.0, 0.0, 0.0))
        joint.rotation_euler = Euler((math.radians(pitch), math.radians(roll),
                                      math.radians(yaw)))
        if index == 0:
            joint.location = (0.0, 0.0, pose.get("head_lift", 0.0))


def build_frame_plan():
    """[(index, action, facing, frame_in_action, frames_in_action), ...]"""
    plan = []
    for action, start, count, stride, single in a87proto_anim.ACTIONS:
        if stride == 0:
            facing = single if single is not None else 4
            for frame in range(count):
                plan.append((start + frame, action, facing, frame, count))
        else:
            for facing in range(a87proto_anim.FACING_COUNT):
                for frame in range(count):
                    index = start + facing * stride + frame
                    plan.append((index, action, facing, frame, count))
    plan.sort(key=lambda item: item[0])
    return plan


def main() -> int:
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if argv:
        out_dir = argv[0]
        if not os.path.isabs(out_dir):
            out_dir = os.path.join(ROOT, out_dir)
    else:
        out_dir = os.path.join(OUT, "a87proto_anim")
    out_dir = os.path.abspath(out_dir)
    os.makedirs(out_dir, exist_ok=True)
    os.makedirs(TMP, exist_ok=True)
    os.environ["TMPDIR"] = TMP
    os.environ["TEMP"] = TMP

    root, joints = build_anim_model()
    setup_render()

    plan = build_frame_plan()
    print(f"[plan] {len(plan)} frames, index range "
          f"{plan[0][0]}..{plan[-1][0]}")
    if len(argv) > 1:
        keep = {int(a) for a in argv[1:]}
        plan = [item for item in plan if item[0] in keep]
        print(f"[plan] limited to {len(plan)} frames")

    manifest = []
    start_time = time.time()
    for index, action, facing, frame, count in plan:
        pose = a87proto_anim.pose_for(action, frame, count)
        root.rotation_euler = Euler((0.0, 0.0,
                                      a87proto_model.facing_yaw(facing)))
        apply_pose(root, joints, pose)
        bpy.context.view_layer.update()

        name = f"frame_{index:03d}.png"
        bpy.context.scene.render.filepath = os.path.join(out_dir, name)
        bpy.ops.render.render(write_still=True)
        manifest.append({
            "index": index, "action": action, "facing": facing,
            "frame_in_action": frame, "frames_in_action": count,
            "file": name,
        })

        if index % 20 == 0 or index == plan[-1][0]:
            elapsed = time.time() - start_time
            done = manifest.index(
                next(m for m in manifest if m["index"] == index)) + 1
            rate = elapsed / max(1, done)
            print(f"[anim] {index:3d}/{plan[-1][0]} "
                  f"{action:8s} f{facing} {frame}/{count} "
                  f"elapsed={elapsed:.0f}s eta={rate * (len(plan) - done):.0f}s")

    with open(os.path.join(out_dir, "manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=1)
    print(f"[anim] done {len(manifest)} frames in "
          f"{time.time() - start_time:.0f}s -> {out_dir}")
    return 0


def build_anim_model():
    root, joints = a87proto_model.build()
    # flat sticker shading: the palette has to reach the SHP unlit, see
    # a87proto_model.flatten_to_emission
    a87proto_model.flatten_to_emission()
    return root, joints


if __name__ == "__main__":
    raise SystemExit(main())
