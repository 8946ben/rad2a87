"""Procedural model of the A87 caster: an adult idol in white-grub streetwear.

    blender --background --factory-startup --python scripts/a87deso_model.py

Design source: assets/concepts/...约七_2026-11-01T17-20-17.png, chosen by player
2026-11-01 over the hoodie variant.  Signature read:

  * cream bucket hat with two club antennae rising out of the crown - the
    faction marker that still reads at sprite scale
  * long dark-chestnut hair framing the face under the brim
  * cream jacket, pink flared skirt, bare legs, pink platform boots

SPRITE FIRST.  The engine draws this unit at roughly 20x34 px.  The first
model had 55 primitives - hat, brim, fringe, side locks, eyes with iris and
pupil, brows, cheeks, brooch, a four-segment plush bag with its own eyes and
antennae, sleeves, cuffs, hands, skirt in three layers, socks, sock cuffs,
platforms, soles.  Every one of those got its own Freestyle outline and its
own share of the 34 px, so the sprite came out as a heap of pale beige
noodles: no silhouette, no read.  Measured on the 2026-11-01 in-game
screenshot against the retail Desolator.

So the part budget is now eighteen objects and it is a hard budget.  A detail
earns a slot only if it survives being one or two pixels:

    silhouette   hat brim, hat crown, skirt, two legs
    marker       two antennae (they must clear the hat outline, or they read
                 as decoration painted on the hat instead of as prongs)
    colour blocks  jacket (cream), skirt (pink), boots (pink), hair (dark),
                 face (skin)

Anything that would only exist as a smudge - eyes, brows, blush, the plush
bag, jacket lapels, sock cuffs, boot platforms - is gone.  It can come back
in the cameo and in the concept art, where there are pixels to spend.

Proportions are adult: shoulders 1.6 head widths, legs over half the height.
player rejected the 3-head chibi as too young, then a 6-head figure whose
shoulders were one head wide; adult read comes from shoulder width and leg
length.  The whole figure is then squashed on Z at the end, because RA2
infantry sprites are drawn squat on purpose (see build()).

Facing: model looks down -Y, camera on the -Y side, so SHP facing index i maps
to yaw 180 + 45 * i (verified on the prototype, see a87proto_model.facing_yaw).
"""
import math
import os
import sys

import bmesh
import bpy
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from a87proto_model import (                       # noqa: E402
    build_stage, flat_material, link, setup_freestyle, stalk, uv_sphere,
)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# --------------------------------------------------------------------------- #
# palette - chosen for colour-block separation at 34 px, not for beauty.  The
# skirt is a real pink rather than an off-white so that the one shape player
# singled out still separates from the cream jacket when it is six pixels tall.
# --------------------------------------------------------------------------- #
# Every entry below is chosen to LAND ON A SPECIFIC unittem.pal slot, because
# the SHP is quantised to that palette and the rendering palette cannot be
# overridden without recolouring every retail unit in the game.
#
# The palette has no saturated pink at all - the only warm ramp is the salmon
# sequence at index 96..103 - and the obvious skin tone (249,218,201) snaps
# to plain grey (224,224,224), which is why the first pass had a grey face
# merged into a grey hat.  So the design uses the salmon ramp as a three-step
# value ladder instead: light face, mid skirt, dark boots.
#
#   CLOTH  -> idx 33/34  (244,244,244) neutral cream
#   SKIN   -> idx 97     (224,176,160) light warm
#   PINK   -> idx 100    (188,140,124) mid warm  <- the skirt
#   PINKDK -> idx 102    (164,116,100) dark warm <- the boots
CLOTH_RGB = (0.945, 0.925, 0.886)
PINK_RGB = (0.737, 0.549, 0.486)
PINK_DARK_RGB = (0.647, 0.463, 0.404)
SKIN_RGB = (0.878, 0.690, 0.627)
HAIR_RGB = (0.376, 0.263, 0.208)
HAIR_DARK_RGB = (0.271, 0.184, 0.145)
ANTENNA_RGB = (0.243, 0.161, 0.129)
CONTOUR_RGB = (0.145, 0.098, 0.086)


def srgb(rgb):
    """Palette entry (written the way it should look) -> Blender linear.

    The render uses the Standard view transform, which encodes linear to sRGB
    on the way out.  Feeding the palette in as if it were linear therefore
    brightens everything by gamma 1/2.2: the dark hair at 0.376 came back as
    0.64 - pale beige - and the contour at 0.145 came back as 0.42, which is
    the light brown that made the first sprite-scale pass look washed out.
    Converting here means the rendered pixel equals the intended colour.
    """
    return tuple(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
                 for c in rgb)

