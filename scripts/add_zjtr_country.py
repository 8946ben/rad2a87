# -*- coding: utf-8 -*-
"""Build the first playable White Grub faction slice in mod/rulesmd.ini.

The faction is a new Ares country on the Allied side, not a fourth Side. It
keeps the vanilla Allied economy/tech tree, adds one exclusive gameplay
building and infantry type, and owns a dedicated MCV/construction-yard chain:

* ZJTR_MCV - faction construction vehicle (custom VXL/HVA)
* ZJTR_CYARD - faction construction yard (custom SHP)
* ZJTR_HIVE - White Grub Hatchery (temporary GAPILE art)
* ZJTR_GRUB - White Grub (temporary DOG art)

The operation is idempotent. It also removes the obsolete ZJTR_RANGER and
ZJTR_GUARD prototype definitions from the initial repository snapshot.

Usage:
    python scripts/add_zjtr_country.py --dry
    python scripts/add_zjtr_country.py
"""
from __future__ import annotations

import os
import re
import sys


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = os.path.join(ROOT, "mod", "rulesmd.ini")

MARK_HEAD = (
    ";; ==================== ZJTR White Grub faction "
    "(auto-managed by scripts/add_zjtr_country.py) ===================="
)
OLD_MARK_HEAD = (
    ";; ==================== ZJTR Faction "
    "(auto-managed by scripts/add_zjtr_country.py) ===================="
)

MANAGED_TYPES = {
    "ZJTRCountry",
    "ZJTR_RANGER",
    "ZJTR_GUARD",
    "ZJTR_MCV",
    "ZJTR_CYARD",
    "ZJTR_HIVE",
    "ZJTR_GRUB",
}

ALLIED_COUNTRIES = {"British", "French", "Germans", "Americans", "Alliance"}

COUNTRY_ENTRIES = [
    "0=Americans ; Starts at zero because dialog returns 0 for first listing regardless of name",
    "1=Alliance",
    "2=French",
    "3=Germans",
    "4=British",
    "",
    "5=Africans",
    "6=Arabs",
    "7=Confederation",
    "8=Russians",
    "",
    "9=YuriCountry",
    "10=ZJTRCountry",
    "",
    "; Non-playable engine houses follow all Multiplay=yes countries.",
    "11=GDI",
    "12=Nod",
    "13=Neutral",
    "14=Special",
]

