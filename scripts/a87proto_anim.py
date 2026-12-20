"""Animation plan for the A87 prototype.

The unit reuses the retail BruteSequence layout, so the frame budget is
fixed at 285 action frames plus 285 empty shadow frames:

    Ready           0    1 frame  x 8 facings    0..7
    Walk            8    6 frames x 8 facings    8..55
    Idle1 (S)      56   15 frames               56..70
    Idle2 (E)      71   15 frames               71..85
    Die1           86   15 frames               86..100
    Die2          101   15 frames               101..115
    FireUp        116   10 frames x 8 facings   116..195
    SecondaryFire 196   10 frames x 8 facings   196..275
    Cheer (E)     276    8 frames               276..283
    Paradrop      284    1 frame                284

A grub animates through its body: the joints ripple, the head bobs, and the
feet scuttle.  Every action below is expressed as a function of a normalised
phase, so the same code serves the facing-major blocks and the
single-direction ones.
"""
import math

# --------------------------------------------------------------------------- #
# frame layout
# --------------------------------------------------------------------------- #
# name, start, frames_per_facing, facing_stride, single_facing (or None)
ACTIONS = [
    ("ready", 0, 1, 1, None),
    ("walk", 8, 6, 6, None),
    ("idle1", 56, 15, 0, 4),        # S
    ("idle2", 71, 15, 0, 6),        # E
    ("die1", 86, 15, 0, 4),
    ("die2", 101, 15, 0, 4),
    ("fireup", 116, 10, 10, None),
    ("secfire", 196, 10, 10, None),
    ("cheer", 276, 8, 0, 6),        # E
    ("paradrop", 284, 1, 0, 4),
]

TOTAL_FRAMES = 285
SHADOW_FRAMES = 285

# The eight facings, in the order the retail SHP stores them.
FACING_COUNT = 8


def action_frames(name):
    """(start, count, stride, facing) for one action."""
    for action in ACTIONS:
        if action[0] == name:
            return action[1], action[2], action[3], action[4]
    raise KeyError(name)


# --------------------------------------------------------------------------- #
# pose primitives
#
# A pose is a dict of joint index -> (pitch, yaw, roll) in degrees, plus a
# vertical offset for the whole body and a head lift.
# --------------------------------------------------------------------------- #
def blank_pose():
    return {"joints": {}, "body_z": 0.0, "head_lift": 0.0, "squash": 1.0}


def set_joint(pose, index, pitch=0.0, yaw=0.0, roll=0.0):
    pose["joints"][index] = (pitch, yaw, roll)


def ripple(pose, amount, phase, lag=0.55, base=0.0):
    """A travelling wave down the body: the classic caterpillar crawl."""
    for index in range(1, 5):
        angle = amount * math.sin(phase - index * lag) + base
        set_joint(pose, index, pitch=angle * 0.75, yaw=angle * 0.45)


def foot_scuttle(pose, phase):
    """Feet alternate in two groups, the way a caterpillar walks."""
    for index in range(1, 5):
        angle = 0.30 * math.sin(phase - index * 0.55)
        set_joint(pose, index, pitch=pose["joints"].get(index, (0, 0, 0))[0],
                  yaw=pose["joints"].get(index, (0, 0, 0))[1],
                  roll=angle)


# --------------------------------------------------------------------------- #
# action poses
#
# Each returns a pose for a phase in 0..1 (0..1 inclusive over the action).
# --------------------------------------------------------------------------- #
def pose_ready(phase):
    pose = blank_pose()
    # a settled stance: the body arches gently, the head lifts a touch
    set_joint(pose, 0, pitch=-6.0)
    set_joint(pose, 1, pitch=8.0)
    set_joint(pose, 2, pitch=6.0)
    set_joint(pose, 3, pitch=4.0)
    set_joint(pose, 4, pitch=2.0)
    pose["head_lift"] = 0.02
    return pose