# --------------------------------------------------------------------------- #
# body plan - adult, feet on z=0, hat crown ~1.32, antenna tips ~1.44
#
# Laid out against a 34-pixel budget rather than against anatomy, because the
# sprite is the only thing that ships:
#     boots 0.09  legs 0.50  skirt 0.26  jacket 0.34  face/hat 0.20  antennae
# A first pass put the hat brim wider than the shoulders, and at sprite scale
# that turned the unit into a mushroom - the eye reads the widest mass at the
# top as the head and everything else as decoration.
# --------------------------------------------------------------------------- #
WAIST_Z = 0.76                 # torso joint height
HEAD_Z = 0.40                  # relative to torso
HEAD_R = 0.088

# RA2 infantry sprites are squat on purpose (retail Desolator 20x34 = 1.7:1,
# GI 13x29 = 2.2:1) while a truthful 7-head figure is 3.9:1.  The squash is
# part of the art direction, so it lives on the root and the animation scales
# on top of it rather than replacing it.
SQUASH = 0.64

SHOULDER_X = 0.150             # arms sit just outside this, or they vanish
HIP_X = 0.062

SKIRT_TOP_R = 0.115
SKIRT_HEM_R = 0.215            # 1.38x the shoulder half-width: a flared skirt,
                               # not a bell.  At 0.268 it read as an umbrella.


def facing_yaw(index: int) -> float:
    """Same mapping as the prototype: S at 0, N at 180, E at +90."""
    return math.radians(180.0 + 45.0 * index)


def cone(name, centre, radius_bottom, radius_top, height, material, parent):
    """A capped frustum, used for the skirt.

    A sphere scaled flat gives a lens, which at sprite size reads as a band;
    the skirt has to read as a trapezoid with straight sides, so it gets real
    straight sides.
    """
    mesh = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=16,
                          radius1=radius_bottom, radius2=radius_top,
                          depth=height)
    bm.to_mesh(mesh)
    bm.free()
    mesh.materials.append(material)
    for polygon in mesh.polygons:
        polygon.use_smooth = False
    obj = bpy.data.objects.new(name, mesh)
    obj.location = centre
    link(obj, parent)
    return obj