SECTION_BLOCK = r"""
;; A87 faction precursor: an Ares country that currently reuses Allied side defaults.
;; Its MCV/construction yard use custom game-ready art; hatchery and infantry
;; still reuse vanilla art until their own asset milestone.

[GenericPrerequisites]
ZJTRCONYARD=GACNST,ZJTR_CYARD

[ZJTRCountry]
UIName=Name:ZJTRCountry
Name=A87 Faction
Suffix=Allied
Prefix=G
Color=Gold
Multiplay=yes
Side=GDI
SmartAI=yes
RandomSelectionWeight=1

;; Exclusive mobile construction vehicle (custom VXL/HVA art).
[ZJTR_MCV]
UIName=Name:ZJTR_MCV
Name=White Grub Mobile Nest
Image=ZJTRMCV
Prerequisite=GAWEAP,GADEPT
Strength=1000
Category=Support
Armor=heavy
DeploysInto=ZJTR_CYARD
TechLevel=10
Sight=6
Speed=4
Owner=ZJTRCountry
RequiredHouses=ZJTRCountry
CrateGoodie=no
Cost=3000
Soylent=3000
Points=60
ROT=5
Crewed=yes
Crusher=yes
Explosion=TWLT070,S_BANG48,S_BRNL58,S_CLSN58,S_TUMU60
VoiceSelect=MCVAlliedSelect
VoiceMove=MCVAlliedMove
VoiceAttack=MCVAlliedMove
DieSound=GenVehicleDie
VoiceFeedback=
DeploySound=PlaceBuilding
MoveSound=MCVMoveStart
MaxDebris=6
Locomotor={4A582741-9839-11d1-B709-00A024DDAFD1}
Weight=3.5
MovementZone=Normal
ThreatPosed=0
DamageParticleSystems=SparkSys,SmallGreySSys
SpecialThreatValue=1
ZFudgeColumn=12
ZFudgeTunnel=15
Size=6
Trainable=no
Bunkerable=no
OmniCrushResistant=yes

;; Deployed form of ZJTR_MCV (custom six-frame SHP art).
[ZJTR_CYARD]
UIName=Name:ZJTR_CYARD
Name=White Grub Construction Yard
Image=ZJTRCY
ConstructionYard=yes
Strength=1000
Armor=concrete
TechLevel=-1
Adjacent=2
Factory=BuildingType
UndeploysInto=ZJTR_MCV
Sight=8
Owner=ZJTRCountry
RequiredHouses=ZJTRCountry
Cost=3000
Points=80
Power=0
Capturable=true
Crewed=yes
Explosion=TWLT070,S_BANG48,S_BRNL58,S_CLSN58,S_TUMU60
DebrisAnims=DBRIS1LG,DBRIS1SM,DBRIS2LG,DBRIS4LG,DBRIS4SM,DBRIS5LG,DBRIS5SM,DBRIS6LG,DBRIS6SM,DBRIS7LG
MaxDebris=15
MinDebris=7
ThreatPosed=0
DamageSmokeOffset=1470,1060,1078
AIBuildThis=yes
TogglePower=no
ProtectWithWall=yes
EligibileForAllyBuilding=yes
ImmuneToPsionics=no

;; Exclusive building: White Grub Hatchery (temporary Allied Barracks art).
[ZJTR_HIVE]
UIName=Name:ZJTR_HIVE
Name=White Grub Hatchery
Image=GAPILE
BuildCat=Tech
Prerequisite=POWER,ZJTRCONYARD
Strength=550
Armor=steel
Factory=InfantryType
Adjacent=2
TechLevel=2
Sight=6
Owner=ZJTRCountry
RequiredHouses=ZJTRCountry
AIBasePlanningSide=0
Cost=600
Points=30
Power=-10
Crewed=yes
Capturable=true
Explosion=TWLT070,S_BANG48,S_BRNL58,S_CLSN58,S_TUMU60
MaxDebris=15
MinDebris=5
DebrisAnims=DBRIS1LG,DBRIS1SM,DBRIS4LG,DBRIS4SM,DBRIS5LG,DBRIS5SM
ThreatPosed=0
ExitCoord=-64,64,0
GDIBarracks=yes
DamageParticleSystems=SparkSys,SmallGreySSys,BigGreySmokeSys
DamageSmokeOffset=215,395,200
AIBuildThis=yes
Spyable=yes
ImmuneToPsionics=no

;; Exclusive unit: basic anti-infantry grub (temporary attack-dog art/voices).
[ZJTR_GRUB]
UIName=Name:ZJTR_GRUB
Name=White Grub
Image=DOG
NotHuman=yes
Category=Soldier
Primary=GoodTeeth
Secondary=VirtualScanner
NavalTargeting=6
Prerequisite=ZJTR_HIVE
LeadershipRating=7
CrushSound=InfantrySquish
Strength=110
Armor=none
ReselectIfLimboed=yes
RejoinTeamIfLimboed=yes
DefaultToGuardArea=yes
TechLevel=1
Pip=white
Sight=7
DetectDisguise=no
Speed=6
Owner=ZJTRCountry
RequiredHouses=ZJTRCountry
Cost=180
Soylent=90
Points=8
IsSelectableCombatant=yes
VoiceSelect=DogSelect
VoiceMove=DogMove
VoiceAttack=DogAttackCommand
VoiceFeedback=DogFear
VoiceSpecialAttack=DogMove
DieSound=DogDie
Locomotor={4A582744-9839-11d1-B709-00A024DDAFD1}
PhysicalSize=1
MovementZone=Infantry
ThreatPosed=15
ImmuneToRadiation=no
Bombable=yes
AllowedToStartInMultiplayer=no
Size=1
VeteranAbilities=STRONGER,FIREPOWER,ROF,SIGHT,FASTER,SCATTER
EliteAbilities=SELF_HEAL,STRONGER,FIREPOWER,ROF
ImmuneToPsionics=yes
IFVMode=0
Trainable=yes
Natural=yes
""".strip("\n")


def section_bounds(lines: list[str], section: str) -> tuple[int, int]:
    header = f"[{section}]".upper()
    start = next(
        (i for i, line in enumerate(lines) if line.strip().upper() == header),
        None,
    )
    if start is None:
        raise SystemExit(f"section [{section}] not found")
    end = next(
        (i for i in range(start + 1, len(lines)) if re.match(r"^\s*\[.+\]\s*$", lines[i])),
        len(lines),
    )
    return start, end


