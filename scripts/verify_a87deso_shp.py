"""Quantitative checks on mod/a87deso.shp.

    python scripts/verify_a87deso_shp.py [path]

Every assertion here is one that has broken at least once on this sprite, so
the thresholds are the shipped values rather than "looks about right":

  * 644 frames = 322 action frames + 322 empty shadow slots, matching the
    retail deso.shp the unit replaces;
  * every non-empty frame sits on the shared foot line (y + h == FOOT_LINE),
    because the assembler crops each frame to its own content;
  * no action frame is empty - a missing frame shows as an invisible unit in
    one facing only, which is easy to miss in game;
  * the horizontal centre stays within a pixel of the canvas centre, or the
    unit visibly jumps sideways when it turns.

Exit code 0 on pass, 1 with a list of failures otherwise.
"""
import os
import struct
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CANVAS_W, CANVAS_H = 126, 88
ACTION_FRAMES = 322
TOTAL_FRAMES = 644
FOOT_LINE = 50
READY_FRAME = 4


def read_index(path):
    with open(path, "rb") as fh:
        head = fh.read(8)
    _, width, height, count = struct.unpack("<4H", head)
    frames = []
    with open(path, "rb") as fh:
        fh.seek(8)
        for _ in range(count):
            raw = fh.read(24)
            x, y, w, h = struct.unpack("<4H", raw[:8])
            offset = struct.unpack("<I", raw[20:24])[0]
            frames.append((x, y, w, h, offset))
    return width, height, frames


def main() -> int:
    path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        ROOT, "mod", "a87deso.shp")
    width, height, frames = read_index(path)
    problems = []

    print(f"[verify] {path}")
    print(f"[verify] canvas {width}x{height}, {len(frames)} frames, "
          f"{os.path.getsize(path)} bytes")

    if (width, height) != (CANVAS_W, CANVAS_H):
        problems.append(f"canvas {width}x{height} != {CANVAS_W}x{CANVAS_H}")
    if len(frames) != TOTAL_FRAMES:
        problems.append(f"{len(frames)} frames != {TOTAL_FRAMES}")

    action = frames[:ACTION_FRAMES]
    shadow = frames[ACTION_FRAMES:]

    empty_action = [i for i, f in enumerate(action) if f[4] == 0]
    if empty_action:
        problems.append(f"empty action frames: {empty_action[:12]}")

    off_foot = [(i, f[1] + f[3]) for i, f in enumerate(action)
                if f[4] and f[1] + f[3] != FOOT_LINE]
    if off_foot:
        problems.append(f"{len(off_foot)} frames off the foot line: "
                        f"{off_foot[:8]}")

    shadow_content = [i for i, f in enumerate(shadow) if f[4] != 0]
    if shadow_content:
        problems.append(f"{len(shadow_content)} shadow slots carry content")

    centres = [f[0] + f[2] / 2.0 for f in action if f[4]]
    lo, hi = min(centres), max(centres)
    if hi - lo > 2.0 or abs((lo + hi) / 2 - CANVAS_W / 2) > 1.0:
        problems.append(f"horizontal centre spread {lo:.1f}..{hi:.1f}")

    widths = [f[2] for f in action if f[4]]
    heights = [f[3] for f in action if f[4]]
    ready = action[READY_FRAME]

    print(f"[verify] action frames filled {len(action) - len(empty_action)}"
          f"/{ACTION_FRAMES}, shadow slots filled "
          f"{len(shadow_content)}/{len(shadow) - len(shadow_content)}")
    print(f"[verify] content w {min(widths)}..{max(widths)}, "
          f"h {min(heights)}..{max(heights)}")
    print(f"[verify] centre {lo:.1f}..{hi:.1f} (canvas {CANVAS_W / 2})")
    print(f"[verify] ready f{READY_FRAME}: {ready[2]}x{ready[3]} "
          f"at ({ready[0]},{ready[1]})")

    if problems:
        for line in problems:
            print(f"[verify] FAIL {line}")
        return 1
    print("[verify] PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
