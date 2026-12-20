"""Animation plan for the A87 caster.

The unit replaces the retail Desolator, so it has to fill that unit's
DesoSequence exactly - 314 frames are referenced by the action table and the
retail SHP carries 322, so the last eight are padding:

    Ready          0    1 frame  x 8 facings      0..7
    Walk           8    6 frames x 8 facings      8..55
    Idle1 (S)     56   15 frames                 56..70
    Idle2 (E)     71   15 frames                 71..85
    Prone         86    1 frame  x 8 facings     86, 92, ... 128
    Crawl         86    6 frames x 8 facings     86..133
    Die1         134   15 frames                134..148
    Die2         149   15 frames                149..163
    FireUp       164    6 frames x 8 facings    164..211
    FireProne    212    6 frames x 8 facings    212..259
    Down         260    2 frames x 8 facings    260..275
    Up           276    2 frames x 8 facings    276..291
    DeployedFire 292    7 frames                292..298
    Deployed     298    1 frame                 298
    Deploy       299   15 frames                299..313
    (padding)    314    8 frames                314..321

Prone and Deployed are not separate drawings: the engine addresses the first
frame of each crawl facing, and frame 298, which is also the last
DeployedFire frame.  They are listed here only so the layout test can check
that those indices exist.

Caster anatomy: joints are 0 torso, 1 head, 2 arm left, 3 arm right, 4 leg
left, 5 leg right.  The legs hang off the torso, so a torso lean has to be
cancelled at the legs or the feet swing off the ground.

Three rules this file exists to encode, each learned from a broken pass on
2026-11-01:

  * **Arms must never rotate toward the camera.**  The camera sits on -Y and
    looks down at ~27 degrees.  Swinging an arm about X towards -Y points it
    at the lens, where a cream capsule with a dark Freestyle contour becomes
    a brown disc a few pixels wide.  Arms are raised sideways (rotation about
    Y, `arm_side`) which keeps them in the picture plane at every facing.

  * **A squat is shorter legs plus a lower waist, not a squashed figure.**
    Scaling the root on Z compresses the head and the hat as well, and the
    deployed caster came out as a pink mushroom.  Shortening the leg joints
    and dropping the torso by the same amount keeps the head the right shape
    and keeps the feet on the ground.

  * **Nothing may translate vertically on its own.**  The SHP assembler crops
    every frame to its own content and drops the crop onto the shared foot
    line, so a pose that only lifts the body is normalised away.  The walk
    bounce comes from the leg swing; the die collapse comes from rotating
    about Y, which lays the body across the view instead of into the lens.
"""
import math

# --------------------------------------------------------------------------- #
# frame layout - matched to [DesoSequence]
# --------------------------------------------------------------------------- #
# name, start, frames_per_facing, facing_stride, single_facing (or None)
ACTIONS = [
    ("ready", 0, 1, 1, None),
    ("walk", 8, 6, 6, None),
    ("idle1", 56, 15, 0, 4),            # S
    ("idle2", 71, 15, 0, 6),            # E
    ("crawl", 86, 6, 6, None),
    ("die1", 134, 15, 0, 4),
    ("die2", 149, 15, 0, 4),
    ("fireup", 164, 6, 6, None),
    ("fireprone", 212, 6, 6, None),
    ("down", 260, 2, 2, None),
    ("up", 276, 2, 2, None),
    ("deployedfire", 292, 7, 0, 4),
    ("deploy", 299, 15, 0, 4),
    ("pad", 314, 1, 1, None),
]

TOTAL_FRAMES = 322
SHADOW_FRAMES = 322
FACING_COUNT = 8

# indices the engine reaches into but which are not their own render block
DERIVED = {"prone": [86 + 6 * i for i in range(8)], "deployed": [298]}

TORSO, HEAD, ARM_L, ARM_R, LEG_L, LEG_R = range(6)

