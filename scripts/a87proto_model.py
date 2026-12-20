"""Procedural model of the A87 Prototype: a giant white grub.

Run inside Blender:
    blender --background --factory-startup --python scripts/a87proto_model.py

Design constraints (project memory, player 2026-09-24 / 2026-10-31):

  * The A87 character body must NOT be mecha-ised or humanised.  The
    prototype is therefore a plain biological grub, scaled up: a fat white
    segmented larva with the meme's face.  Any "heavy" read comes from mass
    and from a darker carapace over the back, which is shell, not machinery.
  * Shape DNA: fat segmented body, head segment about half the length,
    four tapering segments behind it, eight pairs of short pink feet.
  * Face: big round eyes (cream sclera, small brown pupil set high),
    two club-shaped antennae with ball tips, one long and one short,
    symmetric oval blush, wide mouth with dark red interior, square white
    teeth and a red tongue.
  * Palette: milk white with a faint pink wash, carapace neutral grey,
    energy lines cyan.

Facing convention (measured from the retail GI art): the eight SHP facings
are laid out N, NW, W, SW, S, SE, E, NE, so facing index i needs a model
yaw of 180 - 45 * i degrees when the camera looks north along +Y.

The body is built as a chain: every segment is parented to the one in front
of it, so a wave animation is a per-joint rotation rather than a rebuild.
"""
import math
import os

import bpy
from mathutils import Vector

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "tools", "blender_out")
TMP = os.path.join(ROOT, "tools", "blender_tmp")

# --------------------------------------------------------------------------- #
# palette - flat sticker colours taken from images/a87/a87_02_三视图.png
# --------------------------------------------------------------------------- #
BODY_RGB = (0.972, 0.960, 0.941)
BODY_PINK_RGB = (0.976, 0.839, 0.863)
EYE_WHITE_RGB = (0.980, 0.965, 0.937)
PUPIL_RGB = (0.235, 0.145, 0.105)
BLUSH_RGB = (0.965, 0.698, 0.706)
MOUTH_RGB = (0.588, 0.173, 0.173)
TOOTH_RGB = (1.000, 0.992, 0.965)
TONGUE_RGB = (0.839, 0.361, 0.376)
SHELL_RGB = (0.376, 0.392, 0.439)
SHELL_HI_RGB = (0.451, 0.471, 0.522)
FOOT_RGB = (0.980, 0.808, 0.824)
ENERGY_RGB = (0.376, 0.886, 0.871)
ANTENNA_RGB = (0.306, 0.243, 0.235)

CONTOUR_RGB = (0.361, 0.243, 0.227)      # brown contour of the style sheet

# --------------------------------------------------------------------------- #
# body plan
#
# The grub rears up: the head is lifted and turned toward the camera so the
# face reads in the isometric view, and the body trails back and down to
# the ground.  Each entry is (name, rest position, radius, z squash).
# --------------------------------------------------------------------------- #
SEGMENTS = [
    # The grub rears up like a cobra: the head is lifted high at the front and
    # the body trails back and down to the ground.  The opposite arrangement
    # (head low, body arching up behind it) hides the whole torso behind the
    # skull in the isometric view - measured on the 2026-10-31 render, where
    # only 12% of the body pixels stayed visible.
    #
    # Each entry is (name, rest position, radius, z squash, width factor).
    # The width factor widens the segment across X only: "fat white grub"
    # lives in that ratio, and a round cross-section reads as a thin banana.
    ("head", (0.00, -0.34, 1.10), 0.62, 0.96, 1.22),
    ("body1", (0.00, -0.05, 0.76), 0.64, 0.94, 1.30),
    ("body2", (0.00, 0.26, 0.56), 0.55, 0.90, 1.28),
    ("body3", (0.00, 0.52, 0.44), 0.44, 0.88, 1.20),
    ("body4", (0.00, 0.74, 0.34), 0.32, 0.86, 1.14),
]
HEAD_POS = Vector(SEGMENTS[0][1])
HEAD_R = SEGMENTS[0][2]


