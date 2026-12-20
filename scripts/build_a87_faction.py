# -*- coding: utf-8 -*-
"""Build the first complete A87 rules skeleton in mod/rulesmd.ini.

The generator migrates the runnable ZJTR precursor to the user-defined A87 IDs,
keeps the country ID stable for now, removes the inherited Allied object tree,
and creates the A87 base chain, factories, support buildings, recruit and weapon.
Existing game-tested ZJTRMCV/ZJTRCY art IDs are deliberately reused.

The operation is idempotent.  Run ``--dry`` to render and validate without
writing the generated file.
"""
from __future__ import annotations

import os
import re
import sys
from collections.abc import Iterable


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = os.path.join(ROOT, "mod", "rulesmd.ini")

MARK_HEAD = (
    ";; ==================== A87 faction "
    "(auto-managed by scripts/build_a87_faction.py) ===================="
)
LEGACY_MARKS = {
    ";; ==================== ZJTR White Grub faction "
    "(auto-managed by scripts/add_zjtr_country.py) ====================",
    ";; ==================== ZJTR Faction "
    "(auto-managed by scripts/add_zjtr_country.py) ====================",
}

COUNTRY = "ZJTRCountry"
LEGACY_TYPES = {
    "ZJTR_RANGER",
    "ZJTR_GUARD",
    "ZJTR_MCV",
    "ZJTR_CYARD",
    "ZJTR_HIVE",
    "ZJTR_GRUB",
}
A87_INFANTRY = (
    "A87N", "A87MINER", "A87MINERB", "A87MINERY", "A87ENGINEER", "A87BLUE", "A87YELLOW",
    # docs/update_a87_1010 rows 3-9. The broadcaster is A87DESO, not DESO: the
    # vanilla Soviet desolator section keeps its own ID and must not be shadowed.
    "A87DOG", "A87DESO", "A87SNIPE", "A87SPY", "A87IVAN", "A87TANY",
    # docs/sync-update section 7.2: the A87 prototype, a doubled-health /
    # half-damage Brute that hands out a card every tenth hit it takes.
    "A87PROTO",
)
# docs/sync-update section 2: the infantry build-tray order the player actually sees.
# The tray is NOT sorted by the registration order below - Phobos compares
# CameoPriority first (greater wins) and only then falls back to the vanilla
# AIBasePlanningSide / TechLevel / Cost / UIName chain, which is why the pre-0.8.37
# tray read sniper, dog, prototype, ivan, desolator, rifle, engineer.
A87_INFANTRY_CAMEO_PRIORITY = {
    "A87N": 12, "A87DOG": 11, "A87ENGINEER": 10, "A87PROTO": 9,
    "A87BLUE": 8, "A87YELLOW": 7, "A87SNIPE": 6, "A87DESO": 5,
    "A87IVAN": 4, "A87SPY": 3, "A87TANY": 2, "A87MINER": 1,
}
A87_VEHICLES = (
    "A87BASEM", "A87MM", "A87KC", "A87KUANG", "A87FC", "A87TY", "A87WX", "A87YZJ",
    # docs/update_a87_1010 rows 1-2.
    "A87YUN", "A87SUB",
)
A87_BUILDINGS = (
    "A87BASE",
    "A87POWER",
    "A87BARR",
    "A87GARA",
    "A87SHIP",
    "A87REPA",
    "A87RADAR",
    "A87LIBR",
    "A87BELIEF",
    "A87MMM",
    # docs/sync-update section 7.3: the deferred-cloning production centre, the
    # Soviet wall, the Soviet flak cannon and the A8 psychic administrator.
    "A87CLON", "A87WALL", "A87FLAK", "A87ADMIN",
    # docs/sync-update section 7.4: the red-dot signal device, the resonance coil
    # and the red-dot bomb silo with its damage-free super weapon.
    "A87DOT", "A87COIL", "A87REDBOMB",
    # docs/sync-update 7.5 item 32 (player, 0.8.46): the cartoonist, a lighthouse that
    # drops a crate inside its range every ten seconds.
    "A87CARTOON",
)
# Only these are treated as skirmish base cars. A87MM must never be a BaseUnit or
# the skirmish/AI start would deploy the mining factory as if it were an MCV.
A87_BASE_UNITS = ("A87BASEM",)
# docs/sync-update 7.5 item 21. The mutual-hostility pulse goes on every A87 techno,
# buildings included, because one section serves both owners - a neutral card is an
# A87BLUE instance owned by the Neutral house, so the switch cannot live on the house.
# The tick stays silent for a type with no primary weapon, which is what keeps the wall,
# the power plant and the ore refinery out of the sweep without anyone having to opt out.
A87_TECHNO_TYPES = frozenset(A87_INFANTRY) | frozenset(A87_VEHICLES) | frozenset(A87_BUILDINGS)
# docs/sync-update 7.5 item 22 (player, 2026-10-14): utility members whose primary weapon is a
# tool, not a gun - DefuseKit, MakeupKit, SHOVEL, IvanBomber - so the pulse must never send
# them at a neutral card. The tick's own "has a primary weapon" gate cannot tell those apart
# from a real gun, hence the exclusion lives here, in data, where the gate can pin it. Note the
# key drives both directions of the pulse, so a
# Neutral-owned instance of one of these types would also stop having its illegal building
# lock cleared; every neutral spawn table in this faction produces A87N / A87BLUE /
# A87YELLOW only, so nothing is affected in practice.
# 0.8.53 (player): the two graded miners join the miner, they are the same SHOVEL-carrying
# harvest tool with a bigger basket.
A87_NEUTRAL_HOSTILITY_EXEMPT = frozenset((
    "A87MINER", "A87MINERB", "A87MINERY", "A87ENGINEER", "A87SPY", "A87IVAN",
))
# 0.8.43 (player, 2026-10-17): neutral A87 cards must leave the faction's utility units alone -
# the engineer, the mining vehicle and its miner, the Tianyin tank and the spy. This reuses
# the 0.8.28 Ivan immunity instead of inventing a second mechanism: the key goes on the
# protected type and the three neutral card types are the barred attackers. Enforcement is
# already installed in two layers (automatic acquisition and manual fire refusal), so the
# only thing this list does is decide which types are protected. Combat units stay out on
# purpose - a neutral card still fights the rifleman, the cards and the tanks.
A87_NEUTRAL_IMMUNE_UTILITY = (
    "A87.NeutralImmune=yes",
    "A87.NeutralImmune.AttackerTypes=A87N,A87BLUE,A87YELLOW",
)

# The visual burst is looked up by ID in C++, so no weapon loads it implicitly.
A87_WARHEADS = ("A87RedDotBlast",)
SILO_ANIMS = tuple(f"A8SILO_{phase}{suffix}" for phase in "EFGH" for suffix in ("", "D"))
CLONE_ANIMS = ("A8CLON_A", "A8CLON_AD")
ADMIN_ANIMS = ("A8ADMIN_A", "A8ADMIN_AD")
BUILDING_ANIMS = SILO_ANIMS + CLONE_ANIMS + ADMIN_ANIMS + ("A8DOT_A", "A8DOT_D")
MANAGED_TYPES = LEGACY_TYPES | A87_TECHNO_TYPES | set(A87_WARHEADS) | set(BUILDING_ANIMS)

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
    f"10={COUNTRY}",
    "",
    "; Non-playable engine houses follow all Multiplay=yes countries.",
    "11=GDI",
    "12=Nod",
    "13=Neutral",
    "14=Special",
]


def section_bounds(lines: list[str], section: str) -> tuple[int, int]:
    header = f"[{section}]".upper()
    start = next((i for i, line in enumerate(lines) if line.strip().upper() == header), None)
    if start is None:
        raise SystemExit(f"section [{section}] not found")
    end = next(
        (i for i in range(start + 1, len(lines)) if re.match(r"^\s*\[.+\]\s*$", lines[i])),
        len(lines),
    )
    return start, end


def ensure_section(lines: list[str], section: str) -> None:
    header = f"[{section}]".upper()
    if any(line.strip().upper() == header for line in lines):
        return
    while lines and not lines[-1].strip():
        lines.pop()
    lines.extend(["", f"[{section}]", ""])


def strip_managed_content(lines: list[str]) -> tuple[list[str], int]:
    """Remove the old/new managed tail and all managed registry rows."""
    out: list[str] = []
    removed = 0
    in_tail = False
    markers = LEGACY_MARKS | {MARK_HEAD}
    for line in lines:
        if line.strip() in markers:
            in_tail = True
            removed += 1
            continue
        if in_tail:
            removed += 1
            continue
        match = re.fullmatch(r"\s*\d+\s*=\s*([^;\s]+).*", line)
        if match and match.group(1) in MANAGED_TYPES:
            removed += 1
            continue
        out.append(line)
    return out, removed


def rebuild_countries(lines: list[str]) -> list[str]:
    start, end = section_bounds(lines, "Countries")
    return lines[: start + 1] + COUNTRY_ENTRIES + [""] + lines[end:]


def patch_gdi_side(lines: list[str]) -> None:
    start, end = section_bounds(lines, "Sides")
    for index in range(start + 1, end):
        if not lines[index].strip().upper().startswith("GDI="):
            continue
        code, sep, comment = lines[index].partition(";")
        key, value = code.split("=", 1)
        members = [item.strip() for item in value.split(",") if item.strip()]
        members = [item for item in members if item != COUNTRY]
        members.append(COUNTRY)
        lines[index] = f"{key.strip()}={','.join(members)}" + (f";{comment}" if sep else "")
        return
    raise SystemExit("GDI= entry not found in [Sides]")