def strip_managed_block(lines: list[str]) -> tuple[list[str], int]:
    """Remove current/legacy managed tail blocks and stale registry rows."""
    out: list[str] = []
    in_block = False
    removed = 0
    for line in lines:
        if line.strip() in {MARK_HEAD, OLD_MARK_HEAD}:
            in_block = True
            removed += 1
            continue
        if in_block:
            continue
        match = re.fullmatch(r"\s*\d+\s*=\s*([^;\s]+).*", line)
        if match and match.group(1) in MANAGED_TYPES:
            removed += 1
            continue
        out.append(line)
    return out, removed


def rebuild_countries(lines: list[str]) -> list[str]:
    start, end = section_bounds(lines, "Countries")
    # Rebuild deterministically so playable countries precede the four
    # engine-only houses as required by Ares.
    return lines[: start + 1] + COUNTRY_ENTRIES + [""] + lines[end:]


def patch_gdi_side(lines: list[str]) -> list[str]:
    start, end = section_bounds(lines, "Sides")
    for i in range(start + 1, end):
        if not lines[i].strip().upper().startswith("GDI="):
            continue
        code, sep, comment = lines[i].partition(";")
        key, value = code.split("=", 1)
        members = [item.strip() for item in value.split(",") if item.strip()]
        members = [item for item in members if item != "ZJTRCountry"]
        members.append("ZJTRCountry")
        lines[i] = f"{key.strip()}={','.join(members)}" + (f";{comment}" if sep else "")
        return lines
    raise SystemExit("GDI= entry not found in [Sides]")


def append_registry(lines: list[str], section: str, entry: str) -> tuple[list[str], int]:
    start, end = section_bounds(lines, section)
    max_number = 0
    for line in lines[start + 1 : end]:
        match = re.match(r"^\s*(\d+)\s*=", line)
        if match:
            max_number = max(max_number, int(match.group(1)))
    number = max_number + 1
    insert_at = end
    while insert_at - 1 > start and not lines[insert_at - 1].strip():
        insert_at -= 1
    lines.insert(insert_at, f"{number}={entry}")
    return lines, number


def grant_allied_tree(lines: list[str]) -> tuple[list[str], int]:
    """Add the new country to objects already shared by all five Allied countries."""
    changed = 0
    for i, line in enumerate(lines):
        match = re.match(r"^(\s*Owner\s*=)([^;]*)(;.*)?$", line, re.IGNORECASE)
        if not match:
            continue
        owners = [item.strip() for item in match.group(2).split(",") if item.strip()]
        if not ALLIED_COUNTRIES.issubset(set(owners)) or "ZJTRCountry" in owners:
            continue
        position = owners.index("Alliance") + 1
        owners.insert(position, "ZJTRCountry")
        lines[i] = match.group(1) + ",".join(owners) + (match.group(3) or "")
        changed += 1
    return lines, changed


def inherit_allied_forbidden(lines: list[str]) -> tuple[list[str], int]:
    """Keep objects forbidden to every Allied country forbidden to ZJTR too."""
    changed = 0
    for i, line in enumerate(lines):
        match = re.match(r"^(\s*ForbiddenHouses\s*=)([^;]*)(;.*)?$", line, re.IGNORECASE)
        if not match:
            continue
        houses = [item.strip() for item in match.group(2).split(",") if item.strip()]
        if not ALLIED_COUNTRIES.issubset(set(houses)) or "ZJTRCountry" in houses:
            continue
        houses.append("ZJTRCountry")
        lines[i] = match.group(1) + ",".join(houses) + (match.group(3) or "")
        changed += 1
    return lines, changed


def add_generic_barracks(lines: list[str]) -> list[str]:
    for i, line in enumerate(lines):
        if not line.strip().lower().startswith("prerequisitebarracks="):
            continue
        code, sep, comment = line.partition(";")
        key, value = code.split("=", 1)
        items = [item.strip() for item in value.split(",") if item.strip()]
        if "ZJTR_HIVE" not in items:
            items.append("ZJTR_HIVE")
        lines[i] = f"{key}={','.join(items)}" + (f";{comment}" if sep else "")
        return lines
    raise SystemExit("PrerequisiteBarracks= entry not found")


def add_base_unit(lines: list[str]) -> list[str]:
    for i, line in enumerate(lines):
        if not line.strip().lower().startswith("baseunit="):
            continue
        code, sep, comment = line.partition(";")
        key, value = code.split("=", 1)
        items = [item.strip() for item in value.split(",") if item.strip()]
        if "ZJTR_MCV" not in items:
            items.append("ZJTR_MCV")
        lines[i] = f"{key}={','.join(items)}" + (f";{comment}" if sep else "")
        return lines
    raise SystemExit("BaseUnit= entry not found")