def facing_yaw(index: int) -> float:
    """Model yaw for SHP facing index (retail order N, NW, W, SW, S, SE, E, NE).

    The sign is +, not -.  The model faces -Y and the camera sits on the -Y
    side, so yaw 0 is S and yaw 180 is N either way - which is exactly why the
    subtraction survived every review: N and S are the two facings a sign
    error cannot show.  Every other facing came out mirrored, and W/E came out
    180 degrees off, so the unit walked backwards left and right
    (player 2026-11-01).

    Checked against the camera basis: right = (0.922, -0.387, 0),
    up = (0.202, 0.480, 0.853).  For yaw t the face vector is
    (sin t, -cos t, 0) and it projects to screen +X at t = 90, so the +45
    sequence puts that on the E index.
    """
    return math.radians(180.0 + 45.0 * index)


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def reset_scene():
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    for block in (bpy.data.meshes, bpy.data.materials, bpy.data.lights,
                  bpy.data.cameras):
        for item in list(block):
            if item.users == 0:
                block.remove(item)


def flat_material(name, rgb, gradient=None):
    """A toon material: flat base colour, optional vertical gradient.

    `gradient` is the colour the surface fades towards at the bottom of the
    body, which reproduces the style sheet's white-to-faint-pink belly.  A
    soft ramp keeps it flat rather than a smooth photographic gradient.

    The shader is a Diffuse node with a tiny roughness-free look rather than
    an Emission: emission materials in EEVEE do not write depth, so a bright
    core would shine straight through the head and land on the face.
    """
    mat = bpy.data.materials.get(name)
    if mat:
        return mat
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    # keep the viewport/preview colour in sync: downstream tools that flatten
    # the shader to emission read diffuse_color, and the default 0.8 grey
    # silently turns every face part into a pale blob.
    mat.diffuse_color = (*rgb, 1.0)
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    nodes.clear()

    output = nodes.new("ShaderNodeOutputMaterial")
    diffuse = nodes.new("ShaderNodeBsdfDiffuse")
    diffuse.inputs["Roughness"].default_value = 0.0

    if gradient is None:
        diffuse.inputs["Color"].default_value = (*rgb, 1.0)
    else:
        # object-space height drives a two-stop ramp between the two colours
        coordinate = nodes.new("ShaderNodeTexCoord")
        separate = nodes.new("ShaderNodeSeparateXYZ")
        mapping = nodes.new("ShaderNodeMapRange")
        mapping.inputs["From Min"].default_value = 0.25
        mapping.inputs["From Max"].default_value = 1.05
        mapping.inputs["To Min"].default_value = 0.0
        mapping.inputs["To Max"].default_value = 1.0
        ramp = nodes.new("ShaderNodeValToRGB")
        ramp.color_ramp.elements[0].position = 0.0
        ramp.color_ramp.elements[0].color = (*rgb, 1.0)
        ramp.color_ramp.elements[1].position = 1.0
        ramp.color_ramp.elements[1].color = (*gradient, 1.0)
        links.new(coordinate.outputs["Object"], separate.inputs["Vector"])
        links.new(separate.outputs["Z"], mapping.inputs["Value"])
        links.new(mapping.outputs["Result"], ramp.inputs["Fac"])
        links.new(ramp.outputs["Color"], diffuse.inputs["Color"])

    links.new(diffuse.outputs["BSDF"], output.inputs["Surface"])
    return mat