def clean_precursor_patches(lines: list[str]) -> int:
    """Remove precursor ownership and prerequisite substitutions from base rules."""
    changed = 0
    for index, line in enumerate(lines):
        restored = line.replace("ZJTRCONYARD", "GACNST")
        match = re.match(r"^(\s*(?:Owner|ForbiddenHouses)\s*=)([^;]*)(;.*)?$", restored, re.I)
        if match:
            values = [item.strip() for item in match.group(2).split(",") if item.strip()]
            filtered = [item for item in values if item != COUNTRY]
            restored = match.group(1) + ",".join(filtered) + (match.group(3) or "")
        if restored != line:
            lines[index] = restored
            changed += 1
    return changed


def set_csv_key(
    lines: list[str], section: str, key: str, remove: Iterable[str], append: Iterable[str]
) -> None:
    start, end = section_bounds(lines, section)
    remove_set = set(remove)
    for index in range(start + 1, end):
        match = re.match(rf"^(\s*{re.escape(key)}\s*=)([^;]*)(;.*)?$", lines[index], re.I)
        if not match:
            continue
        items = [item.strip() for item in match.group(2).split(",") if item.strip()]
        items = [item for item in items if item not in remove_set]
        for item in append:
            if item not in items:
                items.append(item)
        lines[index] = match.group(1) + ",".join(items) + (match.group(3) or "")
        return
    raise SystemExit(f"{key}= entry not found in [{section}]")


def upsert_key(lines: list[str], section: str, key: str, value: str) -> None:
    start, end = section_bounds(lines, section)
    for index in range(start + 1, end):
        if re.match(rf"^\s*{re.escape(key)}\s*=", lines[index], re.I):
            lines[index] = f"{key}={value}"
            return
    insert_at = end
    while insert_at > start + 1 and not lines[insert_at - 1].strip():
        insert_at -= 1
    lines.insert(insert_at, f"{key}={value}")


def remove_key(lines: list[str], section: str, key: str) -> None:
    start, end = section_bounds(lines, section)
    lines[start + 1 : end] = [
        line for line in lines[start + 1 : end]
        if not re.match(rf"^\s*{re.escape(key)}\s*=", line, re.I)
    ]


def append_registry(
    lines: list[str], section: str, entries: Iterable[str], *, before_comments: bool = False
) -> dict[str, int]:
    result: dict[str, int] = {}
    for entry in entries:
        start, end = section_bounds(lines, section)
        numbers = [
            int(match.group(1))
            for line in lines[start + 1 : end]
            if (match := re.match(r"^\s*(\d+)\s*=", line))
        ]
        number = max(numbers, default=-1) + 1
        insert_at = end
        while insert_at > start + 1:
            previous = lines[insert_at - 1].strip()
            if previous and not (before_comments and previous.startswith(";")):
                break
            insert_at -= 1
        lines.insert(insert_at, f"{number}={entry}")
        result[entry] = number
    return result


def clone_section(
    lines: list[str], source: str, target: str, overrides: dict[str, str],
    remove: Iterable[str] = (), extras: Iterable[str] = (),
) -> str:
    """Clone a proven vanilla rules section and replace selected key/value pairs."""
    start, end = section_bounds(lines, source)
    remove_set = {key.upper() for key in remove}
    normalized = {key.upper(): (key, value) for key, value in overrides.items()}
    written: set[str] = set()
    body: list[str] = [f"[{target}]"]
    for line in lines[start + 1 : end]:
        match = re.match(r"^\s*([^;=]+?)\s*=", line)
        if not match:
            body.append(line.rstrip())
            continue
        upper = match.group(1).strip().upper()
        if upper in remove_set:
            continue
        if upper in normalized:
            if upper not in written:
                key, value = normalized[upper]
                body.append(f"{key}={value}")
                written.add(upper)
            continue
        body.append(line.rstrip())
    # Drop blank/comment lines trailing the last real key so a clone never carries
    # the source section's "next unit" banner comment into the new section body.
    while body and (not body[-1].strip() or body[-1].lstrip().startswith(";")):
        body.pop()
    for upper, (key, value) in normalized.items():
        if upper not in written:
            body.append(f"{key}={value}")
    body.extend(extras)
    while body and not body[-1].strip():
        body.pop()
    return "\n".join(body)