def pose_walk(phase):
    pose = blank_pose()
    cycle = phase * math.tau
    ripple(pose, 11.0, cycle)
    foot_scuttle(pose, cycle)
    set_joint(pose, 0, pitch=-7.0 + 2.5 * math.sin(cycle + 0.6))
    pose["body_z"] = 0.030 * math.sin(cycle * 2.0)
    pose["head_lift"] = 0.02 + 0.012 * math.sin(cycle + 0.6)
    return pose


def pose_idle(phase):
    """Slow breathing: the body rises and falls, the head drifts."""
    pose = blank_pose()
    cycle = phase * math.tau
    breath = math.sin(cycle)
    set_joint(pose, 0, pitch=-5.0 + 1.6 * breath)
    set_joint(pose, 1, pitch=8.0 + 1.2 * breath)
    set_joint(pose, 2, pitch=6.0 + 1.0 * breath)
    set_joint(pose, 3, pitch=4.0 + 0.8 * breath)
    set_joint(pose, 4, pitch=2.0 + 0.6 * breath)
    pose["body_z"] = 0.035 * breath
    pose["head_lift"] = 0.02 + 0.014 * breath
    return pose


def pose_die1(phase):
    """Stagger backwards, then topple flat."""
    pose = blank_pose()
    if phase < 0.30:
        # recoil: the body rears back and the head rears up
        amount = phase / 0.30
        set_joint(pose, 0, pitch=-16.0 * amount)
        set_joint(pose, 1, pitch=16.0 * amount)
        set_joint(pose, 2, pitch=12.0 * amount)
        set_joint(pose, 3, pitch=8.0 * amount)
        set_joint(pose, 4, pitch=5.0 * amount)
        pose["head_lift"] = 0.06 * amount
    else:
        # topple: everything rotates onto its back
        amount = (phase - 0.30) / 0.70
        fall = amount * amount
        set_joint(pose, 0, pitch=-16.0 - 74.0 * fall)
        set_joint(pose, 1, pitch=16.0 - 40.0 * fall)
        set_joint(pose, 2, pitch=12.0 - 26.0 * fall)
        set_joint(pose, 3, pitch=8.0 - 16.0 * fall)
        set_joint(pose, 4, pitch=5.0 - 10.0 * fall)
        pose["body_z"] = -0.30 * fall
        pose["squash"] = 1.0 - 0.22 * fall
    return pose


def pose_die2(phase):
    """Stiffen, arch backwards, then fall."""
    pose = blank_pose()
    if phase < 0.25:
        amount = phase / 0.25
        set_joint(pose, 0, pitch=-4.0 * amount)
        set_joint(pose, 1, pitch=4.0 * amount)
        set_joint(pose, 2, pitch=3.0 * amount)
        pose["body_z"] = 0.03 * amount
        pose["squash"] = 1.0 + 0.05 * amount
    else:
        amount = (phase - 0.25) / 0.75
        fall = amount * amount
        set_joint(pose, 0, pitch=-4.0 - 86.0 * fall)
        set_joint(pose, 1, pitch=4.0 - 36.0 * fall)
        set_joint(pose, 2, pitch=3.0 - 22.0 * fall)
        set_joint(pose, 3, pitch=2.0 - 14.0 * fall)
        set_joint(pose, 4, pitch=1.0 - 9.0 * fall)
        pose["body_z"] = 0.03 - 0.33 * fall
        pose["squash"] = 1.05 - 0.27 * fall
    return pose


