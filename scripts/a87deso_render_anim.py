"""Render the full 322-frame A87 caster animation.

    blender --background --factory-startup \
        --python scripts/a87deso_render_anim.py -- <out_dir> [frame ...]

Frames land in the retail DesoSequence layout (scripts/a87deso_anim.py), so the
unit can reuse [DesoSequence] unchanged:

    Ready 0..7, Walk 8..55, Idle1 56..70, Idle2 71..85, Crawl 86..133,
    Die1 134..148, Die2 149..163, FireUp 164..211, FireProne 212..259,
    Down 260..275, Up 276..291, DeployedFire 292..298, Deploy 299..313,
    padding 314..321

Each frame is written as PNG plus a JSON sidecar that
scripts/a87deso_to_shp.py uses to assemble the SHP.

Note that the assembler crops every frame to its own content and drops that
crop on a shared foot line, so vertical translation is normalised away - see
the header of scripts/a87deso_anim.py.
"""
import json
import math
import os
import sys
import time

import bpy
from mathutils import Euler

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import a87deso_anim                                     # noqa: E402
import a87deso_model                                    # noqa: E402
import a87proto_model                                   # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "tools", "blender_out")
TMP = os.path.join(ROOT, "tools", "blender_tmp")

# 1024 gives a ~660 px tall figure, so the 34 px sprite is a 1:19 downscale.
# The caster is a thin figure in a square frame; at 640 the sprite would be a
# 1:12 downscale and the contour would come out too heavy.
RES = 1024

FACING_LABELS = ["N", "NW", "W", "SW", "S", "SE", "E", "NE"]


def setup_render():
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_EEVEE_NEXT"
    scene.render.resolution_x = RES
    scene.render.resolution_y = RES
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    scene.render.film_transparent = True
    scene.eevee.taa_render_samples = 16
    scene.view_settings.view_transform = "Standard"
    scene.view_settings.look = "None"
    # flat sticker shading: every material is emission, so the rendered pixel
    # equals the palette entry (see a87deso_model.srgb)
    a87proto_model.flatten_to_emission()
    scene.world.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.0


def apply_pose(root, joints, pose, facing):
    """Write a pose onto the joint chain and orient the root."""
    yaw = a87deso_model.facing_yaw(facing)
    root.rotation_euler = Euler((math.radians(pose.get("fall_x", 0.0)),
                                 math.radians(pose.get("fall_y", 0.0)), yaw))
    # the 0.64 squash is the RA2 "drawn squat" from the model; pose squash is
    # applied on top of it, never instead of it
    root.scale = (1.0, 1.0, a87deso_model.SQUASH * pose.get("squash", 1.0))
    leg_scale = pose.get("leg_scale", 1.0)
    drop = pose.get("torso_drop", 0.0)
    for index, joint in enumerate(joints):
        pitch, yaw_j, roll = pose["joints"].get(index, (0.0, 0.0, 0.0))
        joint.rotation_euler = Euler((math.radians(pitch), math.radians(roll),
                                      math.radians(yaw_j)))
        if index == a87deso_anim.TORSO:
            # squatting shortens the legs and lowers the waist by the same
            # distance, so the feet stay planted (see a87deso_anim)
            joint.location = (0.0, 0.0, a87deso_model.WAIST_Z - drop)
        elif index in (a87deso_anim.LEG_L, a87deso_anim.LEG_R):
            joint.scale = (1.0, 1.0, leg_scale)


def build_frame_plan():
    """[(index, action, facing, frame_in_action, frames_in_action), ...]"""
    plan = []
    for action, start, count, stride, single in a87deso_anim.ACTIONS:
        if stride == 0:
            facing = single if single is not None else 4
            for frame in range(count):
                plan.append((start + frame, action, facing, frame, count))
        else:
            for facing in range(a87deso_anim.FACING_COUNT):
                for frame in range(count):
                    plan.append((start + facing * stride + frame, action,
                                 facing, frame, count))
    plan.sort(key=lambda item: item[0])
    return plan


def check_layout(plan):
    indices = [item[0] for item in plan]
    if len(indices) != a87deso_anim.TOTAL_FRAMES:
        raise SystemExit(f"[plan] {len(indices)} frames, expected "
                         f"{a87deso_anim.TOTAL_FRAMES}")
    if indices != list(range(a87deso_anim.TOTAL_FRAMES)):
        missing = sorted(set(range(a87deso_anim.TOTAL_FRAMES)) - set(indices))
        dupes = [i for i in set(indices) if indices.count(i) > 1]
        raise SystemExit(f"[plan] layout broken: missing={missing[:12]} "
                         f"dupes={dupes[:12]}")
    for name, wanted in a87deso_anim.DERIVED.items():
        for index in wanted:
            if index not in indices:
                raise SystemExit(f"[plan] {name} frame {index} does not exist")


def main() -> int:
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    out_dir = argv[0] if argv else os.path.join(OUT, "a87deso_anim")
    if not os.path.isabs(out_dir):
        out_dir = os.path.join(ROOT, out_dir)
    out_dir = os.path.abspath(out_dir)
    os.makedirs(out_dir, exist_ok=True)
    os.makedirs(TMP, exist_ok=True)
    os.environ["TMPDIR"] = TMP
    os.environ["TEMP"] = TMP

    root, joints = a87deso_model.build()
    setup_render()

    plan = build_frame_plan()
    check_layout(plan)
    print(f"[plan] {len(plan)} frames, index range {plan[0][0]}..{plan[-1][0]}")
    if len(argv) > 1:
        keep = {int(a) for a in argv[1:]}
        plan = [item for item in plan if item[0] in keep]
        print(f"[plan] limited to {len(plan)} frames: "
              f"{[item[0] for item in plan]}")

    manifest = []
    start_time = time.time()
    for done, (index, action, facing, frame, count) in enumerate(plan, 1):
        pose = a87deso_anim.pose_for(action, frame, count)
        apply_pose(root, joints, pose, facing)
        bpy.context.view_layer.update()

        name = f"frame_{index:03d}.png"
        bpy.context.scene.render.filepath = os.path.join(out_dir, name)
        bpy.ops.render.render(write_still=True)
        manifest.append({
            "index": index, "action": action, "facing": facing,
            "frame_in_action": frame, "frames_in_action": count,
            "file": name,
        })

        if done % 20 == 0 or done == len(plan):
            elapsed = time.time() - start_time
            rate = elapsed / done
            print(f"[anim] {done}/{len(plan)} idx={index:3d} "
                  f"{action:12s} {FACING_LABELS[facing]} {frame}/{count} "
                  f"elapsed={elapsed:.0f}s eta={rate * (len(plan) - done):.0f}s")

    with open(os.path.join(out_dir, "manifest.json"), "w",
              encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=1)
    print(f"[anim] done {len(manifest)} frames in "
          f"{time.time() - start_time:.0f}s -> {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