def build_sections(lines: list[str]) -> str:
    owner = COUNTRY
    common = {"Owner": owner, "RequiredHouses": owner, "AIBasePlanningSide": "0"}
    blocks = [
        """;; A87 keeps the established country ID while the object tree uses final A87 IDs.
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
File.Flag=zjtri.pcx
File.LoadScreen=ls800zjtr.shp
File.LoadScreenPAL=mplszjtr.pal
LoadScreenText.Name=Name:ZJTRCountry
LoadScreenText.SpecialName=Name:A87PROTO
LoadScreenText.Brief=LoadBrief:ZJTRCountry
LoadScreenText.Color=AlliedLoad""",
        clone_section(
            lines, "AMCV", "A87BASEM",
            {
                "UIName": "Name:A87BASEM", "Name": "A87 Mobile Construction Vehicle",
                "Image": "ZJTRMCV", "Prerequisite": "A87GARA,A87REPA",
                "Strength": "1000", "Armor": "heavy", "DeploysInto": "A87BASE",
                "TechLevel": "10", "Sight": "8", "Speed": "4", "Cost": "3000",
                "Soylent": "3000", "CrateGoodie": "no", **common,
            },
            remove=("Upgrades",),
            # 0.8.44 (player): the MCV joins the neutral-immunity utility set - neutral
            # A87 cards must not attack the faction's base vehicle in its mobile form
            # (the deployed A87BASE yard is already covered by the building rule).
            extras=("A87.MemberValue=0", "A87.GroupCombat=no",
                    *A87_NEUTRAL_IMMUNE_UTILITY),
        ),
        clone_section(
            lines, "GACNST", "A87BASE",
            {
                "UIName": "Name:A87BASE", "Name": "A87 Construction Yard",
                "Image": "ZJTRCY", "Strength": "1000", "Armor": "concrete",
                "TechLevel": "-1", "Factory": "BuildingType", "UndeploysInto": "A87BASEM",
                "Sight": "10", "Cost": "3000", "Power": "0", **common,
            },
            remove=("Prerequisite",),
        ),
        clone_section(
            lines, "GAPOWR", "A87POWER",
            {
                "UIName": "Name:A87POWER", "Name": "A87 Power Plant", "Image": "GAPOWR",
                "Prerequisite": "A87BUILD", "Strength": "750", "Armor": "wood",
                "TechLevel": "1", "Sight": "4", "Cost": "800", "Power": "200", **common,
            },
            remove=("Upgrades",),
        ),
        clone_section(
            lines, "GAPILE", "A87BARR",
            {
                "UIName": "Name:A87BARR", "Name": "A87 Barracks", "Image": "GAPILE",
                "Prerequisite": "A87BUILD,A87POWER", "Strength": "500", "Armor": "steel",
                "Factory": "InfantryType", "TechLevel": "2", "Sight": "5", "Cost": "500",
                "Power": "-10", **common,
            },
        ),
        clone_section(
            lines, "GAWEAP", "A87GARA",
            {
                "UIName": "Name:A87GARA", "Name": "A87 Vehicle Factory", "Image": "GAWEAP",
                "Prerequisite": "A87BUILD,A87POWER,A87BARR", "Strength": "1000", "Armor": "wood",
                "Factory": "UnitType", "TechLevel": "2", "Sight": "4", "Cost": "2000",
                "Power": "-25", **common,
            },
        ),
        clone_section(
            lines, "GAYARD", "A87SHIP",
            {
                "UIName": "Name:A87SHIP", "Name": "A87 Naval Shipyard", "Image": "GAYARD",
                "Prerequisite": "A87BUILD,A87POWER,A87BARR", "Strength": "1500",
                "Armor": "concrete", "Factory": "UnitType", "TechLevel": "4", "Sight": "10",
                "Cost": "1000", "Power": "-25", **common,
            },
        ),
        # 0.8.42 (player): TechLevel 15 hid the depot from every real game. The skirmish tech
        # level tops out at 10, so "15" never meant "late game", it meant "never": the depot
        # had no sidebar icon, and A87BASEM - whose Prerequisite names A87REPA - was locked
        # behind it, which is exactly the pair player reported as unbuildable. 6 is the vanilla
        # GADEPT's own level, so the depot keeps its place in the tree (conyard + war factory).
        clone_section(
            lines, "GADEPT", "A87REPA",
            {
                "UIName": "Name:A87REPA", "Name": "A87 Repair Depot", "Image": "GADEPT",
                "Prerequisite": "A87BUILD,A87GARA", "Strength": "1200", "Armor": "wood",
                "TechLevel": "6", "Sight": "5", "Cost": "800", "Power": "-25", **common,
            },
        ),
        clone_section(
            lines, "NARADR", "A87RADAR",
            {
                "UIName": "Name:A87RADAR", "Name": "A87 Radar", "Image": "GAAIRC",
                "Prerequisite": "A87BUILD,A87GARA", "Strength": "1000", "Armor": "wood",
                "TechLevel": "3", "Sight": "10", "Cost": "1000", "Power": "-50",
                "Radar": "yes", **common,
            },
            remove=("SpyEffect.Custom", "SuperWeapon"),
        ),
        clone_section(
            lines, "GATECH", "A87LIBR",
            {
                "UIName": "Name:A87LIBR", "Name": "A87 Combat Laboratory", "Image": "GATECH",
                "Prerequisite": "A87BUILD,A87GARA,A87RADAR", "Strength": "500", "Armor": "wood",
                "TechLevel": "8", "Sight": "6", "Cost": "2000", "Power": "-100", **common,
            },
            remove=("SuperWeapon",),
        ),
        # The A8 statue: an Allied pill box that shares health with its neighbours.
        # It inherits GAPILL's 2x2 footprint (Adjacent=4), its crewed=false shape and
        # its uncapturable rule, but the gun becomes [A87PillGun] at half damage and
        # IsBaseDefense stays off so the AI still does not treat a health-sharing
        # statue as a wall worth hiding behind. AntiInfantry/AntiArmor/AntiAir keep
        # GAPILL's own values now that it can actually shoot, and the statue is no
        # longer pinned to CanPassiveAquire=no / CanRetaliate=no, so it fights back
        # like the pill box it now looks like.
        clone_section(
            lines, "GAPILL", "A87BELIEF",
            {
                "UIName": "Name:A87BELIEF", "Name": "A8 Statue", "Image": "GAPILL",
                "Prerequisite": "A87BASE,A87POWER", "Strength": "1200", "Armor": "steel",
                "TechLevel": "2", "Sight": "10", "Cost": "500", "Power": "-50", **common,
                "ThreatPosed": "0", "IsBaseDefense": "no", "Primary": "A87PillGun",
            },
            # 0.8.46 (player): the statue no longer groups anything. The whole
            # A87.Grouping.* key block (Enabled/Range/Capacity/Trigger/Algorithm/
            # HealthMode/HealthInterval/SafeZone) is gone, which parks the placement
            # clustering, the periodic health-equalizing pulse and the cross-group safe
            # zone all at once - they were all keyed off the group memberships this
            # block used to create. The runtime code stays but nothing consumes it,
            # same dormancy pattern as 0.8.40's retired admin weapon.
            #
            # 0.8.47 (player): the health part comes back WITHOUT groups, modelled on the
            # resonance coil - every Interval frames the statue re-reads its Range and
            # equalizes the health ratios of whoever stands inside (pool-conserving,
            # the same maths the 0.8.36 playtest validated). No formation record, no
            # safe zone, no cross-group combat - sharing is purely spatial.
            extras=(
                "A87.HealthShare.Enabled=yes",
                "A87.HealthShare.Interval=450",
                "A87.HealthShare.Range=10",
            ),
        ),
        clone_section(
            lines, "E1", "A87N",
            {
                # The recruit wears the A87 helmet variant of the GI sprite:
                # scripts/build_a87n_infantry.py stamps a steel dome, two antennae
                # and a green signal lamp onto every action frame of gi.shp, and
                # writes mod/a87n.shp. Frame order is untouched, so artmd.ini
                # points [A87N] at the stock GISequence.
                "UIName": "Name:A87N", "Name": "A87 Recruit", "Image": "A87N",
                "Primary": "Crash", "Prerequisite": "A87BARR", "Strength": "200",
                "Armor": "none", "TechLevel": "1", "Sight": "4", "Speed": "4",
                "Cost": "200", "Soylent": "100", "Owner": owner, "RequiredHouses": owner,
                # Fortress crew: occupy A87MMM and ride A87MM's open top, firing Crash.
                # OpenTransportWeapon=0 means "use Primary", so both forms share a weapon.
                "Occupier": "yes", "OccupyWeapon": "Crash", "EliteOccupyWeapon": "Crash",
                "OpenTransportWeapon": "0",
            },
            remove=(
                "Secondary", "ElitePrimary", "EliteSecondary",
                "Deployer", "DeployFire", "DeploySound", "UndeploySound",
            ),
            # MemberValue is a dormant leftover of the retired grouping feature (0.8.46):
            # nothing consumes it any more. GroupCombat deliberately stays "no" - 0.8.46
            # cancelled the cross-group attack permission, and with it the paired engine
            # switch AttackFriendlies. Convertible marks A87N as the infantry the mining
            # factory may turn into a managed miner, and MinerType names which miner that
            # is: the recruit keeps the basic A87MINER (0.8.53 makes the key explicit for
            # all three convertible types so the mapping is data, not a code table).
            extras=(
                "A87.MemberValue=1", "A87.GroupCombat=no",
                "A87.MiningFactory.Convertible=yes",
                "A87.MiningFactory.MinerType=A87MINER",
            ),
        ),
        clone_section(
            lines, "SLAV", "A87MINER",
            {
                "UIName": "Name:A87MINER", "Name": "A87 Miner", "Image": "A87MINER",
                "Slaved": "yes", "Strength": "125", "Armor": "none", "TechLevel": "-1",
                "Sight": "5", "Speed": "3", "Owner": owner, "RequiredHouses": owner,
                "Cost": "10", "Storage": "4", "HarvestRate": "150",
            },
            # TechLevel=-1 keeps the miner out of every production list; it only ever
            # exists as a SlaveManager node spawned by an A87 mining factory.
            extras=("A87.MemberValue=0", "A87.GroupCombat=no",
                    *A87_NEUTRAL_IMMUNE_UTILITY),
        ),
        # 0.8.53 (player, docs/sync-update 7.5 item 37): the graded miners a blue or a yellow
        # card turns into. Both are the shipped A87MINER with a bigger basket and the same
        # 150-frame pickup cadence, which is the whole efficiency story for a slave miner -
        # one delivery is worth Storage x the ore's cell value, so 8 and 14 are exactly the
        # 2x and 3.5x the design asked for against the recruit's 4. HarvestRate stays at the
        # basic value on purpose: shortening it too would compound the gain (2.5x / 5x), and
        # the design quote was about the multiple, not about two knobs.
        # Not buildable (TechLevel=-1), not produced by anything: they only exist as
        # SlaveManager nodes paid out by MiningFactoryTick. Same neutral protection as the
        # basic miner, since they are the same harvest tool.
        clone_section(
            lines, "SLAV", "A87MINERB",
            {
                "UIName": "Name:A87MINERB", "Name": "A87 Miner Blue", "Image": "A87MINERB",
                "Slaved": "yes", "Strength": "125", "Armor": "none", "TechLevel": "-1",
                "Sight": "5", "Speed": "3", "Owner": owner, "RequiredHouses": owner,
                "Cost": "10", "Storage": "8", "HarvestRate": "150",
            },
            extras=("A87.MemberValue=0", "A87.GroupCombat=no",
                    *A87_NEUTRAL_IMMUNE_UTILITY),
        ),
        clone_section(
            lines, "SLAV", "A87MINERY",
            {
                "UIName": "Name:A87MINERY", "Name": "A87 Miner Yellow", "Image": "A87MINERY",
                "Slaved": "yes", "Strength": "125", "Armor": "none", "TechLevel": "-1",
                "Sight": "5", "Speed": "3", "Owner": owner, "RequiredHouses": owner,
                "Cost": "10", "Storage": "14", "HarvestRate": "150",
            },
            extras=("A87.MemberValue=0", "A87.GroupCombat=no",
                    *A87_NEUTRAL_IMMUNE_UTILITY),
        ),
        clone_section(
            lines, "SMIN", "A87MM",
            {
                "UIName": "Name:A87MM", "Name": "A87 Mining Factory Mobile", "Image": "A8BBQ",
                "Prerequisite": "A87GARA", "Strength": "3000", "Armor": "medium",
                "TechLevel": "1", "Sight": "4", "Speed": "2", "Owner": owner,
                "RequiredHouses": owner, "Cost": "1750", "Soylent": "1750",
                # Five of the 20 slots start filled. Direct construction starts
                # empty, while deploying the truck preserves its existing roster.
                "DeploysInto": "A87MMM", "Enslaves": "A87MINER", "SlavesNumber": "5",
                "SlaveRegenRate": "500", "SlaveReloadRate": "25",
                "ResourceGatherer": "yes", "ResourceDestination": "yes",
                "OpenTopped": "yes", "Passengers": "15", "SizeLimit": "1",
                "PipScale": "Passengers",
            },
            # The mobile form is a fortress, not a gunship: strip the inherited Yuri
            # 20mm so its only firepower is the A87N crew firing from the open top.
            remove=(
                "Primary", "ElitePrimary", "Secondary", "EliteSecondary",
                "Turret", "OpportunityFire",
            ),
            extras=(
                "A87.MemberValue=0", "A87.GroupCombat=no",
                "A87.MiningFactory.Enabled=yes",
                "A87.MiningFactory.FortressCapacity=15",
                "A87.MiningFactory.MaxMiners=20",
                *A87_NEUTRAL_IMMUNE_UTILITY,
            ),
        ),
        clone_section(
            lines, "YAREFN", "A87MMM",
            {
                "UIName": "Name:A87MMM", "Name": "A87 Mining Factory", "Image": "A8STALL",
                "BuildCat": "Resource", "Prerequisite": "A87BUILD,A87POWER",
                "Strength": "3000", "Armor": "medium", "TechLevel": "1", "Sight": "6",
                "Owner": owner, "RequiredHouses": owner, "AIBasePlanningSide": "0",
                "Cost": "1750", "Soylent": "1750", "Power": "0",
                "UndeploysInto": "A87MM", "Enslaves": "A87MINER", "SlavesNumber": "5",
                "SlaveRegenRate": "500", "SlaveReloadRate": "25",
                "ResourceGatherer": "yes", "ResourceDestination": "yes",
                "CanBeOccupied": "yes", "MaxNumberOccupants": "15",
                # 0.8.53 (player, docs/sync-update 7.5 item 38): the deployed factory now owns
                # a gun of its own - [A87GarrisonGun] against ground, [A87GarrisonAA]
                # against air, which is the shipped [FLAKT] shape (Primary ground,
                # Secondary air, and the engine routes airborne targets to the weapon whose
                # projectile can reach them). MiningFactoryTick's GarrisonGunTick re-values
                # every shot as the sum of what the garrison could shoot on its own, so the
                # gun is inert while the building is empty (floor multiplier -> 0 damage).
                # CanOccupyFire is gone with it: the per-occupant garrison shots and one
                # synthetic sum-shot would be the same damage counted twice.
                "Primary": "A87GarrisonGun", "Secondary": "A87GarrisonAA",
            },
            # Same fortress rule as the mobile form, plus the voxel turret art keys so
            # no ghost SMIN turret renders on the deployed building. The 20mm gun YAREFN
            # carries by default is replaced, not inherited, hence Primary/Secondary leave
            # the strip list while their elite twins and the turret stay off.
            remove=(
                "ElitePrimary", "EliteSecondary", "Turret",
                "TurretAnim", "TurretAnimIsVoxel", "TurretAnimX", "TurretAnimY",
                "TurretAnimZAdjust",
            ),
            extras=(
                "A87.MiningFactory.Enabled=yes",
                "A87.MiningFactory.FortressCapacity=15",
                "A87.MiningFactory.MaxMiners=20",
            ),
        ),
        clone_section(
            lines, "NACLON", "A87CLON",
            {
                "UIName": "Name:A87CLON", "Name": "A87 Production Center",
                "Image": "A8CLON", "Prerequisite": "A87BUILD,A87LIBR",
                "Strength": "1000", "Armor": "wood", "TechLevel": "9", "Sight": "5",
                "Power": "-200", "Cost": "2500", **common,
                # Engine-side cloning is switched off on purpose. Vanilla would make
                # the free copy appear the moment its twin leaves the barracks; the
                # A87 extension records that copy instead and pays the whole buffer
                # out when this building is destroyed or sold. YuriBarracks is off
                # with it so no second infantry-production path opens either.
                "Cloning": "no", "YuriBarracks": "no",
            },
            extras=(
                "A87.DeferredCloning.Enabled=yes",
                "A87.DeferredCloning.Rank=1",
                "A87.DeferredCloning.Neutral=yes",
            ),
        ),
        clone_section(
            lines, "NAWALL", "A87WALL",
            {
                "UIName": "Name:A87WALL", "Name": "A87 Wall", "Image": "NAWALL",
                "Prerequisite": "A87BARR", "Strength": "300", "Armor": "concrete",
                "TechLevel": "1", "Sight": "1", "Cost": "100", **common,
            },
        ),
        clone_section(
            lines, "NAFLAK", "A87FLAK",
            {
                "UIName": "Name:A87FLAK", "Name": "A87 Flak Cannon",
                "Image": "NAFLAK", "Prerequisite": "A87BUILD,A87BARR",
                "Strength": "900", "Armor": "steel", "TechLevel": "4", "Sight": "5",
                "Power": "-50", "Cost": "1000", **common,
            },
        ),
        clone_section(
            lines, "YAPSYT", "A87ADMIN",
            {
                "UIName": "Name:A87ADMIN", "Name": "A8 Admin", "Image": "A8ADMIN",
                "Prerequisite": "A87BUILD,A87RADAR",
                "Strength": "455", "Armor": "steel", "TechLevel": "7", "Sight": "5",
                "Power": "100", "Cost": "1500", **common,
            },
            # 0.8.40 (docs/sync-update 7.5 item 25, player): the tower no longer mind-controls.
            # Primary goes, so it neither auto-acquires nor establishes a link again; what is
            # left of its old job is the on-placement conversion below, which no longer needs
            # a weapon at all. Powered goes with it: the tower is now a power *source*, and a
            # source that shuts down in a brownout could never bring the base back up.
            remove=("Primary", "Powered"),
            extras=(
                # Half of A87POWER's 200. PoweredSpecial is what the four shipped power
                # plants carry and nothing else does, so a positive Power alone is not the
                # whole story of "this building supplies power".
                "PoweredSpecial=yes",
                # 0.8.37's target filter. Inert while the tower has no weapon; kept because
                # the whole active-control feature is commented out rather than deleted, so
                # one line brings it back.
                "A87.MindControlA87Only=yes",
                # 0.8.39 (docs/sync-update section 7.5 item 23): a freshly placed admin
                # converts nearby neutral A87 objects. The radius is pinned here rather
                # than left at 0 because 0 used to mean "follow the tower's mind-control
                # weapon", and that weapon is gone as of 0.8.40 - left at 0 the radius would
                # silently collapse to the tower's Sight of 5. Delay stays at the code
                # default: it exists for the scenario-load ordering problem, not for feel.
                "A87.AdminOnBuild.Enabled=yes",
                "A87.AdminOnBuild.Range=12",
                "A87.AdminOnBuild.Types=" + ",".join(A87_INFANTRY + A87_VEHICLES + A87_BUILDINGS),
            ),
        ),
        clone_section(
            lines, "CASANF16", "A87CARTOON",
            {
                "UIName": "Name:A87CARTOON", "Name": "A8 Cartoonist",
                # Player 2026-10-17 (0.8.46): looks like the San Francisco Alcatraz
                # lighthouse. Everything the user did not pin down follows the A8
                # statue: same cost, strength, armor, sight, tech level, power and
                # prerequisite - only the art chain differs, and the civilian
                # source's own stats (1000/wood/sight 6/TechLevel -1) are NOT
                # inherited. The studio has its own artwork and rubble frames.
                "Image": "A8STUDIO", "BuildCat": "Combat",
                "Prerequisite": "A87BASE,A87POWER", "Strength": "1200",
                "Armor": "steel", "TechLevel": "2", "Sight": "10",
                "Cost": "500", "Power": "-50", **common,
            },
            # The civilian prop carries keys that make sense only for an
            # unbuildable map decoration: it is not significant, not part of any
            # base and not repairable. A player-built faction building must shed
            # all three.
            remove=("Insignificant", "BaseNormal", "ClickRepairable"),
            extras=(
                "A87.MemberValue=0", "A87.GroupCombat=no",
                "AutoDeath.Behavior=kill", "AutoDeath.AfterDelay=1500",
                # Money is the vanilla branch of the studio's pickup roll.
                "A87.CrateSpawner.Enabled=yes",
                "A87.CrateSpawner.Interval=150",
                "A87.CrateSpawner.Range=10",
                "A87.CrateSpawner.Kind=0",
                # 0.8.52 (player 2026-10-19): without a cap the spawner walks the
                # map up to the engine's own hard ceiling (CrateRules
                # CrateMaximum = 255) and then spins forever on failures. Only
                # MaxLive crates of this building's own making may sit
                # uncollected at once; one picked up frees one slot.
                "A87.CrateSpawner.MaxLive=5",
            ),
        ),
        clone_section(
            lines, "NAPSIS", "A87DOT",
            {
                "UIName": "Name:A87DOT", "Name": "A87 Red Dot Signal",
                "Image": "A8DOT", "BuildCat": "Combat",
                "Prerequisite": "A87BUILD,A87RADAR",
                "Strength": "3000", "Armor": "wood", "TechLevel": "6", "Sight": "10",
                "Power": "-50", "Cost": "1000",
                # player 2026-10-17: the signal device may be planted beside an enemy or an
                # allied base, i.e. outside the owner's own build ring. The engine key for
                # that is Adjacent - Westwood's own comment in this file reads
                # "Adjacent = distance allowed to place from other buildings (def=1)"
                # (rulesmd.ini header, line ~3665) - so a large value turns the "must touch
                # my own base" rule off for this one building. PlaceAnywhere=yes was tried
                # first and does NOT do it: measured live, the ghost stayed red at exactly
                # the same cells another A87 building was refused (docs/105).
                "Adjacent": "200",
                # Overridden so the clone does not drag NAPSIS's stale "this is the
                # new radar" note along with it.
                "AIBuildThis": "yes", **common,
            },
            # NAPSIS is Yuri's radar, so the clone would otherwise hand A87 a second
            # radar and Yuri's Psychic Reveal. The signal device only needs the art
            # and the sensor block; A87RADAR keeps owning the radar role.
            remove=("Radar", "SuperWeapon"),
            extras=(
                "A87.NeutralLure.Enabled=yes",
                "A87.NeutralLure.Interval=75",
            ),
        ),
        clone_section(
            lines, "TESLA", "A87COIL",
            {
                "UIName": "Name:A87COIL", "Name": "A87 Resonance Coil",
                "Image": "NATSLA", "Prerequisite": "A87BUILD,A87POWER,A87RADAR",
                "Primary": "A87CoilBolt", "Secondary": "A87OPCoilBolt",
                "Strength": "600", "Armor": "steel", "TechLevel": "5", "Sight": "8",
                "Power": "-75", "Cost": "1500", **common,
            },
            extras=(
                "A87.Resonance.Enabled=yes",
                "A87.Resonance.Interval=450",
                "A87.Resonance.Range=7",
            ),
        ),
        clone_section(
            lines, "NAMISL", "A87REDBOMB",
            {
                "UIName": "Name:A87REDBOMB", "Name": "A87 Red Dot Bomb Silo",
                "Image": "A8SILO", "SuperWeapon": "A87RedDotSpecial",
                "Prerequisite": "A87BUILD,A87LIBR",
                "Strength": "1000", "Armor": "concrete", "TechLevel": "10",
                "Sight": "4", "Power": "-200", "Cost": "5000", **common,
            },
            # The shipped silo damages itself when it launches. The red-dot bomb is
            # a utility weapon, so that self-damage is dropped; NukeSilo is kept so
            # the building still behaves and animates like a silo.
            remove=("DamageSelf",),
        ),
        clone_section(
            lines, "YENGINEER", "A87ENGINEER",
            {
                "UIName": "Name:A87ENGINEER", "Name": "A87 Engineer", "Image": "A87ENGINEER",
                # docs/update_a87_1010 row 4: the barracks, not the vehicle factory.
                "Prerequisite": "A87BARR", "Strength": "75", "Armor": "none",
                "TechLevel": "1", "Sight": "4", "Speed": "4", "Cost": "500",
                "Owner": owner, "RequiredHouses": owner,
            },
            remove=("ForbiddenHouses",),
            extras=("A87.MemberValue=1", "A87.GroupCombat=no",
                    *A87_NEUTRAL_IMMUNE_UTILITY),
        ),
        clone_section(
            lines, "YTNK", "A87KC",
            {
                "UIName": "Name:A87KC", "Name": "A87 Kongchuan Tank", "Image": "YTNK",
                # 0.8.37 (docs/sync-update section 3): the lab requirement moved from
                # the cheap 600-dollar anti-air scanner to the 1200-dollar swap tank.
                "Prerequisite": "A87GARA", "Strength": "210", "Armor": "light",
                "TechLevel": "4", "Sight": "10", "Speed": "6", "Cost": "600",
                "Soylent": "600", "Owner": owner, "RequiredHouses": owner,
            },
            extras=("A87.MemberValue=3", "A87.GroupCombat=no"),
        ),
        clone_section(
            lines, "LTNK", "A87KUANG",
            {
                "UIName": "Name:A87KUANG", "Name": "A87 Kuangchuan Tank", "Image": "LTNK",
                "Prerequisite": "A87GARA", "Primary": "A87ATGUN",
                "ElitePrimary": "A87ATGUN", "Strength": "250", "Armor": "heavy",
                "TechLevel": "2", "Sight": "8", "Speed": "7", "Cost": "800",
                "Soylent": "800", "Owner": owner, "RequiredHouses": owner,
            },
            extras=(
                "A87.MemberValue=3", "A87.GroupCombat=no",
                "A87.SpawnOnDeath.Types=A87BLUE",
                "A87.SpawnOnDeath.Counts.Rookie=1",
                "A87.SpawnOnDeath.Counts.Veteran=3",
                "A87.SpawnOnDeath.Counts.Elite=5",
                # 0.8.37 (docs/sync-update section 3/6): the kill spawn is gone
                # entirely - A87.SpawnOnKill.* was this type's only user of the
                # "spawn at the victim's own cell" path, so no type asks for it now.
                # The death drop stays 1/3/5 blue cards by rank but belongs to the
                # player, which is what Neutral=no means here.
                "A87.SpawnOnDeath.Neutral=no", "A87.SpawnOnDeath.Aggressive=no",
            ),
        ),
        clone_section(
            lines, "E1", "A87BLUE",
            {
                # TechLevel is 1, not -1: docs/update_a87_1010 row 7 wants the spy to
                # *unlock* blue/yellow production, and a -1 type can never become
                # buildable at runtime. A87.SpyUnlock.Required is what actually holds
                # it back, per house, until an A87 spy infiltrates an enemy barracks.
                "UIName": "Name:A87BLUE", "Name": "Blue Card A87", "Image": "A87BLUE",
                "Primary": "A87BlueCrash", "Strength": "400", "Armor": "none",
                "TechLevel": "1", "Sight": "5", "Speed": "5", "Cost": "0",
                "Soylent": "0", "Prerequisite": "A87BARR", "Owner": owner,
                "RequiredHouses": owner,
                "AllowedToStartInMultiplayer": "no", "CanPassiveAquire": "yes",
                "CanRetaliate": "yes",
            },
            remove=(
                "Secondary", "ElitePrimary", "EliteSecondary", "Occupier",
                "OccupyWeapon", "EliteOccupyWeapon", "OpenTransportWeapon", "Deployer",
                "DeployFire", "DeploySound", "UndeploySound",
            ),
            # 0.8.53 (player): the cards convert into their own graded miner.
            # 0.8.53 follow-up (player's "cards cannot enter the mining factory"): they must
            # also be able to *garrison* it. Whether an infantry may enter an
            # occupation-capable building is decided by the stock rule the Phobos click
            # path itself reads - CanBeOccupied and (Occupier or Assaulter) - and the E1
            # clone these two are built from had its occupy family stripped, so only the
            # recruit could board. Restoring the family with the cards' own weapons also
            # makes them count into A87MMM's garrison sum once the 20-miner roster is
            # full, which is what the 0.8.53 gun was designed to add up.
            extras=(
                "A87.MemberValue=1", "A87.GroupCombat=no",
                "A87.SpyUnlock.Required=yes",
                "Occupier=yes", "OccupyWeapon=A87BlueCrash",
                "EliteOccupyWeapon=A87BlueCrash", "OpenTransportWeapon=0",
                "A87.MiningFactory.Convertible=yes",
                "A87.MiningFactory.MinerType=A87MINERB",
            ),
        ),
        clone_section(
            lines, "E1", "A87YELLOW",
            {
                "UIName": "Name:A87YELLOW", "Name": "Yellow Card A87", "Image": "A87YELLOW",
                "Primary": "A87YellowCrash", "Strength": "600", "Armor": "none",
                "TechLevel": "1", "Sight": "6", "Speed": "6", "Cost": "0",
                "Soylent": "0", "Prerequisite": "A87BARR", "Owner": owner,
                "RequiredHouses": owner,
                "AllowedToStartInMultiplayer": "no", "CanPassiveAquire": "yes",
                "CanRetaliate": "yes",
            },
            remove=(
                "Secondary", "ElitePrimary", "EliteSecondary", "Occupier",
                "OccupyWeapon", "EliteOccupyWeapon", "OpenTransportWeapon", "Deployer",
                "DeployFire", "DeploySound", "UndeploySound",
            ),
            # 0.8.53 (player, docs/sync-update 7.5 item 37): a yellow card is worth a miner
            # of its own grade. The occupy family is restored with it (see A87BLUE) so the
            # player can also garrison the deployed factory with a yellow card; the strip
            # list below still has to name those four keys - remove only suppresses the
            # E1 values the clone would otherwise inherit, and the extras carry the A87
            # ones, so writing them in both places is deliberate, not a contradiction.
            extras=(
                "A87.MemberValue=1", "A87.GroupCombat=no",
                "A87.SpyUnlock.Required=yes",
                "Occupier=yes", "OccupyWeapon=A87YellowCrash",
                "EliteOccupyWeapon=A87YellowCrash", "OpenTransportWeapon=0",
                "A87.MiningFactory.Convertible=yes",
                "A87.MiningFactory.MinerType=A87MINERY",
            ),
        ),
        clone_section(
            lines, "TTNK", "A87FC",
            {
                # Rebased onto the Soviet Tesla Tank (docs/36). Its electric-bolt primary has
                # a normal Verses table, so the engine acquires and fires at ground vehicles
                # the way any Soviet tank does. The former Magnetron clone carried an
                # all-zero-Verses magnetic beam, which meant ground targets were never
                # acquired at all and the position swap could not trigger.
                "UIName": "Name:A87FC", "Name": "A87 Fanchuan Tank", "Image": "TTNK",
                # 0.8.37: the lab requirement moved here from A87KC - the swap tank is
                # the advanced one of the pair.
                "Prerequisite": "A87GARA,A87LIBR",
                "Primary": "A87TankBolt", "ElitePrimary": "A87TankBoltE",
                "Secondary": "MagneShake",
                "VoiceSecondaryWeaponAttack": "MagnetronMagneShakeVoice",
                "Strength": "300", "Armor": "heavy", "TechLevel": "10", "Sight": "8",
                "Speed": "6", "Cost": "1200", "Soylent": "1200", "Owner": owner,
                "RequiredHouses": owner,
            },
            extras=(
                "A87.MemberValue=5", "A87.GroupCombat=no", "A87.PositionSwap=yes",
            ),
        ),
        clone_section(
            lines, "HTK", "A87TY",
            {
                "UIName": "Name:A87TY", "Name": "A87 Tianyin Tank", "Image": "HTK",
                "Prerequisite": "A87GARA", "Strength": "50", "Armor": "heavy",
                "TechLevel": "3", "Sight": "8", "Speed": "10", "Cost": "400",
                "Soylent": "400", "Owner": owner, "RequiredHouses": owner,
            },
            remove=(
                "PipScale", "Passengers", "SizeLimit", "EnterTransportSound",
                "LeaveTransportSound",
            ),
            extras=(
                "A87.MemberValue=5", "A87.GroupCombat=no",
                "A87.SpawnOnDeath.Types=A87BLUE,A87YELLOW",
                "A87.SpawnOnDeath.Counts.Rookie=8,2",
                "A87.SpawnOnDeath.Counts.Veteran=8,2",
                "A87.SpawnOnDeath.Counts.Elite=8,2",
                "A87.SpawnOnDeath.Neutral=yes", "A87.SpawnOnDeath.Aggressive=no",
                *A87_NEUTRAL_IMMUNE_UTILITY,
            ),
        ),
        clone_section(
            lines, "APOC", "A87WX",
            {
                "UIName": "Name:A87WX", "Name": "A87 Wanxiang Tank", "Image": "MTNK",
                "Prerequisite": "A87GARA,A87LIBR", "Primary": "A87_120mmx",
                "ElitePrimary": "A87_120mmx", "Secondary": "MammothTusk",
                "Strength": "800", "Armor": "heavy", "TechLevel": "7", "Sight": "6",
                "Speed": "4", "Cost": "2000", "Soylent": "2000", "Owner": owner,
                "RequiredHouses": owner,
            },
            extras=(
                "A87.MemberValue=5", "A87.GroupCombat=no",
                "A87.SpawnOnKill.Types=A87BLUE,A87YELLOW",
                # 0.8.37 (docs/sync-update section 6): one blue, one yellow, then one
                # yellow plus two blue. Counts line up with the Types list above, so
                # "2,1" is two blue cards and one yellow card.
                "A87.SpawnOnKill.Counts.Rookie=1,0",
                "A87.SpawnOnKill.Counts.Veteran=0,1",
                "A87.SpawnOnKill.Counts.Elite=2,1",
                "A87.SpawnOnKill.Neutral=no", "A87.SpawnOnKill.Aggressive=no",
                "A87.SpawnOnKill.VictimUnits=yes", "A87.SpawnOnKill.VictimBuildings=yes",
                "A87.SpawnOnKill.RequireDifferentOwner=yes",
            ),
        ),
        clone_section(
            lines, "ZEP", "A87YZJ",
            {
                "UIName": "Name:A87YZJ", "Name": "A87 Caviar Airship", "Image": "ZEP",
                "Prerequisite": "A87GARA,A87LIBR", "Strength": "2000", "Armor": "medium",
                "TechLevel": "10", "Sight": "8", "Speed": "5", "Cost": "2000",
                "Soylent": "2000", "Owner": owner, "RequiredHouses": owner,
            },
            extras=(
                "A87.MemberValue=0", "A87.GroupCombat=no",
                "A87.SpawnOnKill.Types=A87BLUE",
                "A87.SpawnOnKill.Counts.Rookie=10",
                "A87.SpawnOnKill.Counts.Veteran=10",
                "A87.SpawnOnKill.Counts.Elite=10",
                "A87.SpawnOnKill.Neutral=yes", "A87.SpawnOnKill.Aggressive=no",
                "A87.SpawnOnKill.VictimUnits=yes", "A87.SpawnOnKill.VictimBuildings=yes",
                "A87.SpawnOnKill.RequireDifferentOwner=yes",
            ),
        ),
        # ------------------------------------------------------------------
        # docs/update_a87_1010 rows 1-9. Every entry reuses a proven vanilla
        # section and a vanilla art ID; only the stats the table pins down are
        # overridden. Weapons are the vanilla ones except where the table gives a
        # number the vanilla weapon does not have (Tanya's pistols and C4), which
        # get A87 clones so no other faction's unit changes.
        # ------------------------------------------------------------------
        clone_section(
            lines, "SAPC", "A87YUN",
            {
                "UIName": "Name:A87YUN", "Name": "A87 Armoured Transport Ship",
                # SAPC already ships Image=TRS, which is the art section that exists.
                "Prerequisite": "A87SHIP", "Strength": "400", "Armor": "heavy",
                "TechLevel": "2", "Sight": "6", "Speed": "5", "Cost": "1000",
                "Soylent": "1000", **common,
            },
            extras=("A87.MemberValue=0", "A87.GroupCombat=no"),
        ),
        clone_section(
            lines, "SUB", "A87SUB",
            {
                "UIName": "Name:A87SUB", "Name": "A87 Attack Submarine", "Image": "SUB",
                "Prerequisite": "A87SHIP,A87RADAR", "Strength": "1400", "Armor": "heavy",
                "TechLevel": "2", "Sight": "8", "Speed": "4", "Cost": "2200",
                "Soylent": "2200", "Primary": "BoomerTorpedo",
                "ElitePrimary": "BoomerTorpedo", "Secondary": "CruiseLauncher",
                "EliteSecondary": "CruiseLauncher",
                # Use BSUB's target selection and missile complement on the SUB hull.
                "NavalTargeting": "7", "LandTargeting": "2",
                "Spawns": "CMISL", "SpawnsNumber": "2",
                "SpawnRegenRate": "80", "SpawnReloadRate": "0", **common,
            },
            extras=("A87.MemberValue=0", "A87.GroupCombat=no"),
        ),
        clone_section(
            lines, "DOG", "A87DOG",
            {
                "UIName": "Name:A87DOG", "Name": "A87 Attack Dog", "Image": "A87DOG",
                "Prerequisite": "A87BARR", "Strength": "100", "Armor": "none",
                "TechLevel": "2", "Sight": "9", "Speed": "8", "Cost": "200",
                "Soylent": "200", "Primary": "BadTeeth", "ElitePrimary": "BadTeeth",
                "Secondary": "VirtualScanner", "EliteSecondary": "VirtualScanner",
                **common,
            },
            extras=("A87.MemberValue=0", "A87.GroupCombat=no"),
        ),
        clone_section(
            lines, "DESO", "A87DESO",
            {
                "UIName": "Name:A87DESO", "Name": "A8 Star",
                # docs/112: the caster has its own sprite now (mod/a87deso.shp,
                # 322 frames on [DesoSequence]); it no longer borrows DESO
                "Image": "A87DESO",
                "Prerequisite": "A87BARR,A87RADAR", "Strength": "150", "Armor": "plate",
                "TechLevel": "8", "Sight": "6", "Speed": "4", "Cost": "600",
                "Soylent": "600", "Primary": "RadBeamWeapon",
                "ElitePrimary": "RadBeamWeapon",
                # The deploy keeps every vanilla key (Deployer/DeployFire are what
                # make the deployment happen at all) but fires A87HealPulse, which
                # has no RadLevel: the deploy releases the heal aura instead of
                # radiation. GetDeployWeapon must stay non-null or the Phobos
                # desolator deployment hook dereferences it.
                "Secondary": "A87HealPulse", "EliteSecondary": "A87HealPulse", **common,
            },
            extras=(
                "A87.MemberValue=0", "A87.GroupCombat=no",
                "A87.DeployHeal.Enabled=yes",
                "A87.DeployHeal.Types=A87N,A87BLUE,A87YELLOW",
                "A87.DeployHeal.Amount.Rookie=20",
                "A87.DeployHeal.Amount.Veteran=40",
                "A87.DeployHeal.Amount.Elite=60",
                "A87.DeployHeal.Range=4",
                "A87.DeployHeal.Interval=15",
                "A87.DeployHeal.RequireDeployed=yes",
                "A87.DeployHeal.AffectAllies=no",
            ),
        ),
        clone_section(
            lines, "SNIPE", "A87SNIPE",
            {
                "UIName": "Name:A87SNIPE", "Name": "A87 Sniper", "Image": "A87SNIPE",
                "Prerequisite": "A87BARR,A87RADAR", "Strength": "125", "Armor": "none",
                "TechLevel": "1", "Sight": "8", "Speed": "4", "Cost": "600",
                "Soylent": "600", "Primary": "AWP", "ElitePrimary": "AWP", **common,
            },
            extras=(
                "A87.MemberValue=0", "A87.GroupCombat=no",
                "A87.ConvertOnFire.Enabled=yes",
                # 2026-10-13 (docs/sync-update section 2): the conversion eats and
                # produces any A87 infantry, not just the three card types. Player
                # accepted the side effects - a converted Tanya bypasses
                # BuildLimit=1 because this path never visits the war factory, and
                # the product list can hand out a miner no manager owns, or a dog.
                "A87.ConvertOnFire.Types=" + ",".join(A87_INFANTRY),
                "A87.ConvertOnFire.VictimTypes=" + ",".join(A87_INFANTRY),
                "A87.ConvertOnFire.RequireDifferentOwner=yes",
                "A87.ConvertOnFire.RequireInfantryVictim=yes",
            ),
        ),
        clone_section(
            lines, "SPY", "A87SPY",
            {
                "UIName": "Name:A87SPY", "Name": "A87 Spy", "Image": "A87SPY",
                "Prerequisite": "A87BARR,A87LIBR", "Strength": "100", "Armor": "flak",
                "TechLevel": "5", "Sight": "9", "Speed": "4", "Cost": "1000",
                "Soylent": "1000", "Primary": "MakeupKit",
                "ElitePrimary": "MakeupKit", **common,
            },
            extras=(
                "A87.MemberValue=0", "A87.GroupCombat=no",
                "A87.SpyUnlock.Source=yes",
                "A87.SpyUnlock.Types=A87BLUE,A87YELLOW",
                *A87_NEUTRAL_IMMUNE_UTILITY,
            ),
        ),
        clone_section(
            lines, "IVAN", "A87IVAN",
            {
                "UIName": "Name:A87IVAN", "Name": "A87 Crazy Ivan", "Image": "A87IVAN",
                "Prerequisite": "A87BARR", "Strength": "125", "Armor": "none",
                "TechLevel": "5", "Sight": "6", "Speed": "4", "Cost": "1000",
                "Soylent": "1000", "Primary": "IvanBomber",
                "ElitePrimary": "IvanBomber", **common,
            },
            extras=(
                "A87.MemberValue=0", "A87.GroupCombat=no",
                # Three neutral blue cards per destroyed building or vehicle.
                "A87.SpawnOnKill.Types=A87BLUE",
                "A87.SpawnOnKill.Counts.Rookie=3",
                "A87.SpawnOnKill.Counts.Veteran=3",
                "A87.SpawnOnKill.Counts.Elite=3",
                "A87.SpawnOnKill.Neutral=yes", "A87.SpawnOnKill.Aggressive=no",
                "A87.SpawnOnKill.VictimUnits=yes",
                "A87.SpawnOnKill.VictimBuildings=yes",
                "A87.SpawnOnKill.VictimInfantry=no",
                "A87.SpawnOnKill.RequireDifferentOwner=yes",
                # ...and neutral A87 cards never shoot back at him.
                "A87.NeutralImmune=yes",
                "A87.NeutralImmune.AttackerTypes=A87N,A87BLUE,A87YELLOW",
            ),
        ),
        clone_section(
            lines, "TANY", "A87TANY",
            {
                "UIName": "Name:A87TANY", "Name": "A87 Tanya", "Image": "A87TANY",
                "Prerequisite": "A87BARR,A87LIBR", "Strength": "200", "Armor": "flak",
                "TechLevel": "9", "Sight": "8", "Speed": "6", "Cost": "2000",
                "Soylent": "2000", "Primary": "A87DoublePistols",
                "ElitePrimary": "A87DoublePistols", "Secondary": "A87Sapper",
                "EliteSecondary": "A87Sapper", **common,
            },
            extras=(
                "A87.MemberValue=0", "A87.GroupCombat=no",
                # Vehicles and buildings: rookie 3 blue, veteran 1 yellow + 2 blue,
                # elite 3 yellow. Infantry: one card of the rank's colour.
                "A87.SpawnOnKill.Types=A87BLUE,A87YELLOW",
                "A87.SpawnOnKill.Counts.Rookie=3,0",
                "A87.SpawnOnKill.Counts.Veteran=2,1",
                "A87.SpawnOnKill.Counts.Elite=0,3",
                "A87.SpawnOnKill.InfantryCounts.Rookie=1,0",
                "A87.SpawnOnKill.InfantryCounts.Veteran=0,1",
                "A87.SpawnOnKill.InfantryCounts.Elite=0,1",
                "A87.SpawnOnKill.Neutral=no", "A87.SpawnOnKill.Aggressive=no",
                "A87.SpawnOnKill.VictimUnits=yes",
                "A87.SpawnOnKill.VictimBuildings=yes",
                "A87.SpawnOnKill.VictimInfantry=yes",
                "A87.SpawnOnKill.RequireDifferentOwner=yes",
            ),
        ),
        clone_section(
            lines, "BRUTE", "A87PROTO",
            {
                # docs/sync-update 7.2: the Yuri Brute with doubled health and
                # halved damage. The weapons are cloned A87 sections because the
                # shared [Punch]/[Smash] must keep Damage=100 for the real Brute.
                # The sprite is no longer the brute: A87PROTO is a fully
                # redesigned white grub rendered in Blender
                # (scripts/a87proto_model.py -> mod/a87proto.shp).
                "UIName": "Name:A87PROTO", "Name": "A87 Prototype", "Image": "A87PROTO",
                "Prerequisite": "A87BARR", "Strength": "400", "Armor": "plate",
                "TechLevel": "5", "Sight": "8", "Speed": "6", "Cost": "500",
                "Soylent": "500", "Primary": "A87ProtoPunch",
                "ElitePrimary": "A87ProtoPunch", "Secondary": "A87ProtoSmash",
                "EliteSecondary": "A87ProtoSmash", **common,
            },
            extras=(
                "A87.MemberValue=0", "A87.GroupCombat=no",
                # Every tenth hit from a different owner hands out one card of its
                # own rank colour, owned by the victim so the player can steer it.
                "A87.HitSpawn.Enabled=yes",
                "A87.HitSpawn.Threshold=10",
                "A87.HitSpawn.Types.Rookie=A87BLUE",
                "A87.HitSpawn.Types.Veteran=A87YELLOW",
                "A87.HitSpawn.Types.Elite=A87YELLOW",
                "A87.HitSpawn.Neutral=no", "A87.HitSpawn.Aggressive=no",
                "A87.HitSpawn.RequireDifferentOwner=yes",
            ),
        ),
        """[A87HealPulse]
; A87 broadcaster deploy weapon (docs/update_a87_1010 row 5). Same shape as the
; vanilla RadEruptionWeapon so the deployment itself behaves identically, minus
; RadLevel and with a zero-Verses warhead: the deploy releases the A87.DeployHeal
; aura instead of dropping radiation on the cell.
Damage=1
ROF=15
Range=4
Speed=1
AreaFire=yes
FireOnce=no
Projectile=InvisibleLow
Warhead=A87NoEffectWH
Report=DesolatorDeploy

[A87NoEffectWH]
Verses=0%,0%,0%,0%,0%,0%,0%,0%,0%,0%,0%
InfDeath=0
CellSpread=0
PercentAtMax=1
AffectsAllies=no

[A87DoublePistols]
; docs/update_a87_1010 row 9: 175 damage against the vanilla 125. Cloned so the
; Allied Tanya keeps her own weapon.
Damage=175
ROF=5
Range=6
Projectile=InvisibleLow
Speed=100
Warhead=HollowPoint2
Report=TanyaAttack
AssaultAnim=UCBLOOD

[A87Sapper]
; docs/update_a87_1010 row 9: 3000 damage against the vanilla 2500. Cloned so the
; Allied Tanya and the Seal keep theirs.
Damage=3000
ROF=100
Range=1.5
CellRangefinding=yes
Projectile=Invisible;Invisible5
Warhead=Mechanical
Report=SealPlaceBomb
SabotageCursor=yes

[A87ATGUN]
Damage=80
ROF=50
Range=5
Projectile=Cannon
Speed=60
Warhead=AP
Report=LasherTankAttack
Anim=GUNFIRE
Bright=yes

[A87ProtoPunch]
; docs/sync-update 7.2: the A87 prototype's main weapon. The Yuri Brute's [Punch]
; is Damage=100; this clone halves it without touching the shared section.
Damage=50
ROF=60
Range=1.4
Speed=100
Warhead=Battering
Report=BruteSmashAttack
Projectile=InvisibleLow
FireInTransport=no;can't fire out of the BattleFortress

[A87ProtoSmash]
; docs/sync-update 7.2: the prototype's anti-vehicle secondary, half of [Smash].
Damage=50
ROF=60
Range=1.1
Speed=100
Warhead=Smashing
Report=BruteSmashAttack
Projectile=InvisibleLow
FireInTransport=no;can't fire out of the BattleFortress

[A87MindBlast]
; docs/sync-update 7.3: the A8 admin's mind-control weapon. The shipped
; [MultipleMindControlTower] carries "Damage=3; number of mind control links",
; and its [Controller] warhead skips normal damage entirely, so Damage is the
; link count and nothing else. 8 therefore means "up to eight units held".
; Range went 7 -> 12 in 0.8.37 so the tower covers a real approach lane.
Damage=8
ROF=100
Range=12
Projectile=PsychicControl
Speed=100
Warhead=Controller
Anim=YURICNTL
FireOnce=yes""",
        clone_section(lines, "CoilBolt", "A87CoilBolt", {"Damage": "100"}),
        clone_section(lines, "OPCoilBolt", "A87OPCoilBolt", {"Damage": "150"}),
        """[A87PillGun]
; docs/sync-update 7.4: the A8 statue's gun. Exactly the shipped [Vulcan2], which
; is what [GAPILL] (the Allied pill box the statue now wears) fires, except for
; Damage, which is halved from 50 to 25. Range, ROF, warhead, projectile, speed and
; the PillboxAttack report stay so the shot keeps the pill box's sound and timing,
; and the stock weapon section stays untouched for every other building.
Damage=25
ROF=26
Range=5.5
Projectile=InvisibleLow
Speed=100
Warhead=SA
Report=PillboxAttack
Anim=MGUN-N,MGUN-NE,MGUN-E,MGUN-SE,MGUN-S,MGUN-SW,MGUN-W,MGUN-NW

[A87GarrisonGun]
; 0.8.53 (player, docs/sync-update 7.5 item 38): the deployed A87 mining factory's ground gun.
; Exactly the shipped [20mmRapid] the vanilla slave miner fires, so the deployed factory
; keeps the slave-miner sound and timing it was cloned for, and [20mmRapid] itself stays
; untouched for every vanilla owner. Damage here is only a denominator: GarrisonGunTick
; writes the factory's per-instance TechnoClass::FirepowerMultiplier so one shot is worth
; the sum of the garrison, and an empty factory sits at the floor multiplier (0.01 -> 0
; damage). ROF and Range are the real knobs the player sees.
Damage=30
ROF=20
Range=5.5
Projectile=InvisibleLow
Speed=100
Warhead=HARVWH
Report=WarMinerAttack
Anim=GUNFIRE

[A87GarrisonAA]
; The airborne half of the same gun. Vanilla gives a unit both targets by splitting them
; across the two weapon slots - [FLAKT] fires [FlakGuyGun] at ground and [FlakGuyAAGun] at
; air - and this copies that split with the ground gun's numbers so the summed damage is
; the same either way. The projectile is what makes it reach a plane: FlakProj is the shared
; AA bullet (AA=yes, AG=no), and FlakGuyWH is that gun's warhead, whose Verses are non-zero
; everywhere it has to bite.
Damage=30
ROF=20
Range=8
Projectile=FlakProj
Speed=100
Warhead=FlakGuyWH
Report=FlakTrackAttackAir
Anim=GUNFIRE

[A87RedDotSpecial]
; The red-dot bomb uses its own projectile art and the stock launch action.
; Its carrier warhead deliberately does NOT set
; NukeMaker, which is what a real nuke uses to spawn the descending missile.
; That descending missile always fires the hardcoded [NukePayload] weapon, whose
; [NUKE] warhead deals 600 damage plus radiation to everyone including the
; owner. [NukePayload] is shared with the real Soviet nuke and must not be
; edited. The A87 extension supplies the
; ground burst and the summon from the carrier's own detonation.
UIName=Name:A87REDDOT
Name=A87 Red Dot Bomb
IsPowered=true
RechargeVoice=00-I154
ChargingVoice=
ImpatientVoice=
SuspendVoice=
RechargeTime=10
Type=MultiMissile
SidebarImage=A8RDICON
Action=Nuke
WeaponType=A87RedDotCarrier
ShowTimer=yes
DisableableFromShell=yes
AIDefendAgainst=no
Range=7
LineMultiplier=2

[A87RedDotCarrier]
; Shoots straight up like the real nuke; the payload half is disabled below.
Projectile=A87GrubUp
Speed=100
Warhead=A87RedDotMaker

[A87GrubUp]
Arm=2
Shadow=no
Image=A8GRUB
Acceleration=1
Vertical=yes
DetonationAltitude=20000
FirersPalette=yes

[A87RedDotMaker]
; NukeMaker=no is the whole point: with the flag on, the engine would create the
; descending nuke and that nuke would fire [NukePayload]. Verses and spread are
; zero as a second, independent guarantee.
NukeMaker=no
Verses=0%,0%,0%,0%,0%,0%,0%,0%,0%,0%,0%
CellSpread=0
PercentAtMax=0

[A87RedDotBlast]
; The visual-only ground burst the A87 extension detonates at the chosen cell.
; NUKEANIM is the same mushroom cloud the shipped [NUKE] warhead lists, so the
; strike still reads as a nuke; Verses and spread are zero so it cannot injure
; anything even if something else ever detonates it.
Verses=0%,0%,0%,0%,0%,0%,0%,0%,0%,0%,0%
CellSpread=0
PercentAtMax=0
AnimList=NUKEANIM
Bright=yes
RadLevel=0

[A87BlueCrash]
Damage=40
ROF=15
Range=6
Projectile=InvisibleLow
Speed=100
Warhead=A87CrashWH
Report=GIAttack

[A87YellowCrash]
Damage=60
ROF=15
Range=8
Projectile=InvisibleLow
Speed=100
Warhead=A87CrashWH
Report=GIAttack

[A87TankBolt]
Damage=135
ROF=120
Range=4
Speed=100
Warhead=Electric
Report=TeslaTankAttack
Projectile=InvisibleLow
IsElectricBolt=true

[A87TankBoltE]
Damage=135
ROF=120
Range=4
Speed=100
Warhead=Electric
Report=TeslaTankAttack
Projectile=Electricbounce
IsElectricBolt=true

[A87SwapBeam]
Damage=5000
ROF=20
Range=12
MinimumRange=3
Speed=100
Projectile=InvisibleHigh
Warhead=A87SwapWH
Report=MagnetronAttack
IsMagBeam=yes

[A87SwapBeamE]
Damage=10000
ROF=20
Range=12
MinimumRange=3
Speed=100
Projectile=InvisibleHigh
Warhead=A87SwapWH
Report=MagnetronAttack
IsMagBeam=yes

[A87SwapWH]
; The swap weapon reuses the Magnetron's Numbers (5000/20/12) as beam strength
; only: every verse is zero so a hit never applies that number as real damage
; (docs/30 section 2.5 / high-risk 2). Building damage stays on MagneShake.
Verses=0%,0%,0%,0%,0%,0%,0%,0%,0%,0%,0%
InfDeath=0
CellSpread=0
PercentAtMax=1
AffectsAllies=no

[A87_120mmx]
Damage=80
ROF=80
Range=5.75
Projectile=Cannon
Speed=40
Warhead=ApocAP
Report=ApocalypseAttackGround
Anim=APMUZZLE
Burst=2
Bright=yes

[Crash]
Damage=25
ROF=15
Range=4
Projectile=InvisibleLow
Speed=100
Warhead=A87CrashWH
Report=GIAttack

[A87CrashWH]
Verses=100%,80%,80%,50%,25%,25%,10%,10%,10%,100%,100%
InfDeath=1
AnimList=PIFF
ProneDamage=70%
AffectsAllies=no""",
    ]
    # Kept as one table-driven pass rather than twelve magic numbers sprinkled through
    # the clone calls above: the sidebar order is a single design decision (see
    # A87_INFANTRY_CAMEO_PRIORITY) and belongs in one place. Same for the hostility
    # pulse - it is one faction-wide switch, not something each clone should repeat.
    # Interval and Range are left to the code defaults (75 frames, own reach) because
    # repeating two numbers across every section would only invite them to drift.
    for index, block in enumerate(blocks):
        header = re.match(r"\[(\w+)\]", block)
        if not header:
            continue
        name = header.group(1)
        if name in A87_TECHNO_TYPES and name not in A87_NEUTRAL_HOSTILITY_EXEMPT:
            block += "\nA87.NeutralHostility.Enabled=yes"
        if priority := A87_INFANTRY_CAMEO_PRIORITY.get(name):
            block += f"\nCameoPriority={priority}"
        blocks[index] = block
    return "\n\n".join(blocks)