# hip height above the feet, used to keep the feet planted when the legs are
# shortened for a squat
LEG_LENGTH = 0.60


def action_frames(name):
    for action in ACTIONS:
        if action[0] == name:
            return action[1], action[2], action[3], action[4]
    raise KeyError(name)


# --------------------------------------------------------------------------- #
# pose primitives
# --------------------------------------------------------------------------- #
def blank_pose():
    return {"joints": {}, "torso_drop": 0.0, "squash": 1.0,
            "fall_x": 0.0, "fall_y": 0.0, "leg_scale": 1.0}


def limbs(pose, *, torso_pitch=0.0, torso_yaw=0.0, head_pitch=0.0,
          arm_swing=0.0, arm_side=6.0, arm_forward=0.0,
          leg_swing=0.0, leg_spread=0.0, leg_scale=1.0):
    """Set the whole body from a handful of readable knobs.

    `arm_side` raises both arms outward, away from the body, in the picture
    plane.  `arm_forward` tips them forward about X and is kept small on
    purpose - past about 40 degrees the arm points at the camera.
    `leg_scale` shortens the legs; the torso is dropped by the same distance
    so the feet stay on the ground.
    """
    pose["joints"][TORSO] = (torso_pitch, torso_yaw, 0.0)
    pose["joints"][HEAD] = (head_pitch - torso_pitch * 0.5, 0.0, 0.0)
    pose["joints"][ARM_L] = (arm_swing + arm_forward, 0.0, -arm_side)
    pose["joints"][ARM_R] = (-arm_swing + arm_forward, 0.0, arm_side)
    pose["joints"][LEG_L] = (-torso_pitch + leg_swing, 0.0, leg_spread)
    pose["joints"][LEG_R] = (-torso_pitch - leg_swing, 0.0, -leg_spread)
    pose["leg_scale"] = leg_scale
    pose["torso_drop"] = (1.0 - leg_scale) * LEG_LENGTH


# --------------------------------------------------------------------------- #
# action poses - phase is 0..1 across the action
# --------------------------------------------------------------------------- #
def pose_ready(phase):
    pose = blank_pose()
    limbs(pose, torso_pitch=2.0, head_pitch=-1.0)
    return pose


def pose_walk(phase):
    pose = blank_pose()
    cycle = phase * math.tau
    swing = 21.0 * math.sin(cycle)
    limbs(pose, torso_pitch=3.0,
          head_pitch=-1.5 + 1.5 * math.sin(cycle * 2.0),
          arm_swing=-swing * 0.40,
          arm_side=7.0,
          leg_swing=swing,
          leg_spread=1.5)
    return pose


def pose_idle(phase):
    pose = blank_pose()
    breath = math.sin(phase * math.tau)
    limbs(pose, torso_pitch=2.0 + 0.8 * breath,
          head_pitch=-1.5 + 1.2 * breath,
          arm_swing=1.5 * breath, arm_side=6.0)
    pose["squash"] = 1.0 + 0.006 * breath
    return pose


def pose_crawl(phase):
    """Low and hunched.  The engine only shows this if the unit is forced
    prone, which the caster never does in normal play, so the pose is a deep
    crouch rather than a real crawl - a four-limb crawl would need knees the
    model does not have."""
    pose = blank_pose()
    cycle = phase * math.tau
    limbs(pose, torso_pitch=22.0,
          head_pitch=-14.0,
          arm_side=15.0,
          arm_swing=10.0 * math.sin(cycle),
          leg_swing=8.0 * math.sin(cycle),
          leg_scale=0.52)
    return pose