def add_build_const(lines: list[str]) -> list[str]:
    """Register the custom yard with the engine's construction-yard list."""
    start, end = section_bounds(lines, "AI")
    for i in range(start + 1, end):
        match = re.match(r"^(\s*BuildConst\s*=)([^;]*)(;.*)?$", lines[i], re.IGNORECASE)
        if not match:
            continue
        items = [item.strip() for item in match.group(2).split(",") if item.strip()]
        if "ZJTR_CYARD" not in items:
            items.append("ZJTR_CYARD")
        lines[i] = match.group(1) + ",".join(items) + (match.group(3) or "")
        return lines
    raise SystemExit("BuildConst= entry not found in [AI]")


def remove_owner(lines: list[str], section: str, house: str) -> list[str]:
    start, end = section_bounds(lines, section)
    for i in range(start + 1, end):
        match = re.match(r"^(\s*Owner\s*=)([^;]*)(;.*)?$", lines[i], re.IGNORECASE)
        if not match:
            continue
        owners = [item.strip() for item in match.group(2).split(",") if item.strip()]
        owners = [item for item in owners if item != house]
        lines[i] = match.group(1) + ",".join(owners) + (match.group(3) or "")
        return lines
    raise SystemExit(f"Owner= entry not found in [{section}]")


def use_generic_conyard(lines: list[str]) -> tuple[list[str], int]:
    """Make every literal Allied conyard prerequisite accept our custom yard."""
    changed = 0
    for i, line in enumerate(lines):
        match = re.match(r"^(\s*Prerequisite\s*=)([^;]*)(;.*)?$", line, re.IGNORECASE)
        if not match:
            continue
        items = [item.strip() for item in match.group(2).split(",") if item.strip()]
        replaced = ["ZJTRCONYARD" if item.upper() == "GACNST" else item for item in items]
        if replaced == items:
            continue
        lines[i] = match.group(1) + ",".join(replaced) + (match.group(3) or "")
        changed += 1
    return lines, changed


def render() -> tuple[str, dict[str, int]]:
    with open(PATH, "r", encoding="utf-8") as stream:
        lines = stream.read().splitlines()

    lines, removed = strip_managed_block(lines)
    lines = rebuild_countries(lines)
    lines = patch_gdi_side(lines)
    lines, inherited = grant_allied_tree(lines)
    lines, forbidden = inherit_allied_forbidden(lines)
    lines = remove_owner(lines, "AMCV", "ZJTRCountry")
    lines = remove_owner(lines, "GACNST", "ZJTRCountry")
    lines = add_generic_barracks(lines)
    lines = add_base_unit(lines)
    lines = add_build_const(lines)
    lines, conyard_prerequisites = use_generic_conyard(lines)
    lines, vehicle_number = append_registry(lines, "VehicleTypes", "ZJTR_MCV")
    lines, building_number = append_registry(lines, "BuildingTypes", "ZJTR_CYARD")
    lines, building_number = append_registry(lines, "BuildingTypes", "ZJTR_HIVE")
    lines, infantry_number = append_registry(lines, "InfantryTypes", "ZJTR_GRUB")

    while lines and not lines[-1].strip():
        lines.pop()
    lines.extend(["", "", MARK_HEAD, SECTION_BLOCK, ""])

    return "\n".join(lines) + "\n", {
        "removed": removed,
        "inherited": inherited,
        "forbidden": forbidden,
        "building": building_number,
        "vehicle": vehicle_number,
        "conyard_prerequisites": conyard_prerequisites,
        "infantry": infantry_number,
    }


def main() -> None:
    text, stats = render()
    if "--dry" in sys.argv:
        print(
            "dry-run: removed_old={removed}, allied_owner_lines={inherited}, "
            "allied_forbidden_lines={forbidden}, "
            "vehicle={vehicle}, building={building}, infantry={infantry}, "
            "conyard_prerequisites={conyard_prerequisites}".format(**stats)
        )
        return
    with open(PATH, "w", encoding="utf-8", newline="\n") as stream:
        stream.write(text)
    print(
        "OK: ZJTRCountry playable; ZJTR_MCV={vehicle}; ZJTR_HIVE={building}; "
        "ZJTR_GRUB={infantry}; conyard prerequisites={conyard_prerequisites}; "
        "Allied Owner lines patched={inherited}; Allied ForbiddenHouses lines "
        "patched={forbidden}; old entries removed={removed}".format(**stats)
    )


if __name__ == "__main__":
    main()