def segment_material(name, cut, radius):
    """White belly, faint pink wash low down, grey carapace above `cut`.

    Both boundaries are cut in the shader from object-space Z rather than by
    assigning materials to polygons: a polygon-index split follows the UV
    sphere's quads and produces visible stair-stepping at 40 px sprite scale.
    """
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()

    out = nt.nodes.new("ShaderNodeOutputMaterial")
    diffuse = nt.nodes.new("ShaderNodeBsdfDiffuse")
    diffuse.inputs["Roughness"].default_value = 0.0

    coord = nt.nodes.new("ShaderNodeTexCoord")
    separate = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(coord.outputs["Object"], separate.inputs["Vector"])

    # white above, pink towards the belly
    belly = nt.nodes.new("ShaderNodeMapRange")
    belly.inputs["From Min"].default_value = -radius
    belly.inputs["From Max"].default_value = radius * 0.55
    belly_ramp = nt.nodes.new("ShaderNodeValToRGB")
    belly_ramp.color_ramp.elements[0].color = (*BODY_PINK_RGB, 1.0)
    belly_ramp.color_ramp.elements[1].color = (*BODY_RGB, 1.0)
    nt.links.new(separate.outputs["Z"], belly.inputs["Value"])
    nt.links.new(belly.outputs["Result"], belly_ramp.inputs["Fac"])

    # narrow anti-aliased band between white and grey
    crown = nt.nodes.new("ShaderNodeMapRange")
    soft = max(0.004, radius * 0.05)
    crown.inputs["From Min"].default_value = cut - soft
    crown.inputs["From Max"].default_value = cut + soft
    crown.inputs["To Min"].default_value = 0.0
    crown.inputs["To Max"].default_value = 1.0
    nt.links.new(separate.outputs["Z"], crown.inputs["Value"])

    mix = nt.nodes.new("ShaderNodeMixRGB")
    nt.links.new(crown.outputs["Result"], mix.inputs["Fac"])
    nt.links.new(belly_ramp.outputs["Color"], mix.inputs[1])
    mix.inputs[2].default_value = (*SHELL_RGB, 1.0)
    nt.links.new(mix.outputs["Color"], diffuse.inputs["Color"])
    nt.links.new(diffuse.outputs["BSDF"], out.inputs["Surface"])
    return mat


def smooth(obj):
    for polygon in obj.data.polygons:
        polygon.use_smooth = True


def flatten_to_emission():
    """Make every material render its palette colour literally.

    The art brief is flat sticker colour with no highlight: a lit diffuse
    shader blows that up (the 0.376 grey carapace rendered as pale blue and
    the dark red mouth lost all contrast against the white body).  Emission
    makes the output pixel equal the palette entry.  Anything feeding the
    old BSDF's Color input is re-attached, so the two-tone carapace cut and
    the belly ramp survive the swap.
    """
    for mat in list(bpy.data.materials):
        if not mat.use_nodes:
            continue
        tree = mat.node_tree
        diffuse = next((n for n in tree.nodes if n.type == "BSDF_DIFFUSE"), None)
        upstream = None
        if diffuse is not None and diffuse.inputs["Color"].is_linked:
            upstream = diffuse.inputs["Color"].links[0].from_socket
        if diffuse is not None:
            tree.nodes.remove(diffuse)
        output = next(n for n in tree.nodes if n.type == "OUTPUT_MATERIAL")
        emission = tree.nodes.new("ShaderNodeEmission")
        emission.inputs["Strength"].default_value = 1.0
        if upstream is not None:
            tree.links.new(upstream, emission.inputs["Color"])
        else:
            emission.inputs["Color"].default_value = tuple(mat.diffuse_color)
        tree.links.new(emission.outputs["Emission"], output.inputs["Surface"])


def link(obj, parent=None):
    # bpy.ops.* already links new objects into the active collection
    for collection in list(obj.users_collection):
        collection.objects.unlink(obj)
    bpy.context.scene.collection.objects.link(obj)
    if parent is not None:
        obj.parent = parent
    return obj