def pose_die(phase, first):
    """Two-stage collapse: buckle at the knees, then fold over.

    An earlier version rotated the whole body about Y until it lay
    horizontally.  The rig has no spine, so the skirt, the torso and the head
    all swung on one pivot and the last frames came apart into a pink
    triangle with the legs pointing up.  Collapsing downward keeps the mass
    together: the legs shorten, the waist drops, the torso folds forward and
    the whole thing tips only about 30 degrees.  At sprite scale that reads
    as "went down", which is all a 34 px death frame has to say.
    """
    pose = blank_pose()
    if first:
        t = phase
        legs = 1.0 - 0.42 * t
        fold = 22.0 * t
        tilt = 14.0 * t
        head = -18.0 * t
    else:
        t = phase
        legs = 0.58 - 0.24 * t
        fold = 22.0 + 14.0 * t
        tilt = 14.0 + 16.0 * t
        head = -18.0 - 10.0 * t
    pose["fall_y"] = tilt
    limbs(pose, torso_pitch=fold, head_pitch=head,
          arm_side=6.0 + 20.0 * phase, leg_scale=legs)
    pose["squash"] = 1.0 - 0.05 * t
    return pose


def pose_fireup(phase):
    """Raise both arms outward and upward - the caster is broadcasting, not
    shooting, and an arm held in the picture plane survives the downscale."""
    pose = blank_pose()
    thrust = math.sin(min(1.0, phase * 1.25) * math.pi)
    limbs(pose, torso_pitch=-9.0 * thrust, head_pitch=7.0 * thrust,
          arm_side=6.0 + 30.0 * thrust, arm_forward=-18.0 * thrust,
          leg_scale=1.0 - 0.14 * thrust, leg_spread=4.0 * thrust)
    return pose


def pose_fireprone(phase):
    pose = pose_crawl(0.0)
    thrust = math.sin(min(1.0, phase * 1.25) * math.pi)
    pose["joints"][ARM_L] = (0.0, 0.0, -(15.0 + 16.0 * thrust))
    pose["joints"][ARM_R] = (0.0, 0.0, 15.0 + 16.0 * thrust)
    return pose


def pose_deploy(phase):
    """Sink into the deployed stance: legs shorten, waist drops, arms lift a
    little so the silhouette changes on the frame the deploy starts."""
    pose = blank_pose()
    sink = phase ** 0.7
    limbs(pose, torso_pitch=5.0 * sink, head_pitch=-2.0 * sink,
          arm_side=6.0 + 14.0 * sink, leg_spread=7.0 * sink,
          leg_scale=1.0 - 0.46 * sink)
    return pose


def pose_deployed(phase, firing):
    pose = blank_pose()
    limbs(pose, torso_pitch=6.0, head_pitch=-3.0,
          arm_side=24.0 if firing else 16.0, leg_spread=8.0,
          leg_scale=0.54)
    return pose


def pose_transition(phase, going_down):
    pose = blank_pose()
    limbs(pose, torso_pitch=4.0, arm_side=6.0 + 8.0, leg_spread=5.0,
          leg_scale=0.80)
    return pose


def pose_pad(phase):
    return pose_ready(0.0)


# --------------------------------------------------------------------------- #
def pose_for(action, frame, count):
    """Pose for one frame of one action."""
    if count <= 0:
        count = 1
    if action in ("ready", "pad"):
        return pose_ready(0.0)
    if action == "walk":
        return pose_walk(frame / count)
    if action in ("idle1", "idle2"):
        return pose_idle(frame / max(1, count - 1))
    if action == "crawl":
        return pose_crawl(frame / count)
    if action == "die1":
        return pose_die(frame / max(1, count - 1), True)
    if action == "die2":
        return pose_die(frame / max(1, count - 1), False)
    if action == "fireup":
        return pose_fireup(frame / max(1, count - 1))
    if action == "fireprone":
        return pose_fireprone(frame / max(1, count - 1))
    if action == "deploy":
        return pose_deploy(frame / max(1, count - 1))
    if action == "deployedfire":
        return pose_deployed(frame / max(1, count - 1), firing=True)
    if action == "down":
        return pose_transition(frame / max(1, count - 1), True)
    if action == "up":
        return pose_transition(frame / max(1, count - 1), False)
    raise KeyError(action)