def render() -> tuple[str, dict[str, object]]:
    with open(PATH, "r", encoding="utf-8") as stream:
        lines = stream.read().splitlines()

    lines, removed = strip_managed_content(lines)
    lines = rebuild_countries(lines)
    patch_gdi_side(lines)
    cleaned = clean_precursor_patches(lines)

    ensure_section(lines, "GenericPrerequisites")
    remove_key(lines, "GenericPrerequisites", "ZJTRCONYARD")
    remove_key(lines, "GenericPrerequisites", "A87BUILD")
    upsert_key(lines, "GenericPrerequisites", "A87BUILD", "A87BASE")
    set_csv_key(lines, "General", "BaseUnit", LEGACY_TYPES | set(A87_VEHICLES), A87_BASE_UNITS)
    set_csv_key(lines, "General", "PrerequisiteBarracks", LEGACY_TYPES | {"A87BARR"}, ("A87BARR",))
    set_csv_key(lines, "AI", "BuildConst", LEGACY_TYPES | {"A87BASE"}, ("A87BASE",))

    # 0.8.42 (player): the crash. Each of these keys is a list the engine reads as "which
    # building fills this role FOR THIS HOUSE": it walks the list and keeps the first type
    # whose Owner bit for the house's country is set, then HouseClass::UpdateAI dereferences
    # that pointer without a null check. Every vanilla entry carries only the ten vanilla
    # countries, so for an A87 house every one of these scans came back null. The crash
    # player hit is a house AI tick: Exception code C0000005 at 004F671D, mov edx,[eax] with
    # EAX=0, right after a scan of [AI] BuildWeapons - and the dump shows why two houses of
    # the same country were in that game (ZJTRCountry at 0x18E8D528 IsHumanPlayer=1, and the
    # one that crashed, 0x18EA4C58, IsHumanPlayer=0). Human houses skip this code entirely,
    # which is why every Stage F fixture ran and only an AI-controlled A87 house died.
    # Appending cannot disturb a vanilla house: the scan stops at the first match and the
    # vanilla entries come first. BaseUnit, BuildConst and PrerequisiteBarracks above were
    # the three keys that had already been given an A87 entry.
    for section, key, a87_type in (
        ("General", "RepairBay", "A87REPA"),
        ("General", "Shipyard", "A87SHIP"),
        ("General", "HarvesterUnit", "A87MM"),
        ("General", "PrerequisitePower", "A87POWER"),
        ("General", "PrerequisiteFactory", "A87GARA"),
        ("General", "PrerequisiteRadar", "A87RADAR"),
        ("General", "PrerequisiteTech", "A87LIBR"),
        ("General", "PrerequisiteProc", "A87MMM"),
        ("General", "PrerequisiteProcAlternate", "A87MM"),
        ("AI", "BuildPower", "A87POWER"),
        ("AI", "BuildRefinery", "A87MMM"),
        ("AI", "BuildBarracks", "A87BARR"),
        ("AI", "BuildTech", "A87LIBR"),
        ("AI", "BuildWeapons", "A87GARA"),
        ("AI", "AlliedBaseDefenses", "A87FLAK"),
        ("AI", "BuildRadar", "A87RADAR"),
        ("AI", "ConcreteWalls", "A87WALL"),
        ("AI", "BuildNavalYard", "A87SHIP"),
        ("AI", "BuildDummy", "A87BELIEF"),
    ):
        set_csv_key(lines, section, key, LEGACY_TYPES | {a87_type}, (a87_type,))

    # 0.8.41: register the faction's superweapon. A building's SuperWeapon= line does NOT
    # create the weapon - the engine builds its per-house superweapon list from this
    # registry, so an unregistered type is invisible: the silo would be buildable, sit
    # there fully powered, and never grant anything. That is exactly how it shipped in
    # 0.8.33-0.8.40 (found by reading HouseClass::Supers on the real machine: twelve
    # vanilla entries, no A87 one). 13 is the next free slot.
    upsert_key(lines, "SuperWeaponTypes", "13", "A87RedDotSpecial")
    append_registry(lines, "Animations", BUILDING_ANIMS, before_comments=True)
    # Keep the registration beside the stock warheads, above the next section's banner.
    append_registry(lines, "Warheads", A87_WARHEADS, before_comments=True)

    infantry = append_registry(lines, "InfantryTypes", A87_INFANTRY)
    vehicles = append_registry(lines, "VehicleTypes", A87_VEHICLES)
    buildings = append_registry(lines, "BuildingTypes", A87_BUILDINGS)
    sections = build_sections(lines)

    while lines and not lines[-1].strip():
        lines.pop()
    lines.extend(["", "", MARK_HEAD, sections, ""])
    text = "\n".join(lines) + "\n"
    return text, {
        "removed": removed,
        "cleaned": cleaned,
        "infantry": infantry,
        "vehicles": vehicles,
        "buildings": buildings,
    }


def main() -> None:
    text, stats = render()
    if "--dry" in sys.argv:
        print(
            f"dry-run: removed={stats['removed']} cleaned={stats['cleaned']} "
            f"infantry={stats['infantry']} vehicles={stats['vehicles']} "
            f"buildings={stats['buildings']}"
        )
        return
    with open(PATH, "w", encoding="utf-8", newline="\n") as stream:
        stream.write(text)
    print(
        f"OK: A87 skeleton generated; infantry={stats['infantry']} "
        f"vehicles={stats['vehicles']} buildings={stats['buildings']} "
        f"precursor_lines_cleaned={stats['cleaned']}"
    )


if __name__ == "__main__":
    main()