def uv_sphere(name, location, radius, mat, parent=None, segments=32,
              rings=18, scale=(1.0, 1.0, 1.0)):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=segments, ring_count=rings,
                                         radius=radius, location=(0, 0, 0))
    obj = bpy.context.active_object
    obj.name = name
    obj.scale = scale
    obj.data.materials.append(mat)
    smooth(obj)
    link(obj, parent)
    obj.location = location
    return obj


def cube(name, location, size, mat, parent=None):
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0, 0, 0))
    obj = bpy.context.active_object
    obj.name = name
    obj.scale = size
    obj.data.materials.append(mat)
    link(obj, parent)
    obj.location = location
    return obj


def stalk(name, base, tip, radius, mat, parent=None):
    """A cylinder from base to tip, used for the antenna stalks."""
    base = Vector(base)
    tip = Vector(tip)
    direction = tip - base
    bpy.ops.mesh.primitive_cylinder_add(vertices=10, radius=radius,
                                        depth=direction.length,
                                        location=(0, 0, 0))
    obj = bpy.context.active_object
    obj.name = name
    obj.rotation_euler = direction.to_track_quat("Z", "Y").to_euler()
    obj.data.materials.append(mat)
    smooth(obj)
    link(obj, parent)
    obj.location = (base + tip) / 2
    return obj


