# -*- coding: utf-8 -*-
"""Build the full loose artmd.ini and append White Grub custom art entries."""
from __future__ import annotations

from pathlib import Path
import re


ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "reference" / "artmd.ini"
OUTPUT = ROOT / "mod" / "artmd.ini"

MARKER = ";; ==================== ZJTR custom art ===================="
BLOCK = r"""
[ZJTRMCV]
Voxel=yes
Remapable=yes
Cameo=A8MVICON

[ZJTRCY]
Cameo=MCVICON
Remapable=yes
Foundation=4x4
Height=4
Buildup=ZJTRCYMK
DemandLoadBuildup=true
FreeBuildup=true
NewTheater=no
DemandLoad=true
ActiveAnim=ZJTRCY_A
ActiveAnimDamaged=ZJTRCY_AD
ActiveAnimZAdjust=-130
ActiveAnimYSort=362
ProductionAnim=ZJTRCY_B
ProductionAnimDamaged=ZJTRCY_BD
ProductionAnimZAdjust=-10
ProductionAnimYSort=543
CanHideThings=true
CanBeHidden=false
OccupyHeight=3
DamageFireOffset0=-24,-1
DamageFireOffset1=64,36

[ZJTRCY_A]
Normalized=yes
Start=0
LoopStart=0
LoopEnd=6
LoopCount=-1
Rate=200
Layer=ground
NewTheater=no

[ZJTRCY_AD]
Image=ZJTRCY_A
Normalized=yes
Start=6
LoopStart=6
LoopEnd=12
LoopCount=-1
Rate=200
Layer=ground
NewTheater=no

[ZJTRCY_B]
Normalized=yes
Start=0
LoopStart=0
LoopEnd=12
LoopCount=1
Rate=160
Layer=ground
NewTheater=no

[ZJTRCY_BD]
Image=ZJTRCY_B
Normalized=yes
Start=12
LoopStart=12
LoopEnd=24
LoopCount=1
Rate=160
Layer=ground
NewTheater=no

; ---- A87 infantry: retail GI frames with an A87 helmet stamped on top ----
; Art comes from scripts/build_a87n_infantry.py (mod/a87n.shp, a87blue.shp,
; a87yellow.shp). Frame order is unchanged, so the stock GISequence applies.
; The only per-type difference is the colour of the signal lamp on the antennae.
[A87N]
Cameo=A87NICON
AltCameo=A87NICON
Sequence=GISequence
Crawls=yes
Remapable=yes
FireUp=2
PrimaryFireFLH=80,0,105
SecondaryFireFLH=80,0,90

[A87BLUE]
Cameo=A87BLUEICON
AltCameo=A87BLUEICON
Sequence=GISequence
Crawls=yes
Remapable=yes
FireUp=2
PrimaryFireFLH=80,0,105
SecondaryFireFLH=80,0,90

[A87YELLOW]
Cameo=A87YELLOWICON
AltCameo=A87YELLOWICON
Sequence=GISequence
Crawls=yes
Remapable=yes
FireUp=2
PrimaryFireFLH=80,0,105
SecondaryFireFLH=80,0,90

; ---- A87 prototype: fully redesigned white grub ----
; scripts/a87proto_model.py builds the grub in Blender and renders the whole
; 285 frame set; scripts/a87proto_to_shp.py packs it into mod/a87proto.shp.
; The frame layout matches the retail BruteSequence exactly (Ready 8, Walk 48,
; Idle1/Idle2 15 each, Die1/Die2 15 each, FireUp 80, SecondaryFire 80,
; Cheer 8, Paradrop 1), so that action table applies unchanged.
[A87PROTO]
Cameo=A87PICON
AltCameo=A87PICON
Sequence=BruteSequence
Crawls=no
Remapable=yes
FireUp=6
PrimaryFireFLH=100,-25,135
SecondaryFireFLH=100,-25,135
SecondaryFire=7

; ---- A87 caster: fully rebuilt idol sprite ----
; scripts/a87deso_model.py builds the model and scripts/a87deso_render_anim.py
; renders all 322 frames; scripts/a87deso_to_shp.py packs mod/a87deso.shp.
; The frame layout reproduces the retail [DesoSequence] index for index, so
; every action key below is the vanilla one - the unit keeps Deployer,
; DeployFire and the heal pulse untouched.
[A87DESO]
Cameo=A87DICON
AltCameo=A87DICON
Sequence=DesoSequence
Crawls=yes
Remapable=yes
FireUp=2
PrimaryFireFLH=100,-25,135

[A8GRUB]
Trailer=NUKEPUFF

; Signal tower. The two final frames hold the dimmed beacon.
[A8DOT]
Normalized=yes
Remapable=no
Foundation=2x2
Height=8
NewTheater=no
Cameo=A8DTICON
Buildup=A8DOTMK
DemandLoadBuildup=true
FreeBuildup=true
ActiveAnim=A8DOT_A
ActiveAnimDamaged=A8DOT_D
ActiveAnimZAdjust=-5
CanHideThings=True
CanBeHidden=False
OccupyHeight=5

[A8DOT_A]
Image=A8DOT_A
Normalized=no
NewTheater=no
Layer=ground
Start=0
LoopStart=75
LoopEnd=76
LoopCount=-1
Rate=900

[A8DOT_D]
Image=A8DOT_D
Normalized=no
NewTheater=no
Layer=ground
Start=0
LoopStart=75
LoopEnd=76
LoopCount=-1
Rate=900

; A8 administrator
[A8ADMIN]
Normalized=yes
Remapable=yes
Foundation=1x1
Height=8
NewTheater=no
Cameo=A8ADICON
Buildup=A8ADMK
DemandLoadBuildup=true
FreeBuildup=true
ActiveAnim=A8ADMIN_A
ActiveAnimDamaged=A8ADMIN_AD
ActiveAnimZAdjust=-50
CanHideThings=True
CanBeHidden=False
OccupyHeight=5
DamageFireOffset0=-5,5

[A8ADMIN_A]
Image=A8ADMIN_A
Normalized=yes
NewTheater=no
Layer=ground
Start=0
LoopEnd=11
LoopCount=-1
Rate=150

[A8ADMIN_AD]
Image=A8ADMIN_A
Normalized=yes
NewTheater=no
Layer=ground
Start=12
LoopStart=12
LoopEnd=23
LoopCount=-1
Rate=150

; A87 production center
[A8CLON]
Normalized=yes
Remapable=yes
Foundation=2x2
Height=6
NewTheater=no
Cameo=A8CLICON
Buildup=A8CLONMK
DemandLoadBuildup=true
FreeBuildup=true
ActiveAnim=A8CLON_A
ActiveAnimDamaged=A8CLON_AD
ActiveAnimZAdjust=-5
OccupyHeight=4
DamageFireOffset0=23,27
CanBeHidden=False
DoubleThick=true

[A8CLON_A]
Image=A8CLON_A
Normalized=yes
NewTheater=no
Layer=ground
Start=0
LoopEnd=10
LoopCount=-1
Rate=200
DoubleThick=true

[A8CLON_AD]
Image=A8CLON_A
Normalized=yes
NewTheater=no
Layer=ground
Start=11
LoopStart=11
LoopEnd=21
LoopCount=-1
Rate=200
DoubleThick=true

; ---- A8 comic studio: scripts/build_a8studio.py ----
[A8STUDIO]
Normalized=yes
Remapable=no
Foundation=1x1
Height=8
NewTheater=no
Cameo=A8CTICON
Buildup=A8STMK
CanBeHidden=False

; A8 BBQ truck, deployed stall and chefs (build_a8bbq.py)
[A8BBQ]
Cameo=A8BBICON
Voxel=yes
Remapable=yes
PrimaryFireFLH=120,0,185

[A8STALL]
Remapable=yes
Cameo=A8BBICON
Foundation=2x2
Height=5
ZShapePointMove=30,15
Buildup=A8STLMK
DemandLoadBuildup=true
FreeBuildup=true
NewTheater=no
CanHideThings=False
CanBeHidden=True
OccupyHeight=2
PrimaryFireFLH=120,0,185

[A87MINER]
Cameo=A8CGICON
Sequence=SlaveSequence
Crawls=no
Remapable=yes
FireUp=6
PrimaryFireFLH=60,0,100

[A87MINERB]
Cameo=A8CBICON
Sequence=SlaveSequence
Crawls=no
Remapable=yes
FireUp=6
PrimaryFireFLH=60,0,100

[A87MINERY]
Cameo=A8CYICON
Sequence=SlaveSequence
Crawls=no
Remapable=yes
FireUp=6
PrimaryFireFLH=60,0,100
""".strip()