def build_body(parent):
    mats = {
        "cloth": flat_material("A87D_Cloth", srgb(CLOTH_RGB)),
        "pink": flat_material("A87D_Pink", srgb(PINK_RGB)),
        "pink_dk": flat_material("A87D_PinkDark", srgb(PINK_DARK_RGB)),
        "skin": flat_material("A87D_Skin", srgb(SKIN_RGB)),
        "hair": flat_material("A87D_Hair", srgb(HAIR_RGB)),
        "hair_dk": flat_material("A87D_HairDark", srgb(HAIR_DARK_RGB)),
        "antenna": flat_material("A87D_Antenna", srgb(ANTENNA_RGB)),
    }

    # --- joint chain ------------------------------------------------------- #
    torso = bpy.data.objects.new("joint_torso", None)
    link(torso, parent)
    torso.location = (0.0, 0.0, WAIST_Z)

    head = bpy.data.objects.new("joint_head", None)
    link(head, torso)
    head.location = (0.0, 0.0, HEAD_Z)

    arm_l = bpy.data.objects.new("joint_armL", None)
    link(arm_l, torso)
    arm_l.location = (SHOULDER_X, 0.0, 0.240)

    arm_r = bpy.data.objects.new("joint_armR", None)
    link(arm_r, torso)
    arm_r.location = (-SHOULDER_X, 0.0, 0.240)

    leg_l = bpy.data.objects.new("joint_legL", None)
    link(leg_l, torso)
    leg_l.location = (HIP_X, 0.0, -0.160)

    leg_r = bpy.data.objects.new("joint_legR", None)
    link(leg_r, torso)
    leg_r.location = (-HIP_X, 0.0, -0.160)

    joints = [torso, head, arm_l, arm_r, leg_l, leg_r]

    # --- torso: one cream block -------------------------------------------- #
    uv_sphere("jacket", (0.0, 0.0, 0.160), 0.145, mats["cloth"], torso,
              scale=(1.0, 0.80, 0.95))

    # --- skirt: the shape player called out, so it gets its own silhouette ----- #
    cone("skirt", (0.0, 0.0, -0.130), SKIRT_HEM_R, SKIRT_TOP_R, 0.260,
         mats["pink"], torso)
    # a darker pink band where the skirt meets the jacket: without it the two
    # cream tones meet at the waist and the skirt loses its top edge
    uv_sphere("skirt_band", (0.0, 0.0, 0.006), SKIRT_TOP_R * 1.02,
              mats["pink_dk"], torso, scale=(1.0, 0.82, 0.14))

    # --- head: skin, dark hair, cream bucket hat --------------------------- #
    # The face is inset inside the hair rather than sitting proud of it.  The
    # whole head is five pixels wide at sprite scale, so a dark rim on each
    # side of the skin is the only thing that reads as "a head" - and it also
    # stops the cream hat, the skin and the cream jacket merging into one pale
    # column with no landmarks in it.
    uv_sphere("face", (0.0, -0.020, -0.014), 0.082, mats["skin"], head,
              scale=(0.94, 0.96, 1.00))
    # Long hair, worn BEHIND the face and falling past the chin onto the
    # shoulders.  From the front it shows as a dark strip either side of the
    # skin and a dark wedge under it, which is what gives the head an outline;
    # an earlier version also had a fringe over the brow, but under the hat
    # brim that fringe was invisible from above and read from the front as a
    # dark band across the middle of the face - a blindfold.
    uv_sphere("hair_back", (0.0, 0.080, -0.026), 0.072, mats["hair"], head,
              scale=(1.00, 1.00, 1.12))

    # bucket hat: brim narrower than the shoulders, crown on top of it.  At
    # 0.196 the brim was wider than the shoulders and the unit read as a
    # mushroom.
    uv_sphere("hat_brim", (0.0, 0.004, 0.110), 0.114, mats["cloth"], head,
              scale=(1.0, 1.0, 0.230))
    uv_sphere("hat_crown", (0.0, 0.006, 0.142), 0.082, mats["cloth"], head,
              scale=(1.0, 0.98, 0.72))

    # --- antennae: the faction marker, and the second thing player called out -- #
    # They leave the crown, lean outwards, and are long enough that the ball
    # sits clear of the hat outline - a ball that only grazes the crown reads
    # as a bump painted on the hat instead of as the end of a prong.
    #
    # 2026-11-01 (second pass, player: "触角不太明显"): the first numbers were
    # drawn at the concept-art proportions and died at sprite scale.  A colour
    # census of the shipped frame 4 found 55% of the figure's pixels were the
    # contour colour and NOT ONE pixel of ANTENNA_RGB survived: a 0.015-radius
    # stalk is 1.2 px at delivery, thinner than the 1.8 px outline, so the
    # outline painted over the stalk and the 0.029 ball came out as a 4 px dark
    # dot fused with the hair and the hat's own contour.  The fix is a fatter
    # stalk, a 72% bigger ball, and enough outward lean that the tip clears the
    # crown radius (0.082) instead of hugging it.
    # The antennae are also excluded from Freestyle (see build): at 44 px
    # across here the ball only has room for 18 px of its own colour once a
    # 13 px line takes both edges, which is one delivered pixel of brown inside
    # a dark ring - a doughnut, not a ball.  Without the line the ball is a
    # solid dot.
    antennae = []
    for side, sign, lean, reach in (("L", 1.0, 0.066, 0.172),
                                    ("R", -1.0, 0.066, 0.172)):
        base = Vector((sign * 0.042, -0.018, 0.178))
        tip = base + Vector((sign * lean, -0.012, reach))
        antennae.append(stalk(f"antenna_{side}", base, tip, 0.024,
                              mats["antenna"], head))
        antennae.append(uv_sphere(f"antenna_ball_{side}", tip, 0.050,
                                  mats["antenna"], head))

    # --- arms: one cream capsule each, hanging outside the jacket outline --- #
    # Inside it they are cream on cream and disappear entirely; the only thing
    # that separates them at 34 px is silhouette, so they have to break it.
    for side, sign, joint in (("L", 1.0, arm_l), ("R", -1.0, arm_r)):
        uv_sphere(f"arm_{side}", (sign * 0.004, -0.006, -0.132), 0.044,
                  mats["cloth"], joint, scale=(0.94, 0.94, 3.10))

    # --- legs: bare, with pink platform boots ------------------------------ #
    for side, sign, joint in (("L", 1.0, leg_l), ("R", -1.0, leg_r)):
        uv_sphere(f"leg_{side}", (0.0, 0.0, -0.250), 0.048, mats["skin"],
                  joint, scale=(0.98, 0.98, 5.20))
        # long in Y and flat in Z, so it reads as a boot rather than a ball
        uv_sphere(f"boot_{side}", (0.0, -0.022, -0.555), 0.062,
                  mats["pink_dk"], joint, scale=(1.0, 1.45, 0.72))

    return mats, joints, antennae