# --------------------------------------------------------------------------- #
# build
# --------------------------------------------------------------------------- #
def build_body(parent):
    mats = {
        "body": flat_material("A87_Body", BODY_RGB, gradient=BODY_PINK_RGB),
        "pink": flat_material("A87_BodyPink", BODY_PINK_RGB),
        "shell": flat_material("A87_Carapace", SHELL_RGB),
        "shell_hi": flat_material("A87_CarapaceHi", SHELL_HI_RGB),
        "eye": flat_material("A87_EyeWhite", EYE_WHITE_RGB),
        "pupil": flat_material("A87_Pupil", PUPIL_RGB),
        "blush": flat_material("A87_Blush", BLUSH_RGB),
        "mouth": flat_material("A87_Mouth", MOUTH_RGB),
        "tooth": flat_material("A87_Tooth", TOOTH_RGB),
        "tongue": flat_material("A87_Tongue", TONGUE_RGB),
        "foot": flat_material("A87_Foot", FOOT_RGB),
        "energy": flat_material("A87_Energy", ENERGY_RGB),
        "antenna": flat_material("A87_Antenna", ANTENNA_RGB),
    }

    joints = []
    parent_of = parent
    for index, (name, location, radius, squash, width) in enumerate(SEGMENTS):
        # Each joint sits at its own segment centre and is parented to the
        # previous joint, so a wave animation is a per-joint twist.  The
        # location is the difference between the two segment centres, which
        # keeps the chain in one coordinate system.
        anchor = bpy.data.objects.new(f"joint_{name}", None)
        anchor.empty_display_type = "PLAIN_AXES"
        anchor.empty_display_size = 0.2
        link(anchor, parent_of)
        anchor.location = location if index == 0 else _child_offset(index)
        parent_of = anchor
        joints.append(anchor)

        # each segment carries its own two-tone shader: the grey cut has to
        # be measured in that segment's own radius
        skin = segment_material(
            f"A87_Seg_{name}", radius * (1.45 if index == 0 else 0.30), radius)
        uv_sphere(f"seg_{name}", (0, 0, 0), radius, skin,
                  anchor, scale=(width, 1.02, squash))
        if index:
            # No waist fillet: a second sphere at 1.10x radius carries its own
            # carapace cut, so where the two surfaces interleave the grey edge
            # steps between two heights and the ridge reads as a saw.  It also
            # filled in the waist and flattened the segmentation.
            #
            # faint pink underside, sunk just below the belly line
            uv_sphere(f"pink_{name}", (0, 0.02, -radius * squash * 0.80),
                      radius * 0.82, mats["pink"], anchor,
                      scale=(width, 1.05, squash * 0.40))

    head_anchor = joints[0]

    # --- face -------------------------------------------------------------- #
    # The head joint already sits at the head centre, so every face part is
    # expressed relative to that centre.  Each part has to poke out past the
    # skull surface, otherwise it is swallowed by the head sphere.
    #
    # Eye radius is 0.41 of the head radius: the meme face is defined by the
    # eye-to-head ratio, and the 2026-10-31 render failed on exactly this
    # (0.38 head, but the pupil was 0.36 of the eye, so no cream sclera was
    # left and both eyes read as brown balls at sprite scale).
    for side, sign in (("L", 1.0), ("R", -1.0)):
        direction = Vector((sign * 0.40, -0.90, 0.16)).normalized()
        centre = direction * (HEAD_R * 0.86)
        uv_sphere(f"eye_{side}", centre, 0.255, mats["eye"], head_anchor,
                  scale=(1.0, 0.72, 1.02))
        # the pupil rides high in the eye and stays small, so the cream
        # sclera still reads as a big round meme eye
        pupil = centre + direction * 0.185 + Vector((0, 0, 0.095))
        uv_sphere(f"pupil_{side}", pupil, 0.105, mats["pupil"], head_anchor,
                  scale=(1.0, 0.62, 1.0))

    for side, sign in (("L", 1.0), ("R", -1.0)):
        direction = Vector((sign * 0.80, -0.56, -0.24)).normalized()
        centre = direction * (HEAD_R * 0.90)
        uv_sphere(f"blush_{side}", centre, 0.155, mats["blush"], head_anchor,
                  scale=(1.05, 0.40, 0.62))

    # --- no mouth ---------------------------------------------------------- #
    # player 2026-10-31: the dark red mouth reads wrong.  At 40 px it survives
    # only as a red smudge that fights the eyes for attention, so the face is
    # carried by the eyes, the blush and the antennae alone.  The mouth,
    # tongue and teeth geometry is gone rather than hidden; `mats` still
    # carries the colours so a future pass can bring it back.

    # --- antennae: one long, one short, ball tips -------------------------- #
    # They lean forward so they clear the head silhouette in RA2's raised
    # three-quarter view instead of being hidden behind the skull.
    #
    # The base has to sit OUTSIDE the head ellipsoid.  With the base at
    # 0.72*HEAD_R the whole stalk plus its ball ended up buried inside the
    # skull and only two dots showed through the forehead.
    for side, sign, height in (("L", 1.0, 0.78), ("R", -1.0, 0.58)):
        base = Vector((sign * 0.27, -0.30, HEAD_R * 0.90))
        tip = base + Vector((sign * 0.11, -0.22, height))
        stalk(f"antenna_{side}", base, tip, 0.048, mats["antenna"], head_anchor)
        uv_sphere(f"antenna_ball_{side}", tip, 0.105, mats["antenna"], head_anchor)

    # --- chest core -------------------------------------------------------- #
    # Sits low on the chest so it never competes with the face.  Hung off the
    # first body joint, not the head, or it lands inside the skull.
    core = Vector((0.0, -0.58, -0.28))
    uv_sphere("core", core, 0.085, mats["energy"], joints[1], scale=(1.0, 0.55, 1.0))

    # --- eight pairs of short pink feet ----------------------------------- #
    # Feet ride the trailing joints so they follow the body wave.  The
    # position is local to the joint, i.e. relative to that segment's centre.
    for pair in range(8):
        t = pair / 7.0
        segment = min(3, int(t * 4))
        local_t = t * 4 - segment
        anchor = joints[segment + 1]
        radius = SEGMENTS[segment + 1][2]
        y = -radius * 0.55 + local_t * radius * 1.15
        z = -radius * 0.78
        for side, sign in (("L", 1.0), ("R", -1.0)):
            centre = Vector((sign * radius * 0.66, y, z))
            uv_sphere(f"foot_{pair}_{side}", centre, 0.112, mats["foot"], anchor,
                      scale=(0.8, 1.0, 0.62))

    return mats, joints