# Vanilla sections that the faction needs patched. 0.8.46 edited [CASANF16] by
# hand in mod/artmd.ini, which this script rebuilds from reference/artmd.ini and
# therefore used to throw away; the keys live here now so a rebuild keeps them.
SECTION_KEYS = {
    # Keep legacy civilian art unchanged.
    "CASANF16": (("Cameo", "LITEICON"), ("Buildup", "CAHOSP")),
}


def ensure_section_keys(text: str, section: str, wanted) -> str:
    """Insert missing KEY=value pairs at the end of an existing section."""
    lines = text.splitlines()
    target = f"[{section}]".upper()
    start = None
    for index, line in enumerate(lines):
        if line.strip().upper() == target:
            start = index
            break
    if start is None:
        raise SystemExit(f"build_zjtr_art: section [{section}] not found in reference art")
    end = len(lines)
    for index in range(start + 1, len(lines)):
        stripped = lines[index].strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            end = index
            break
    # Commented-out vanilla keys (;Buildup=CAHOSP) are not live keys, so they must
    # not count as "already present" - that bug silently dropped the buildup.
    existing = "\n".join(
        line for line in lines[start + 1 : end] if not line.strip().startswith(";")
    ).upper()
    additions = [f"{key}={value}" for key, value in wanted if f"{key.upper()}=" not in existing]
    if additions:
        lines[end:end] = additions
    return "\n".join(lines) + "\n"