def build():
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    for block in (bpy.data.meshes, bpy.data.materials, bpy.data.lights,
                  bpy.data.cameras):
        for item in list(block):
            if item.users == 0:
                block.remove(item)

    root = bpy.data.objects.new("A87Deso_Root", None)
    link(root)
    mats, joints, antennae = build_body(root)
    camera = build_stage()
    setup_freestyle(bpy.context.scene)
    camera.location = (-1.80, -4.15, 2.88)
    for obj in bpy.context.scene.objects:
        if obj.name == "CameraTarget":
            obj.location = (0.0, 0.03, 0.56)

    for lineset in bpy.context.view_layer.freestyle_settings.linesets:
        # Only two line types survive here.
        # Exactly one line type survives: the outer contour of the figure.
        # Measured on the 2026-11-01 pass, where creases and borders were both
        # on: 85% of the sprite's pixels came out as contour beige and the
        # colour blocks never showed at all.  Eighteen overlapping primitives
        # each get their own boundary, so the seams alone painted the figure
        # over.  With the outer contour only, the skirt is separated from the
        # jacket by its pink, not by a line, which is how retail infantry
        # sprites read.
        lineset.select_silhouette = False
        lineset.select_crease = False
        lineset.select_ridge_valley = False
        lineset.select_suggestive_contour = False
        lineset.select_material_boundary = False
        lineset.select_contour = False
        lineset.select_border = False
        lineset.select_external_contour = True
        lineset.linestyle.color = srgb(CONTOUR_RGB)
        # The figure renders about 430 px tall and lands at 34 px, a 1:12.6
        # reduction, so the contour needs ~12 px here to survive as one pixel.
        #
        # 20 px was the first guess and it was a third too heavy: at delivery
        # it is 1.8 px, i.e. two outlines eat 21% of a 17 px wide infantry
        # frame, and the census showed 55% of the figure's pixels came out
        # contour-coloured - the hat brim (23 px tall here) vanished entirely
        # between its own top and bottom lines.  13 px is ~1.15 px at delivery,
        # which still reads as a line and stops swallowing the small parts.
        lineset.linestyle.thickness = 13.0

    # --- keep the outline off the antennae -------------------------------- #
    # The antenna ball renders 44 px across and lands at ~3.5 delivered pixels.
    # A 13 px line takes one pixel off each edge, so a drawn ball is an 18 px
    # core ringed in dark - at sprite scale that is one diluted brown pixel
    # inside a dark ring, i.e. a doughnut.  Undrawn, the ball is a solid brown
    # dot, and the antenna is the one part of the figure that has to read from
    # silhouette alone anyway.  Freestyle filters per collection, so the four
    # antenna meshes go into their own collection and the single lineset is
    # told to draw everything EXCEPT it.
    try:
        antenna_only = bpy.data.collections.new("A87_AntennaNoOutline")
        bpy.context.scene.collection.children.link(antenna_only)
        for obj in antennae:
            antenna_only.objects.link(obj)
        for lineset in bpy.context.view_layer.freestyle_settings.linesets:
            lineset.collection = antenna_only
            # select_by_collection gates the whole filter.  Without it the
            # collection is stored but ignored and the lineset keeps drawing
            # over the antennae - verified by an identical md5 on the rerender.
            lineset.select_by_collection = True
            lineset.collection_negation = "EXCLUSIVE"
        print("[model] antennae excluded from Freestyle outline")
    except Exception as exc:                       # noqa: BLE001
        print(f"[model] WARNING could not exclude antennae: {exc}")

    # RA2 infantry sprites are squat on purpose: the retail Desolator occupies
    # 20x34 px (1.7:1) and the GI 13x29 (2.2:1), while a truthful 7-head
    # figure is 3.9:1.  Rendered straight the caster came out 14 px wide and
    # read as a vertical stick.  The squash is part of the art direction, not
    # a correction, so it is applied to the root after everything is built.
    root.scale = (1.0, 1.0, SQUASH)
    return root, joints


if __name__ == "__main__":
    build()
    print("[model] A87 caster built")