def _child_offset(index: int) -> Vector:
    """Offset of segment `index` inside its parent's space."""
    here = Vector(SEGMENTS[index][1])
    there = Vector(SEGMENTS[index - 1][1])
    return here - there


def build_stage():
    scene = bpy.context.scene

    world = bpy.data.worlds.get("World") or bpy.data.worlds.new("World")
    scene.world = world
    world.use_nodes = True
    background = world.node_tree.nodes["Background"]
    background.inputs["Color"].default_value = (0.62, 0.66, 0.70, 1.0)
    background.inputs["Strength"].default_value = 1.0

    # A soft key from the front-left gives the flat colours a little form
    # without introducing specular highlights.
    key_data = bpy.data.lights.new("Key", type="SUN")
    key_data.energy = 1.6
    key_data.angle = math.radians(22)
    key = bpy.data.objects.new("Key", key_data)
    key.rotation_euler = (math.radians(52), 0.0, math.radians(34))
    link(key)

    fill_data = bpy.data.lights.new("Fill", type="SUN")
    fill_data.energy = 0.7
    fill_data.color = (0.82, 0.88, 1.0)
    fill = bpy.data.objects.new("Fill", fill_data)
    fill.rotation_euler = (math.radians(68), 0.0, math.radians(-128))
    link(fill)

    camera_data = bpy.data.cameras.new("Camera")
    camera_data.lens = 78.0
    camera = bpy.data.objects.new("Camera", camera_data)
    link(camera)
    # RA2 views units from a raised three-quarter angle, not straight on: even
    # the "facing the camera" sprite is drawn at an angle so the body stays
    # readable.  The camera therefore sits off the front axis.
    camera.location = (-4.6, -10.6, 8.2)
    target = bpy.data.objects.new("CameraTarget", None)
    link(target)
    target.location = (0.0, 0.35, 0.95)
    constraint = camera.constraints.new("TRACK_TO")
    constraint.target = target
    constraint.track_axis = "TRACK_NEGATIVE_Z"
    constraint.up_axis = "UP_Y"
    scene.camera = camera
    return camera


def setup_freestyle(scene):
    """Brown contour lines, matching the A87 style sheet."""
    scene.render.use_freestyle = True
    settings = bpy.context.view_layer.freestyle_settings
    settings.crease_angle = math.radians(134.0)
    linesets = settings.linesets
    lineset = linesets.new("A87 contour") if len(linesets) == 0 else linesets[0]
    lineset.name = "A87 contour"
    # edge-type selection has to be switched on explicitly, otherwise every
    # other select_* flag is ignored
    lineset.select_by_edge_types = True
    lineset.select_by_visibility = True
    lineset.select_silhouette = True
    lineset.select_border = True
    lineset.select_crease = True
    lineset.select_contour = True
    lineset.select_material_boundary = False
    lineset.select_edge_mark = False
    lineset.select_external_contour = False
    lineset.select_ridge_valley = False
    lineset.select_suggestive_contour = False

    style = lineset.linestyle
    style.color = CONTOUR_RGB
    # Thickness is in working render pixels.  The frames are rendered ~340 px
    # tall and land on screen at ~40 px, a 1:8.5 reduction, so a 1.6 px line
    # arrives as 0.19 px and disappears - the sprite then has no outline at
    # all and reads as a pale smear on a pale background.  9 px here lands at
    # just over one sprite pixel, which is what the retail sprites carry.
    style.thickness = 7.5
    style.caps = "ROUND"
    style.use_chaining = True
    return lineset


def build():
    reset_scene()
    root = bpy.data.objects.new("A87Proto_Root", None)
    link(root)
    _mats, joints = build_body(root)
    build_stage()
    setup_freestyle(bpy.context.scene)
    return root, joints


if __name__ == "__main__":
    build()
    print("[model] A87 prototype built")