def pose_fireup(phase):
    """The primary attack: a forward lunge with a head snap."""
    pose = blank_pose()
    cycle = phase * math.tau
    if phase < 0.45:
        # wind up: the body coils back
        amount = phase / 0.45
        set_joint(pose, 0, pitch=-14.0 * amount)
        set_joint(pose, 1, pitch=-6.0 * amount)
        set_joint(pose, 2, pitch=-4.0 * amount)
        pose["body_z"] = -0.05 * amount
        pose["head_lift"] = 0.05 * amount
    elif phase < 0.68:
        # strike: the head drives forward
        amount = (phase - 0.45) / 0.23
        set_joint(pose, 0, pitch=-14.0 + 44.0 * amount)
        set_joint(pose, 1, pitch=-6.0 + 22.0 * amount)
        set_joint(pose, 2, pitch=-4.0 + 12.0 * amount)
        set_joint(pose, 3, pitch=2.0 * amount)
        set_joint(pose, 4, pitch=1.0 * amount)
        pose["body_z"] = -0.05 + 0.10 * amount
        pose["head_lift"] = 0.05 - 0.03 * amount
    else:
        # recover
        amount = (phase - 0.68) / 0.32
        set_joint(pose, 0, pitch=30.0 * (1.0 - amount))
        set_joint(pose, 1, pitch=16.0 * (1.0 - amount))
        set_joint(pose, 2, pitch=8.0 * (1.0 - amount))
        set_joint(pose, 3, pitch=2.0 * (1.0 - amount))
        pose["body_z"] = 0.05 * (1.0 - amount)
        pose["head_lift"] = 0.02 * (1.0 - amount)
    return pose


def pose_secfire(phase):
    """The secondary attack: the whole body slams down and forward."""
    pose = blank_pose()
    if phase < 0.50:
        # rear back, gathering mass
        amount = phase / 0.50
        set_joint(pose, 0, pitch=-22.0 * amount)
        set_joint(pose, 1, pitch=-12.0 * amount)
        set_joint(pose, 2, pitch=-8.0 * amount)
        set_joint(pose, 3, pitch=-5.0 * amount)
        set_joint(pose, 4, pitch=-3.0 * amount)
        pose["body_z"] = 0.10 * amount
        pose["squash"] = 1.0 + 0.08 * amount
    else:
        # slam
        amount = (phase - 0.50) / 0.50
        impact = math.sin(amount * math.pi)
        set_joint(pose, 0, pitch=-22.0 + 40.0 * impact)
        set_joint(pose, 1, pitch=-12.0 + 26.0 * impact)
        set_joint(pose, 2, pitch=-8.0 + 16.0 * impact)
        set_joint(pose, 3, pitch=-5.0 + 10.0 * impact)
        set_joint(pose, 4, pitch=-3.0 + 6.0 * impact)
        pose["body_z"] = 0.10 - 0.22 * impact
        pose["squash"] = 1.08 - 0.16 * impact
    return pose


def pose_cheer(phase):
    """Celebration: the front of the body rears up and waves."""
    pose = blank_pose()
    cycle = phase * math.tau
    wave = math.sin(cycle)
    set_joint(pose, 0, pitch=-26.0 + 3.0 * wave)
    set_joint(pose, 1, pitch=14.0 + 4.0 * wave)
    set_joint(pose, 2, pitch=10.0 + 3.0 * wave)
    set_joint(pose, 3, pitch=7.0 + 2.0 * wave)
    set_joint(pose, 4, pitch=4.0 + 1.5 * wave)
    pose["body_z"] = 0.09 + 0.03 * wave
    pose["head_lift"] = 0.07 + 0.02 * wave
    return pose


def pose_paradrop(phase):
    """Landing pose: legs splayed, body compressed."""
    pose = blank_pose()
    set_joint(pose, 0, pitch=-12.0)
    set_joint(pose, 1, pitch=16.0)
    set_joint(pose, 2, pitch=12.0)
    set_joint(pose, 3, pitch=8.0)
    set_joint(pose, 4, pitch=5.0)
    pose["body_z"] = -0.06
    pose["squash"] = 0.90
    return pose


POSE_FUNCTIONS = {
    "ready": pose_ready,
    "walk": pose_walk,
    "idle1": pose_idle,
    "idle2": pose_idle,
    "die1": pose_die1,
    "die2": pose_die2,
    "fireup": pose_fireup,
    "secfire": pose_secfire,
    "cheer": pose_cheer,
    "paradrop": pose_paradrop,
}


def pose_for(action: str, frame_in_action: int, frames_in_action: int):
    """Pose for one frame of an action."""
    if frames_in_action <= 1:
        phase = 0.0
    else:
        phase = frame_in_action / (frames_in_action - 1)
    return POSE_FUNCTIONS[action](phase)