def main() -> None:
    text = SOURCE.read_text(encoding="utf-8")
    if MARKER in text:
        text = text.split(MARKER, 1)[0].rstrip()
    for section, keys in SECTION_KEYS.items():
        text = ensure_section_keys(text, section, keys)
    dedicated = []
    # Preserve SuperAnim timing, draw order, launch offset and damaged frame ranges.
    for suffix in [""] + [f"_{p}{d}" for p in "EFGH" for d in ("","D")]:
        section = "NAMISL" + suffix
        body = re.search(rf"(?ms)^\[{section}\][^\n]*\n(.*?)(?=^\[|\Z)", text).group(1)
        keys = [line.replace("NAMISL","A8SILO").replace("MSSLICON","A8RDICON")
                .replace("NewTheater=yes","NewTheater=no")
                for line in body.splitlines() if "=" in line and not line.lstrip().startswith(";")]
        dedicated.append("\n".join([f"[A8SILO{suffix}]", *keys]))
    for base in ("DOG", "ENGINEER", "SNIPE", "SPY", "IVAN", "TANY"):
        match = re.search(rf"(?ms)^\[{base}\][^\n]*\n(.*?)(?=^\[|\Z)", text)
        if not match:
            raise ValueError(f"missing infantry art: {base}")
        keys = [line for line in match[1].splitlines() if "=" in line and not line.lstrip().startswith(";")]
        dedicated.append("\n".join([f"[A87{base}]", *keys]))
    OUTPUT.write_text(text.rstrip() + "\n\n" + MARKER + "\n" + BLOCK + "\n\n"
                      + "\n\n".join(dedicated) + "\n", encoding="utf-8", newline="\n")
    print(f"OK: {OUTPUT} ({OUTPUT.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
