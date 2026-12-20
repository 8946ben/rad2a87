# -*- coding: utf-8 -*-
"""Static validation for the A87 faction skeleton and custom base art."""
from __future__ import annotations

import os
import re
import struct
import sys
import hashlib
import subprocess


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools", "py", "pkg"))

import ra2mix  # noqa: E402


RULES = os.path.join(ROOT, "mod", "rulesmd.ini")
ART = os.path.join(ROOT, "mod", "artmd.ini")
STRING_MIX = os.path.join(ROOT, "mod", "expandmd99.mix")
REQUIRED_ART = (
    "a87dicon.shp",
    "a87picon.shp",
    "zjtrmcv.vxl",
    "zjtrmcv.hva",
    "zjtrcy.shp",
    "zjtrcymk.shp",
    "zjtrcy_a.shp",
    "zjtrcy_b.shp",
)
REQUIRED_RUNTIME = (
    "Ares.dll",
    "Ares.dll.inj",
    "ares.mix",
    "license_ares.txt",
    "Phobos.dll",
    "Phobos.pdb",
    "Syringe.exe",
    "Syringe.pdb",
    "license_phobos.txt",
    "license_syringeex.txt",
)


def parse_ini(path: str) -> tuple[dict[str, dict[str, str]], str]:
    sections: dict[str, dict[str, str]] = {}
    current: dict[str, str] | None = None
    with open(path, "r", encoding="utf-8") as stream:
        text = stream.read()
    for raw in text.splitlines():
        line = raw.split(";", 1)[0].strip()
        if not line:
            continue
        match = re.fullmatch(r"\[(.+)]", line)
        if match:
            current = sections.setdefault(match.group(1).upper(), {})
            continue
        if current is not None and "=" in line:
            key, value = line.split("=", 1)
            current[key.strip().upper()] = value.strip()
    return sections, text


def csf_values(csf: bytes) -> dict[str, str]:
    values: dict[str, str] = {}
    pos = 24
    while True:
        pos = csf.find(b" LBL", pos)
        if pos < 0 or pos + 12 > len(csf):
            break
        count, length = struct.unpack_from("<ii", csf, pos + 4)
        pos += 12
        label = csf[pos : pos + length].decode("ascii").upper()
        pos += length
        if count < 1 or csf[pos : pos + 4] not in (b" RTS", b" WTS"):
            continue
        chars = struct.unpack_from("<i", csf, pos + 4)[0]
        pos += 8
        raw = bytes(byte ^ 0xFF for byte in csf[pos : pos + chars * 2])
        pos += chars * 2
        values[label] = raw.decode("utf-16-le")
    return values


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


# Hook addresses whose covered bytes must be pinned down. A DEFINE_HOOK size is the
# number of leading instruction bytes Syringe saves and replays when the hook returns
# to the same address, so cutting one mid-instruction corrupts the stream for every
# caller. The 0.8.35 crash came from size 0x5 on BulletClass::Detonate: its entry is
# "55 / 8B EC / 83 E4 F8 / 81 EC ...", so 0x5 sliced "and esp, -8" in half and left a
# stray CLC behind, costing the stack its 8-byte alignment on the one function every
# projectile in the game passes through. Phobos's own hooks in that same function use
# 0x8 / 0x6 / 0x6, all on clean boundaries.
#
# Both the size and the exact covered bytes are spelled out. Deriving the boundary
# automatically would need a full x86 length decoder, and a partial one silently
# mis-flags hundreds of correct hooks, which is worse than no check at all. Pinning the
# bytes means any change to the size argument produces a different prefix and fails here.
GAMEMD = os.path.join(ROOT, "rad2", "gamemd.exe")
PINNED_HOOKS = {
    # address: (hook name, size, bytes the size must cover)
    0x445F80: ("BuildingClass_Place_A87StatueGrouping", 0x5, "83 EC 58 53 55"),
    0x4690B0: ("BulletClass_Detonate_A87RedDotBomb", 0x6, "55 8B EC 83 E4 F8"),
    0x481AC8: ("CellClass_GoodieCheck_A87Studio", 0x6, "8A 9E 1E 01 00 00"),
    0x481DC3: ("CellClass_GoodieCheck_A87StudioDone", 0x7, "DD 04 DD 28 EC 89 00"),
    0x68AD2F: ("ScenarioClass_LoadFromINI_A87MapTechnoOverrides", 0x5, "B9 38 B2 A8 00"),
}
HOOK_DECL = re.compile(
    r"DEFINE_HOOK\(\s*(0x[0-9A-Fa-f]+)\s*,\s*(\w+)\s*,\s*(0x[0-9A-Fa-f]+)\s*\)")


def validate_hook_sizes() -> None:
    """Check the pinned hooks twice: as declared in source, and as shipped in gamemd."""
    sources = []
    a87_dir = os.path.join(ROOT, "ext", "a87")
    for entry in sorted(os.listdir(a87_dir)):
        if entry.endswith((".cpp", ".h")):
            sources.append(os.path.join(a87_dir, entry))
    require(sources, "no A87 extension sources found to scan for hooks")

    declared = {}
    for path in sources:
        text = open(path, encoding="utf-8", errors="replace").read()
        for match in HOOK_DECL.finditer(text):
            declared[int(match.group(1), 16)] = (match.group(2), int(match.group(3), 16))

    for address, (name, size, covered) in sorted(PINNED_HOOKS.items()):
        require(
            address in declared,
            f"{name} (0x{address:X}) is no longer declared under ext/a87",
        )
        got_name, got_size = declared[address]
        require(got_name == name, f"hook 0x{address:X} was renamed to {got_name}")
        require(
            got_size == size,
            f"{name} hook size is 0x{got_size:X}, expected 0x{size:X}"
            f" (a size that splits an instruction corrupts every caller)",
        )

    require(os.path.exists(GAMEMD), "gamemd.exe is missing, cannot verify hook bytes")
    data = open(GAMEMD, "rb").read()
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    require(data[pe:pe + 4] == b"PE\0\0", "gamemd.exe has no PE signature")
    coff = pe + 4
    section_count = struct.unpack_from("<H", data, coff + 2)[0]
    optional_size = struct.unpack_from("<H", data, coff + 16)[0]
    optional = coff + 20
    image_base = struct.unpack_from("<I", data, optional + 28)[0]
    table = optional + optional_size

    sections = []
    for index in range(section_count):
        entry = table + index * 40
        virtual_size, virtual_address, raw_size, raw_offset = struct.unpack_from(
            "<IIII", data, entry + 8)
        sections.append((virtual_address, max(virtual_size, raw_size), raw_offset))

    for address, (name, size, covered) in sorted(PINNED_HOOKS.items()):
        rva = address - image_base
        offset = None
        for virtual_address, span, raw_offset in sections:
            if virtual_address <= rva < virtual_address + span:
                offset = raw_offset + (rva - virtual_address)
                break
        require(offset is not None, f"hook 0x{address:X} is outside every gamemd.exe section")
        actual = " ".join("%02X" % byte for byte in data[offset:offset + size])
        require(
            actual == covered,
            f"{name} covers {actual}, expected {covered}"
            f" -- gamemd.exe may have changed under the pinned hook",
        )


def validate_vxl(path: str) -> str:
    data = open(path, "rb").read()
    require(data[:15] == b"Voxel Animation", "bad ZJTR MCV VXL magic")
    limbs, tailers, body_size = struct.unpack_from("<III", data, 20)
    require(limbs == 1 and tailers == 1, "ZJTR MCV must have one VXL section")
    require(data[32:34] == bytes((16, 31)), "ZJTR MCV remap range is not 16-31")
    name = data[802:818].split(b"\0", 1)[0].decode("ascii")
    tailer = 802 + limbs * 28 + body_size
    require(tailer + 92 == len(data), "ZJTR MCV VXL body/tailer size mismatch")
    transform = struct.unpack_from("<12f", data, tailer + 16)
    identity = (1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0)
    require(all(abs(left - right) < 0.0001 for left, right in zip(transform, identity)), "ZJTR MCV VXL origin transform is not identity")
    bounds = struct.unpack_from("<6f", data, tailer + 64)
    require(abs(bounds[0] + bounds[3]) < 0.001, "ZJTR MCV X bounds are not centred")
    require(abs(bounds[1] + bounds[4]) < 0.001, "ZJTR MCV Y bounds are not centred")
    require(abs(bounds[2]) < 0.001 and bounds[5] > 0, "ZJTR MCV Z bounds are not grounded")
    size_x, size_y, size_z, normals = data[tailer + 88 : tailer + 92]
    require((size_x, size_y, size_z) == (78, 32, 45), "ZJTR MCV VXL dimensions regressed")
    require(abs(bounds[5] / size_z - 34 / 37) < 0.0001, "ZJTR MCV voxel scale changed")
    require(normals == 4, "ZJTR MCV VXL is not using RA2 normals")

    span_start, span_end, span_data = struct.unpack_from("<III", data, tailer)
    body_start = 802 + limbs * 28
    columns = size_x * size_y
    starts = struct.unpack_from(f"<{columns}i", data, body_start + span_start)
    ends = struct.unpack_from(f"<{columns}i", data, body_start + span_end)
    span_base = body_start + span_data
    used_normals: set[int] = set()
    normal_voxels = 0
    remap_voxels = 0
    decoded_voxels = 0
    for start, end in zip(starts, ends):
        if start < 0:
            continue
        cursor = span_base + start
        limit = span_base + end
        z = 0
        while cursor <= limit and z < size_z:
            skip, count = data[cursor : cursor + 2]
            cursor += 2
            z += skip
            if not count:
                break
            for _ in range(count):
                colour, normal = data[cursor : cursor + 2]
                remap_voxels += 16 <= colour <= 31
                normal_voxels += normal != 0
                used_normals.add(normal)
                decoded_voxels += 1
                cursor += 2
                z += 1
            require(data[cursor] == count, "ZJTR MCV VXL span terminator is invalid")
            cursor += 1
    require(decoded_voxels > 7000, "ZJTR MCV VXL lost too much surface detail")
    require(normal_voxels / decoded_voxels > 0.95, "ZJTR MCV VXL surface normals collapsed to zero")
    require(len(used_normals) >= 24, "ZJTR MCV VXL has insufficient normal variety")
    require(0 < remap_voxels < decoded_voxels // 10, "ZJTR MCV remap-colour coverage is invalid")
    return name


def validate_hva(path: str, section: str) -> None:
    data = open(path, "rb").read()
    require(len(data) >= 40, "ZJTR MCV HVA is truncated")
    frames, sections = struct.unpack_from("<II", data, 16)
    name = data[24:40].split(b"\0", 1)[0].decode("ascii")
    require(frames >= 1 and sections == 1, "ZJTR MCV HVA frame/section count is invalid")
    require(name == section, "ZJTR MCV VXL/HVA section names differ")
    require(len(data) == 24 + sections * 16 + frames * sections * 48, "ZJTR MCV HVA size mismatch")


def validate_shp(path: str, expected_frames: int, check_main_envelope: bool = False) -> tuple[int, int, int]:
    data = open(path, "rb").read()
    zero, width, height, frames = struct.unpack_from("<HHHH", data, 0)
    require(
        zero == 0 and (width, height) == (284, 226) and frames == expected_frames,
        f"bad SHP header for {os.path.basename(path)}",
    )
    for index in range(frames):
        pos = 8 + index * 24
        x, y, fw, fh, flags = struct.unpack_from("<HHHHI", data, pos)
        offset = struct.unpack_from("<I", data, pos + 20)[0]
        require(x + fw <= width and y + fh <= height, f"SHP frame {index} crop exceeds canvas")
        require(flags == 3 and offset < len(data), f"SHP frame {index} has invalid flags/offset")
        cursor = offset
        for _ in range(fh):
            require(cursor + 2 <= len(data), f"SHP frame {index} scanline header is truncated")
            line_size = struct.unpack_from("<H", data, cursor)[0]
            require(line_size >= 2 and cursor + line_size <= len(data), f"SHP frame {index} scanline is invalid")
            end = cursor + line_size
            cursor += line_size
            read = cursor - line_size + 2
            pixels = 0
            while read < end:
                value = data[read]
                read += 1
                if value:
                    pixels += 1
                else:
                    require(read < end, f"SHP frame {index} has a truncated zero run")
                    pixels += data[read]
                    read += 1
            require(pixels == fw, f"SHP frame {index} scanline expands to {pixels}, expected {fw}")
        if check_main_envelope and index == 0:
            require(fw <= 212 and fh <= 148, "ZJTR CYARD exceeds the stock 4x4 visual envelope")
            require(y + fh <= 222, "ZJTR CYARD is not aligned to the stock ground line")
    return width, height, frames


def main() -> None:
    validate_hook_sizes()

    sections, raw = parse_ini(RULES)

    countries = sections["COUNTRIES"]
    require(countries.get("10") == "ZJTRCountry", "ZJTRCountry must use playable index 10")
    require(countries.get("11") == "GDI", "engine-only houses must follow playable countries")
    require(sections["ZJTRCOUNTRY"].get("MULTIPLAY", "").lower() == "yes", "missing Multiplay=yes")
    require("ZJTRCountry" in sections["SIDES"]["GDI"], "ZJTRCountry missing from GDI side")

    building_ids = (
        "A87BASE", "A87POWER", "A87BARR", "A87GARA", "A87SHIP",
        "A87REPA", "A87RADAR", "A87LIBR", "A87BELIEF", "A87MMM",
        # docs/sync-update section 7.3.
        "A87CLON", "A87WALL", "A87FLAK", "A87ADMIN",
        # docs/sync-update section 7.4.
        "A87DOT", "A87COIL", "A87REDBOMB",
        # docs/sync-update 7.5 item 32 (0.8.46): the cartoonist.
        "A87CARTOON",
    )
    for object_id in building_ids:
        require(object_id in sections["BUILDINGTYPES"].values(), f"{object_id} not registered")
    require("A87BASEM" in sections["VEHICLETYPES"].values(), "A87BASEM not registered")
    require("A87MM" in sections["VEHICLETYPES"].values(), "A87MM not registered")
    require("A87N" in sections["INFANTRYTYPES"].values(), "A87N not registered")
    require("A87MINER" in sections["INFANTRYTYPES"].values(), "A87MINER not registered")
    # Each managed mining type must be registered exactly once, or the engine could
    # bind a duplicate type index and the sidebar would produce the wrong object.
    for object_id, registry in (
        ("A87MM", "VEHICLETYPES"), ("A87MMM", "BUILDINGTYPES"), ("A87MINER", "INFANTRYTYPES"),
        # 0.8.53: the graded miners the cards turn into. Unregistered, the engine has no
        # type index for them and the conversion would hand SlaveManager a null.
        ("A87MINERB", "INFANTRYTYPES"), ("A87MINERY", "INFANTRYTYPES"),
        ("A87ENGINEER", "INFANTRYTYPES"), ("A87BLUE", "INFANTRYTYPES"), ("A87YELLOW", "INFANTRYTYPES"),
        ("A87KC", "VEHICLETYPES"), ("A87KUANG", "VEHICLETYPES"), ("A87FC", "VEHICLETYPES"),
        ("A87TY", "VEHICLETYPES"), ("A87WX", "VEHICLETYPES"), ("A87YZJ", "VEHICLETYPES"),
        ("A87SUB", "VEHICLETYPES"), ("CMISL", "AIRCRAFTTYPES"),
        ("A87RedDotBlast", "WARHEADS"),
        ("A87PROTO", "INFANTRYTYPES"),
        ("A87CLON", "BUILDINGTYPES"), ("A87WALL", "BUILDINGTYPES"),
        ("A87FLAK", "BUILDINGTYPES"), ("A87ADMIN", "BUILDINGTYPES"),
        ("A87DOT", "BUILDINGTYPES"), ("A87COIL", "BUILDINGTYPES"),
        ("A87REDBOMB", "BUILDINGTYPES"), ("A87CARTOON", "BUILDINGTYPES"),
    ):
        count = sum(1 for value in sections[registry].values() if value.upper() == object_id.upper())
        require(count == 1, f"{object_id} registered {count} times in [{registry}]")
    for old_id in ("ZJTR_RANGER", "ZJTR_GUARD", "ZJTR_MCV", "ZJTR_CYARD", "ZJTR_HIVE", "ZJTR_GRUB"):
        require(old_id not in sections["BUILDINGTYPES"].values(), f"legacy type remains: {old_id}")
        require(old_id not in sections["VEHICLETYPES"].values(), f"legacy type remains: {old_id}")
        require(old_id not in sections["INFANTRYTYPES"].values(), f"legacy type remains: {old_id}")

    expected = {
        "A87N": {
            "COST": "200", "STRENGTH": "200", "ARMOR": "none", "SPEED": "4",
            "SIGHT": "4", "TECHLEVEL": "1", "PRIMARY": "Crash", "IMAGE": "A87N",
            "PREREQUISITE": "A87BARR", "A87.MEMBERVALUE": "1",
            # 0.8.46 (player): the cross-group attack permission is cancelled, so the
            # recruit carries the dormant no and the paired AttackFriendlies is gone.
            "A87.GROUPCOMBAT": "no",
            "OCCUPIER": "yes", "OCCUPYWEAPON": "Crash", "ELITEOCCUPYWEAPON": "Crash",
            "OPENTRANSPORTWEAPON": "0", "A87.MININGFACTORY.CONVERTIBLE": "yes",
            # 0.8.53: which miner the conversion pays out. The recruit stays on the basic
            # 4-basket miner, now written down rather than implied by code.
            "A87.MININGFACTORY.MINERTYPE": "A87MINER",
        },
        "A87BELIEF": {
            "COST": "500", "STRENGTH": "1200", "ARMOR": "steel", "POWER": "-50",
            "SIGHT": "10", "TECHLEVEL": "2", "PREREQUISITE": "A87BASE,A87POWER",
            "IMAGE": "GAPILL", "PRIMARY": "A87PillGun", "ADJACENT": "4",
            "ISBASEDEFENSE": "no", "THREATPOSED": "0",
            # 0.8.47 (player): the health share returns without groups - same cadence and
            # radius the old grouping used, purely spatial like the resonance coil.
            "A87.HEALTHSHARE.ENABLED": "yes",
            "A87.HEALTHSHARE.INTERVAL": "450",
            "A87.HEALTHSHARE.RANGE": "10",
        },
        # docs/sync-update 7.5 item 32 (0.8.46): the cartoonist - the lighthouse art,
        # every other stat follows the A8 statue, and the crate spawner runs here.
        "A87CARTOON": {
            "COST": "500", "STRENGTH": "1200", "ARMOR": "steel", "POWER": "-50",
            "SIGHT": "10", "TECHLEVEL": "2", "PREREQUISITE": "A87BASE,A87POWER",
            "IMAGE": "A8STUDIO", "A87.GROUPCOMBAT": "no", "A87.MEMBERVALUE": "0",
            "BUILDCAT": "Combat", "AUTODEATH.BEHAVIOR": "kill", "AUTODEATH.AFTERDELAY": "1500",
            "A87.CRATESPAWNER.ENABLED": "yes",
            "A87.CRATESPAWNER.INTERVAL": "150",
            "A87.CRATESPAWNER.RANGE": "10",
            "A87.CRATESPAWNER.KIND": "0",
            # 0.8.52 (player 2026-10-19): the cap that keeps one cartoonist from
            # filling the whole map up to the engine's CrateMaximum.
            "A87.CRATESPAWNER.MAXLIVE": "5",
        },
        "A87BASEM": {
            "COST": "3000", "STRENGTH": "1000", "ARMOR": "heavy", "SPEED": "4",
            "SIGHT": "8", "TECHLEVEL": "10", "PREREQUISITE": "A87GARA,A87REPA",
            "DEPLOYSINTO": "A87BASE", "IMAGE": "ZJTRMCV", "A87.MEMBERVALUE": "0",
        },
        "A87BASE": {
            "COST": "3000", "STRENGTH": "1000", "ARMOR": "concrete", "POWER": "0",
            "SIGHT": "10", "TECHLEVEL": "-1", "FACTORY": "BuildingType",
            "UNDEPLOYSINTO": "A87BASEM", "IMAGE": "ZJTRCY",
        },
        "A87POWER": {
            "COST": "800", "STRENGTH": "750", "ARMOR": "wood", "POWER": "200",
            "SIGHT": "4", "TECHLEVEL": "1", "PREREQUISITE": "A87BUILD",
        },
        "A87BARR": {
            "COST": "500", "STRENGTH": "500", "ARMOR": "steel", "POWER": "-10",
            "SIGHT": "5", "TECHLEVEL": "2", "FACTORY": "InfantryType",
            "PREREQUISITE": "A87BUILD,A87POWER",
        },
        "A87GARA": {
            "COST": "2000", "STRENGTH": "1000", "ARMOR": "wood", "POWER": "-25",
            "SIGHT": "4", "TECHLEVEL": "2", "FACTORY": "UnitType",
            "PREREQUISITE": "A87BUILD,A87POWER,A87BARR",
        },
        "A87SHIP": {
            "COST": "1000", "STRENGTH": "1500", "ARMOR": "concrete", "POWER": "-25",
            "SIGHT": "10", "TECHLEVEL": "4", "FACTORY": "UnitType",
            "PREREQUISITE": "A87BUILD,A87POWER,A87BARR",
        },
        "A87REPA": {
            "COST": "800", "STRENGTH": "1200", "ARMOR": "wood", "POWER": "-25",
            "SIGHT": "5", "TECHLEVEL": "6", "PREREQUISITE": "A87BUILD,A87GARA",
        },
        "A87RADAR": {
            "COST": "1000", "STRENGTH": "1000", "ARMOR": "wood", "POWER": "-50",
            "SIGHT": "10", "TECHLEVEL": "3", "RADAR": "yes",
            "PREREQUISITE": "A87BUILD,A87GARA",
        },
        "A87LIBR": {
            "COST": "2000", "STRENGTH": "500", "ARMOR": "wood", "POWER": "-100",
            "SIGHT": "6", "TECHLEVEL": "8", "PREREQUISITE": "A87BUILD,A87GARA,A87RADAR",
        },
        # The truck starts with five regular miners
        # (the SlaveManagerClass ctor spawns SlavesNumber live slaves immediately).
        # MaxMiners/FortressCapacity are 20/15, and conversion precedes garrison,
        # so Passengers and MaxNumberOccupants both mean "garrison".
        "A87MM": {
            "COST": "1750", "SOYLENT": "1750", "STRENGTH": "3000", "ARMOR": "medium",
            "SPEED": "2", "SIGHT": "4", "TECHLEVEL": "1", "PREREQUISITE": "A87GARA",
            "IMAGE": "A8BBQ", "DEPLOYSINTO": "A87MMM", "ENSLAVES": "A87MINER",
            "SLAVESNUMBER": "5", "SLAVEREGENRATE": "500", "SLAVERELOADRATE": "25",
            "RESOURCEGATHERER": "yes", "RESOURCEDESTINATION": "yes",
            "OPENTOPPED": "yes", "PASSENGERS": "15", "SIZELIMIT": "1",
            "A87.MEMBERVALUE": "0", "A87.GROUPCOMBAT": "no",
            "A87.MININGFACTORY.ENABLED": "yes",
            "A87.MININGFACTORY.FORTRESSCAPACITY": "15",
            "A87.MININGFACTORY.MAXMINERS": "20",
            "A87.NEUTRALIMMUNE": "yes",
            "A87.NEUTRALIMMUNE.ATTACKERTYPES": "A87N,A87BLUE,A87YELLOW",
        },
        "A87MMM": {
            "COST": "1750", "SOYLENT": "1750", "STRENGTH": "3000", "ARMOR": "medium",
            "SIGHT": "6", "TECHLEVEL": "1", "POWER": "0", "BUILDCAT": "Resource",
            "PREREQUISITE": "A87BUILD,A87POWER", "IMAGE": "A8STALL",
            "UNDEPLOYSINTO": "A87MM", "ENSLAVES": "A87MINER", "SLAVESNUMBER": "5",
            "SLAVEREGENRATE": "500", "SLAVERELOADRATE": "25",
            "RESOURCEGATHERER": "yes", "RESOURCEDESTINATION": "yes",
            "CANBEOCCUPIED": "yes", "MAXNUMBEROCCUPANTS": "15",
            # 0.8.53 (player, docs/sync-update 7.5 item 38): the garrison gun. The two weapon
            # slots are the shipped [FLAKT] split - ground in Primary, air in Secondary -
            # and both are worth 30 before GarrisonGunTick scales the shot to what the
            # garrison sums to. CanOccupyFire is gone on purpose (reverse-pinned below):
            # per-occupant garrison shots plus one summed synthetic shot would bill the
            # same damage twice.
            "PRIMARY": "A87GarrisonGun", "SECONDARY": "A87GarrisonAA",
            "AIBASEPLANNINGSIDE": "0",
            "A87.MININGFACTORY.ENABLED": "yes",
            "A87.MININGFACTORY.FORTRESSCAPACITY": "15",
            "A87.MININGFACTORY.MAXMINERS": "20",
        },
        # docs/sync-update 7.3: the production centre, the wall, the flak cannon and
        # the A8 psychic administrator. Engine-side cloning is deliberately off on
        # A87CLON: the buffer behaviour is implemented by the A87 extension, so a
        # Cloning=yes here would make vanilla hand the copy over immediately as well.
        "A87CLON": {
            "COST": "2500", "STRENGTH": "1000", "ARMOR": "wood", "POWER": "-200",
            "SIGHT": "5", "TECHLEVEL": "9", "PREREQUISITE": "A87BUILD,A87LIBR",
            "IMAGE": "A8CLON", "CLONING": "no", "YURIBARRACKS": "no",
            "BUILDLIMIT": "1", "AIBASEPLANNINGSIDE": "0",
            "A87.DEFERREDCLONING.ENABLED": "yes",
            "A87.DEFERREDCLONING.RANK": "1",
            "A87.DEFERREDCLONING.NEUTRAL": "yes",
        },
        "A87WALL": {
            "COST": "100", "STRENGTH": "300", "ARMOR": "concrete", "SIGHT": "1",
            "TECHLEVEL": "1", "PREREQUISITE": "A87BARR", "IMAGE": "NAWALL",
            "WALL": "yes", "SELECTABLE": "no", "AIBASEPLANNINGSIDE": "0",
        },
        "A87FLAK": {
            "COST": "1000", "STRENGTH": "900", "ARMOR": "steel", "POWER": "-50",
            "SIGHT": "5", "TECHLEVEL": "4", "PREREQUISITE": "A87BUILD,A87BARR",
            "IMAGE": "NAFLAK", "PRIMARY": "FlakWeapon", "ISBASEDEFENSE": "yes",
            "AIBASEPLANNINGSIDE": "0",
        },
        "A87ADMIN": {
            "COST": "1500", "STRENGTH": "455", "ARMOR": "steel", "POWER": "100",
            "SIGHT": "5", "TECHLEVEL": "7", "PREREQUISITE": "A87BUILD,A87RADAR",
            "IMAGE": "A8ADMIN",
            "PIPSCALE": "MindControl", "AIBASEPLANNINGSIDE": "0",
            # 0.8.40 (docs/sync-update 7.5 item 25): the tower is a power source now, and
            # PoweredSpecial is what the four shipped plants carry and nothing else does.
            "POWEREDSPECIAL": "yes",
            # 0.8.37: player's playtest found the tower chaining vanilla Allied infantry.
            # Inert since 0.8.40 took the weapon away; kept so the feature is one line away.
            "A87.MINDCONTROLA87ONLY": "yes",
            "A87.ADMINONBUILD.ENABLED": "yes",
            "A87.ADMINONBUILD.RANGE": "12",
        },
        # docs/sync-update 7.4: the red-dot signal device. NAPSIS is Yuri's radar,
        # so Radar and its SuperWeapon are stripped on purpose; keeping either would
        # hand A87 a second radar and a Psychic Reveal it never asked for.
        "A87DOT": {
            "COST": "1000", "STRENGTH": "3000", "ARMOR": "wood", "POWER": "-50",
            "SIGHT": "10", "TECHLEVEL": "6", "PREREQUISITE": "A87BUILD,A87RADAR",
            "IMAGE": "A8DOT", "AIBASEPLANNINGSIDE": "0",
            # player 2026-10-17: 750 -> 3000 hit points, and it may be planted outside the
            # owner's build ring (beside an enemy or an allied base). That second half is
            # the engine's Adjacent distance, not PlaceAnywhere - PlaceAnywhere was measured
            # live and left the player's placement ghost red at the very cells another A87
            # building was refused, so pinning it would pin a no-op.
            "ADJACENT": "200",
            "A87.NEUTRALLURE.ENABLED": "yes",
            "A87.NEUTRALLURE.INTERVAL": "75",
        },
        # The coil keeps the shipped tesla coil's frame but points both weapon slots
        # at halved clones, so the shared [CoilBolt]/[OPCoilBolt] stay untouched.
        "A87COIL": {
            "COST": "1500", "STRENGTH": "600", "ARMOR": "steel", "POWER": "-75",
            "SIGHT": "8", "TECHLEVEL": "5",
            "PREREQUISITE": "A87BUILD,A87POWER,A87RADAR",
            "IMAGE": "NATSLA", "PRIMARY": "A87CoilBolt",
            "SECONDARY": "A87OPCoilBolt", "ISBASEDEFENSE": "yes",
            # Inherited verbatim from [TESLA], which spells the flag "true". Kept as
            # the source spells it rather than normalised, so an accidental divergence
            # from the vanilla clone shows up here instead of hiding behind a rewrite.
            "OVERPOWERABLE": "true", "AIBASEPLANNINGSIDE": "0",
            "A87.RESONANCE.ENABLED": "yes",
            "A87.RESONANCE.INTERVAL": "450",
            "A87.RESONANCE.RANGE": "7",
        },
        # The silo carries the damage-free red-dot bomb. DamageSelf is dropped on
        # purpose: the shipped silo hurts itself on launch, which a utility weapon
        # has no reason to do.
        "A87REDBOMB": {
            "COST": "5000", "STRENGTH": "1000", "ARMOR": "concrete", "POWER": "-200",
            "SIGHT": "4", "TECHLEVEL": "10", "PREREQUISITE": "A87BUILD,A87LIBR",
            "IMAGE": "A8SILO", "SUPERWEAPON": "A87RedDotSpecial",
            "BUILDLIMIT": "1", "AIBASEPLANNINGSIDE": "0",
        },
        "A87MINER": {
            "IMAGE": "A87MINER", "SPEED": "3", "TECHLEVEL": "-1", "SLAVED": "yes",
            "STRENGTH": "125", "ARMOR": "none", "SIGHT": "5", "COST": "10",
            "STORAGE": "4", "HARVESTRATE": "150",
            "A87.MEMBERVALUE": "0", "A87.GROUPCOMBAT": "no",
            "A87.NEUTRALIMMUNE": "yes",
            "A87.NEUTRALIMMUNE.ATTACKERTYPES": "A87N,A87BLUE,A87YELLOW",
        },
        # 0.8.53 (player, docs/sync-update 7.5 item 37): the graded miners a blue and a yellow
        # card turn into. Same chassis, same 150-frame pickup cadence, only the basket grows
        # - 8 and 14 against the recruit's 4, i.e. the 2x and 3.5x the design priced. They are
        # never buildable and nothing but MiningFactoryTick creates them.
        "A87MINERB": {
            "IMAGE": "A87MINERB", "SPEED": "3", "TECHLEVEL": "-1", "SLAVED": "yes",
            "STRENGTH": "125", "ARMOR": "none", "SIGHT": "5", "COST": "10",
            "STORAGE": "8", "HARVESTRATE": "150",
            "A87.MEMBERVALUE": "0", "A87.GROUPCOMBAT": "no",
            "A87.NEUTRALIMMUNE": "yes",
            "A87.NEUTRALIMMUNE.ATTACKERTYPES": "A87N,A87BLUE,A87YELLOW",
        },
        "A87MINERY": {
            "IMAGE": "A87MINERY", "SPEED": "3", "TECHLEVEL": "-1", "SLAVED": "yes",
            "STRENGTH": "125", "ARMOR": "none", "SIGHT": "5", "COST": "10",
            "STORAGE": "14", "HARVESTRATE": "150",
            "A87.MEMBERVALUE": "0", "A87.GROUPCOMBAT": "no",
            "A87.NEUTRALIMMUNE": "yes",
            "A87.NEUTRALIMMUNE.ATTACKERTYPES": "A87N,A87BLUE,A87YELLOW",
        },
        # Stage F units (docs/30 section 3). Owner/RequiredHouses are enforced by the
        # shared loop above; these entries pin every numeric value the user fixed.
        "A87ENGINEER": {
            "COST": "500", "STRENGTH": "75", "ARMOR": "none", "SPEED": "4",
            # docs/update_a87_1010 row 4: the barracks, not the vehicle factory.
            "SIGHT": "4", "TECHLEVEL": "1", "PREREQUISITE": "A87BARR",
            "IMAGE": "A87ENGINEER", "ENGINEER": "yes",
            "A87.MEMBERVALUE": "1", "A87.GROUPCOMBAT": "no",
            "A87.NEUTRALIMMUNE": "yes",
            "A87.NEUTRALIMMUNE.ATTACKERTYPES": "A87N,A87BLUE,A87YELLOW",
        },
        "A87KC": {
            # 0.8.37: the lab requirement moved from A87KC to A87FC.
            "PREREQUISITE": "A87GARA", "COST": "600", "STRENGTH": "210",
            "ARMOR": "light", "SPEED": "6", "SIGHT": "10", "TECHLEVEL": "4",
            "IMAGE": "YTNK", "ISGATTLING": "yes", "WEAPONCOUNT": "6",
            "A87.MEMBERVALUE": "3", "A87.GROUPCOMBAT": "no",
        },
        "A87KUANG": {
            "PREREQUISITE": "A87GARA", "COST": "800", "STRENGTH": "250",
            "ARMOR": "heavy", "SPEED": "7", "SIGHT": "8", "TECHLEVEL": "2",
            "PRIMARY": "A87ATGUN", "ELITEPRIMARY": "A87ATGUN", "IMAGE": "LTNK",
            "A87.MEMBERVALUE": "3", "A87.GROUPCOMBAT": "no",
            "A87.SPAWNONDEATH.TYPES": "A87BLUE",
            "A87.SPAWNONDEATH.COUNTS.ROOKIE": "1",
            "A87.SPAWNONDEATH.COUNTS.VETERAN": "3",
            "A87.SPAWNONDEATH.COUNTS.ELITE": "5",
            "A87.SPAWNONDEATH.NEUTRAL": "no", "A87.SPAWNONDEATH.AGGRESSIVE": "no",
        },
        "A87BLUE": {
            # docs/update_a87_1010 row 7: TechLevel is 1 so the spy unlock can make
            # the card buildable, and A87.SpyUnlock.Required is the real gate.
            "TECHLEVEL": "1", "COST": "0", "STRENGTH": "400", "ARMOR": "none",
            "SPEED": "5", "SIGHT": "5", "PRIMARY": "A87BlueCrash", "IMAGE": "A87BLUE",
            "PREREQUISITE": "A87BARR",
            "ALLOWEDTOSTARTINMULTIPLAYER": "no", "CANPASSIVEAQUIRE": "yes",
            "CANRETALIATE": "yes", "A87.MEMBERVALUE": "1", "A87.GROUPCOMBAT": "no",
            "A87.SPYUNLOCK.REQUIRED": "yes",
            # 0.8.53 (player): the cards convert too, into their own graded miner.
            "A87.MININGFACTORY.CONVERTIBLE": "yes",
            "A87.MININGFACTORY.MINERTYPE": "A87MINERB",
        },
        "A87YELLOW": {
            "TECHLEVEL": "1", "COST": "0", "STRENGTH": "600", "ARMOR": "none",
            "SPEED": "6", "SIGHT": "6", "PRIMARY": "A87YellowCrash", "IMAGE": "A87YELLOW",
            "PREREQUISITE": "A87BARR",
            "ALLOWEDTOSTARTINMULTIPLAYER": "no", "CANPASSIVEAQUIRE": "yes",
            "CANRETALIATE": "yes", "A87.MEMBERVALUE": "1", "A87.GROUPCOMBAT": "no",
            "A87.SPYUNLOCK.REQUIRED": "yes",
            "A87.MININGFACTORY.CONVERTIBLE": "yes",
            "A87.MININGFACTORY.MINERTYPE": "A87MINERY",
        },
        "A87FC": {
            # Rebased onto the Soviet Tesla Tank (docs/36): a heavy 300 HP chassis with the
            # electric-bolt primary, so the engine acquires and fires at ground vehicles the
            # way any Soviet tank does. The all-zero-Verses magnetic beam it used to carry
            # never let ground targets be acquired at all.
            "PREREQUISITE": "A87GARA,A87LIBR", "COST": "1200", "STRENGTH": "300",
            "ARMOR": "heavy", "SPEED": "6", "SIGHT": "8", "TECHLEVEL": "10",
            "PRIMARY": "A87TankBolt", "ELITEPRIMARY": "A87TankBoltE",
            "SECONDARY": "MagneShake", "IMAGE": "TTNK",
            "A87.MEMBERVALUE": "5", "A87.GROUPCOMBAT": "no", "A87.POSITIONSWAP": "yes",
        },
        "A87TY": {
            "PREREQUISITE": "A87GARA", "COST": "400", "STRENGTH": "50",
            "ARMOR": "heavy", "SPEED": "10", "SIGHT": "8", "TECHLEVEL": "3",
            "PRIMARY": "FlakTrackGun", "SECONDARY": "FlakTrackAAGun", "IMAGE": "HTK",
            "A87.MEMBERVALUE": "5", "A87.GROUPCOMBAT": "no",
            "A87.SPAWNONDEATH.TYPES": "A87BLUE,A87YELLOW",
            "A87.SPAWNONDEATH.COUNTS.ROOKIE": "8,2",
            "A87.SPAWNONDEATH.COUNTS.VETERAN": "8,2",
            "A87.SPAWNONDEATH.COUNTS.ELITE": "8,2",
            "A87.SPAWNONDEATH.NEUTRAL": "yes", "A87.SPAWNONDEATH.AGGRESSIVE": "no",
            "A87.NEUTRALIMMUNE": "yes",
            "A87.NEUTRALIMMUNE.ATTACKERTYPES": "A87N,A87BLUE,A87YELLOW",
        },
        "A87WX": {
            "PREREQUISITE": "A87GARA,A87LIBR", "COST": "2000", "STRENGTH": "800",
            "ARMOR": "heavy", "SPEED": "4", "SIGHT": "6", "TECHLEVEL": "7",
            "PRIMARY": "A87_120mmx", "ELITEPRIMARY": "A87_120mmx",
            "SECONDARY": "MammothTusk", "IMAGE": "MTNK",
            "A87.MEMBERVALUE": "5", "A87.GROUPCOMBAT": "no",
            "A87.SPAWNONKILL.TYPES": "A87BLUE,A87YELLOW",
            # 0.8.37: 1 blue / 1 yellow / 1 yellow + 2 blue (counts follow Types order).
            "A87.SPAWNONKILL.COUNTS.ROOKIE": "1,0",
            "A87.SPAWNONKILL.COUNTS.VETERAN": "0,1",
            "A87.SPAWNONKILL.COUNTS.ELITE": "2,1",
            "A87.SPAWNONKILL.NEUTRAL": "no", "A87.SPAWNONKILL.AGGRESSIVE": "no",
            "A87.SPAWNONKILL.VICTIMUNITS": "yes", "A87.SPAWNONKILL.VICTIMBUILDINGS": "yes",
            "A87.SPAWNONKILL.REQUIREDIFFERENTOWNER": "yes",
        },
        "A87YZJ": {
            "PREREQUISITE": "A87GARA,A87LIBR", "COST": "2000", "STRENGTH": "2000",
            "ARMOR": "medium", "SPEED": "5", "SIGHT": "8", "TECHLEVEL": "10",
            "PRIMARY": "BlimpBomb", "IMAGE": "ZEP",
            "A87.MEMBERVALUE": "0", "A87.GROUPCOMBAT": "no",
            "A87.SPAWNONKILL.TYPES": "A87BLUE",
            "A87.SPAWNONKILL.COUNTS.ROOKIE": "10",
            "A87.SPAWNONKILL.COUNTS.VETERAN": "10",
            "A87.SPAWNONKILL.COUNTS.ELITE": "10",
            "A87.SPAWNONKILL.NEUTRAL": "yes", "A87.SPAWNONKILL.AGGRESSIVE": "no",
            "A87.SPAWNONKILL.VICTIMUNITS": "yes", "A87.SPAWNONKILL.VICTIMBUILDINGS": "yes",
            "A87.SPAWNONKILL.REQUIREDIFFERENTOWNER": "yes",
        },
        # docs/update_a87_1010 rows 1-9. Only the values the table pins down are
        # checked; everything else is inherited from the cloned vanilla section.
        "A87YUN": {
            "COST": "1000", "STRENGTH": "400", "ARMOR": "heavy", "SPEED": "5",
            "SIGHT": "6", "TECHLEVEL": "2", "PREREQUISITE": "A87SHIP",
            "A87.MEMBERVALUE": "0", "A87.GROUPCOMBAT": "no",
        },
        "A87SUB": {
            "COST": "2200", "STRENGTH": "1400", "ARMOR": "heavy", "SPEED": "4",
            "SIGHT": "8", "TECHLEVEL": "2", "PREREQUISITE": "A87SHIP,A87RADAR",
            "PRIMARY": "BoomerTorpedo", "SECONDARY": "CruiseLauncher", "IMAGE": "SUB",
            "ELITEPRIMARY": "BoomerTorpedo", "ELITESECONDARY": "CruiseLauncher",
            "CLOAKABLE": "yes", "UNDERWATER": "yes",
            "NAVALTARGETING": "7", "LANDTARGETING": "2",
            "SPAWNS": "CMISL", "SPAWNSNUMBER": "2", "SPAWNREGENRATE": "80", "SPAWNRELOADRATE": "0",
            "A87.MEMBERVALUE": "0", "A87.GROUPCOMBAT": "no",
        },
        "A87DOG": {
            "COST": "200", "STRENGTH": "100", "ARMOR": "none", "SPEED": "8",
            "SIGHT": "9", "TECHLEVEL": "2", "PREREQUISITE": "A87BARR",
            "PRIMARY": "BadTeeth", "SECONDARY": "VirtualScanner", "IMAGE": "A87DOG",
            "A87.MEMBERVALUE": "0", "A87.GROUPCOMBAT": "no",
        },
        "A87DESO": {
            "COST": "600", "STRENGTH": "150", "ARMOR": "plate", "SPEED": "4",
            "SIGHT": "6", "TECHLEVEL": "8", "PREREQUISITE": "A87BARR,A87RADAR",
            "PRIMARY": "RadBeamWeapon", "SECONDARY": "A87HealPulse",
            "IMAGE": "A87DESO",
            "DEPLOYER": "yes", "DEPLOYFIRE": "yes",
            "A87.DEPLOYHEAL.ENABLED": "yes",
            "A87.DEPLOYHEAL.TYPES": "A87N,A87BLUE,A87YELLOW",
            "A87.DEPLOYHEAL.AMOUNT.ROOKIE": "20",
            "A87.DEPLOYHEAL.AMOUNT.VETERAN": "40",
            "A87.DEPLOYHEAL.AMOUNT.ELITE": "60",
            "A87.DEPLOYHEAL.RANGE": "4", "A87.DEPLOYHEAL.INTERVAL": "15",
            "A87.DEPLOYHEAL.REQUIREDEPLOYED": "yes",
            "A87.DEPLOYHEAL.AFFECTALLIES": "no",
        },
        "A87SNIPE": {
            "COST": "600", "STRENGTH": "125", "ARMOR": "none", "SPEED": "4",
            "SIGHT": "8", "TECHLEVEL": "1", "PREREQUISITE": "A87BARR,A87RADAR",
            "PRIMARY": "AWP", "IMAGE": "A87SNIPE",
            "A87.CONVERTONFIRE.ENABLED": "yes",
            # 2026-10-13 (docs/sync-update section 2): both lists cover every A87
            # infantry, so the pin lists all twelve on purpose - a silent narrowing
            # back to the three card types must fail here.
            # 0.8.53: the list is every A87 infantry, so the two graded miners join it -
            # a sniper hit on one of them now just promotes it (0.8.52 semantics).
            "A87.CONVERTONFIRE.TYPES": "A87N,A87MINER,A87MINERB,A87MINERY,A87ENGINEER,"
                                       "A87BLUE,A87YELLOW,A87DOG,A87DESO,A87SNIPE,A87SPY,"
                                       "A87IVAN,A87TANY,A87PROTO",
            "A87.CONVERTONFIRE.VICTIMTYPES": "A87N,A87MINER,A87MINERB,A87MINERY,"
                                             "A87ENGINEER,A87BLUE,A87YELLOW,A87DOG,A87DESO,"
                                             "A87SNIPE,A87SPY,A87IVAN,A87TANY,A87PROTO",
        },
        "A87SPY": {
            "COST": "1000", "STRENGTH": "100", "ARMOR": "flak", "SPEED": "4",
            "SIGHT": "9", "TECHLEVEL": "5", "PREREQUISITE": "A87BARR,A87LIBR",
            "IMAGE": "A87SPY", "INFILTRATE": "yes",
            "A87.SPYUNLOCK.SOURCE": "yes",
            "A87.SPYUNLOCK.TYPES": "A87BLUE,A87YELLOW",
            "A87.NEUTRALIMMUNE": "yes",
            "A87.NEUTRALIMMUNE.ATTACKERTYPES": "A87N,A87BLUE,A87YELLOW",
        },
        "A87IVAN": {
            "COST": "1000", "STRENGTH": "125", "ARMOR": "none", "SPEED": "4",
            "SIGHT": "6", "TECHLEVEL": "5", "PREREQUISITE": "A87BARR",
            "PRIMARY": "IvanBomber", "IMAGE": "A87IVAN",
            "A87.SPAWNONKILL.TYPES": "A87BLUE",
            "A87.SPAWNONKILL.COUNTS.ROOKIE": "3",
            "A87.SPAWNONKILL.COUNTS.VETERAN": "3",
            "A87.SPAWNONKILL.COUNTS.ELITE": "3",
            "A87.SPAWNONKILL.NEUTRAL": "yes", "A87.SPAWNONKILL.AGGRESSIVE": "no",
            "A87.SPAWNONKILL.VICTIMUNITS": "yes",
            "A87.SPAWNONKILL.VICTIMBUILDINGS": "yes",
            "A87.SPAWNONKILL.VICTIMINFANTRY": "no",
            "A87.NEUTRALIMMUNE": "yes",
            "A87.NEUTRALIMMUNE.ATTACKERTYPES": "A87N,A87BLUE,A87YELLOW",
        },
        "A87TANY": {
            "COST": "2000", "STRENGTH": "200", "ARMOR": "flak", "SPEED": "6",
            "SIGHT": "8", "TECHLEVEL": "9", "PREREQUISITE": "A87BARR,A87LIBR",
            "PRIMARY": "A87DoublePistols", "SECONDARY": "A87Sapper", "IMAGE": "A87TANY",
            "A87.SPAWNONKILL.TYPES": "A87BLUE,A87YELLOW",
            "A87.SPAWNONKILL.COUNTS.ROOKIE": "3,0",
            "A87.SPAWNONKILL.COUNTS.VETERAN": "2,1",
            "A87.SPAWNONKILL.COUNTS.ELITE": "0,3",
            "A87.SPAWNONKILL.INFANTRYCOUNTS.ROOKIE": "1,0",
            "A87.SPAWNONKILL.INFANTRYCOUNTS.VETERAN": "0,1",
            "A87.SPAWNONKILL.INFANTRYCOUNTS.ELITE": "0,1",
            "A87.SPAWNONKILL.NEUTRAL": "no", "A87.SPAWNONKILL.AGGRESSIVE": "no",
            "A87.SPAWNONKILL.VICTIMUNITS": "yes",
            "A87.SPAWNONKILL.VICTIMBUILDINGS": "yes",
            "A87.SPAWNONKILL.VICTIMINFANTRY": "yes",
        },
        # docs/sync-update 7.2: the A87 prototype is a Brute with doubled health and
        # halved damage that hands out a card every tenth hit it takes.
        "A87PROTO": {
            "COST": "500", "STRENGTH": "400", "ARMOR": "plate", "SPEED": "6",
            "SIGHT": "8", "TECHLEVEL": "5", "PREREQUISITE": "A87BARR",
            "PRIMARY": "A87ProtoPunch", "ELITEPRIMARY": "A87ProtoPunch",
            "SECONDARY": "A87ProtoSmash", "ELITESECONDARY": "A87ProtoSmash",
            "IMAGE": "A87PROTO",
            "A87.MEMBERVALUE": "0", "A87.GROUPCOMBAT": "no",
            "A87.HITSPAWN.ENABLED": "yes",
            "A87.HITSPAWN.THRESHOLD": "10",
            "A87.HITSPAWN.TYPES.ROOKIE": "A87BLUE",
            "A87.HITSPAWN.TYPES.VETERAN": "A87YELLOW",
            "A87.HITSPAWN.TYPES.ELITE": "A87YELLOW",
            "A87.HITSPAWN.NEUTRAL": "no", "A87.HITSPAWN.AGGRESSIVE": "no",
            "A87.HITSPAWN.REQUIREDIFFERENTOWNER": "yes",
        },
    }
    for object_id, values in expected.items():
        section = sections[object_id]
        require(section.get("OWNER") == "ZJTRCountry", f"{object_id} owner is not exclusive")
        require(section.get("REQUIREDHOUSES") == "ZJTRCountry", f"{object_id} RequiredHouses is wrong")
        for key, value in values.items():
            require(section.get(key) == value, f"{object_id} {key} is {section.get(key)!r}, expected {value!r}")

    # 0.8.43 (player): neutral A87 cards must not attack the faction's utility units - the
    # engineer, the mining vehicle and its miner, the Tianyin tank and the spy. 0.8.44 (player)
    # adds the mobile-form MCV: the deployed yard is already covered by the building rule,
    # but the truck was fair game. The protection reuses 0.8.28's A87.NeutralImmune
    # (acquisition filter plus manual-fire refusal), so the gate pins the exact set instead
    # of only the rows: a stray copy on a combat type would silently make it unkillable for
    # neutral cards, which nobody asked for.
    utility_immune = {"A87IVAN", "A87ENGINEER", "A87MM", "A87MINER", "A87TY", "A87SPY",
                      "A87BASEM",
                      # 0.8.53: the two graded miners are the same harvest tool.
                      "A87MINERB", "A87MINERY"}
    immune = {oid for oid, fields in sections.items()
              if fields.get("A87.NEUTRALIMMUNE") == "yes"}
    missing = sorted(utility_immune - immune)
    require(not missing, f"types that must be left alone by neutral A87 lost the immunity: {missing}")
    extra = sorted(immune - utility_immune)
    require(not extra,
            f"A87.NeutralImmune leaked onto types player did not name: {extra}; neutral A87 "
            "would stop attacking them")
    for oid in sorted(utility_immune):
        actual = sections[oid].get("A87.NEUTRALIMMUNE.ATTACKERTYPES")
        require(actual == "A87N,A87BLUE,A87YELLOW",
                f"{oid} A87.NeutralImmune.AttackerTypes is {actual!r}, expected the three "
                "neutral card types and nothing else")

    # 0.8.53 (player): who the mining factory may swallow, and what it gets for them. The set
    # is pinned in both directions on purpose - a fourth convertible type would hand the
    # factory free miners nobody designed (a spy eaten for a miner is not a trade the player
    # agreed to), and a missing MinerType would silently downgrade a card to the basic
    # 4-basket miner, which is the whole point of the batch.
    miner_grades = {"A87N": "A87MINER", "A87BLUE": "A87MINERB", "A87YELLOW": "A87MINERY"}
    convertible = {oid for oid, fields in sections.items()
                   if fields.get("A87.MININGFACTORY.CONVERTIBLE") == "yes"}
    require(convertible == set(miner_grades),
            f"A87.MiningFactory.Convertible is on {sorted(convertible)}, expected "
            f"{sorted(miner_grades)} - the recruit plus the two cards player named")
    for oid, miner_type in sorted(miner_grades.items()):
        actual = sections[oid].get("A87.MININGFACTORY.MINERTYPE")
        require(actual == miner_type,
                f"{oid} A87.MiningFactory.MinerType is {actual!r}, expected {miner_type}")
        require(sections[miner_type].get("SLAVED") == "yes",
                f"{miner_type} is not Slaved=yes, so no SlaveManager can host it")

    # The graded basket sizes are the efficiency promise itself: 4 / 8 / 14 at the same
    # 150-frame pickup cadence is exactly 1x / 2x / 3.5x per delivery.
    for oid, storage in (("A87MINER", "4"), ("A87MINERB", "8"), ("A87MINERY", "14")):
        require(sections[oid].get("STORAGE") == storage,
                f"{oid} Storage is {sections[oid].get('STORAGE')!r}, expected {storage}")
        require(sections[oid].get("HARVESTRATE") == "150",
                f"{oid} HarvestRate is {sections[oid].get('HARVESTRATE')!r}, expected 150 - "
                "the grade is carried by the basket, not by a faster pickup")

    # 0.8.53 (player): the deployed factory's gun. Both slots must be worth the same 30, because
    # GarrisonGunTick reads the *primary* damage as the denominator of the summed shot and
    # then lets the engine multiply it into whichever slot the target needs - a different AA
    # number would silently bill the air shots at a different multiple.
    garrison_guns = {
        "A87GarrisonGun": {"DAMAGE": "30", "ROF": "20", "RANGE": "5.5",
                           "PROJECTILE": "InvisibleLow", "WARHEAD": "HARVWH"},
        # FlakProj is the shared AA bullet (AA=yes, AG=no); the ground gun's InvisibleLow
        # cannot reach a plane, which is why vanilla [FLAKT] splits the two the same way.
        "A87GarrisonAA": {"DAMAGE": "30", "PROJECTILE": "FlakProj", "WARHEAD": "FlakGuyWH"},
    }
    for weapon_id, values in garrison_guns.items():
        # parse_ini uppercases every section name, and these IDs are mixed case.
        section = sections.get(weapon_id.upper())
        require(section is not None, f"weapon section [{weapon_id}] is missing")
        for key, value in values.items():
            require(section.get(key) == value,
                    f"{weapon_id} {key} is {section.get(key)!r}, expected {value}")
    require(sections["A87MMM"].get("PRIMARY") == "A87GarrisonGun"
            and sections["A87MMM"].get("SECONDARY") == "A87GarrisonAA",
            "A87MMM must carry the garrison gun in Primary and its AA twin in Secondary")
    require(sections["A87MMM"].get("CANOCCUPYFIRE") is None,
            "A87MMM still has CanOccupyFire: per-occupant garrison shots and the summed "
            "garrison gun would bill the same damage twice")
    # The truck keeps its old rule: no gun of its own, its crew shoots from the open top.
    require(sections["A87MM"].get("PRIMARY") is None,
            "A87MM grew a primary weapon - the mobile form is supposed to be a fortress, "
            "not a gunship (player kept the 载具形态 logic unchanged)")

    base_units = sections["GENERAL"].get("BASEUNIT", "").split(",")
    require("A87BASEM" in base_units, "A87BASEM missing from BaseUnit")
    require("A87MM" not in base_units, "A87MM must not be a skirmish BaseUnit")

    # 0.8.42 (player): the depot's TechLevel. The skirmish tech level tops out at 10, so 15 did
    # not mean "late game" - it meant "no sidebar icon, ever", and A87BASEM names A87REPA in
    # its Prerequisite, so the pair player reported as unbuildable is one defect. Pin the depot's
    # level and hold every A87 techno inside the game's own range, because a silent 11+ is
    # invisible from every log the harness can read.
    require(sections["A87REPA"].get("TECHLEVEL") == "6",
            f"A87REPA TechLevel is {sections['A87REPA'].get('TECHLEVEL')!r}; the vanilla GADEPT "
            "is 6 and anything above 10 is unbuildable in a normal game")
    require(sections["A87BASEM"].get("TECHLEVEL") == "10",
            f"A87BASEM TechLevel is {sections['A87BASEM'].get('TECHLEVEL')!r}, expected 10")
    for object_id in sorted(
            value for registry in ("INFANTRYTYPES", "VEHICLETYPES", "BUILDINGTYPES")
            for value in sections[registry].values() if value.startswith("A87")):
        level = sections[object_id].get("TECHLEVEL")
        if level is None:
            continue
        number = int(level)
        require(number == -1 or 0 <= number <= 10,
                f"{object_id} TechLevel is {number}; -1 or 0..10 only, because the game's own "
                "tech level never exceeds 10 and anything higher is never buildable")

    # 0.8.42 (player): the role lists. Each of these keys is a list the engine reads as "which
    # building fills this role FOR THIS HOUSE": it keeps the first entry whose Owner bit is set
    # for the house's country and HouseClass::UpdateAI dereferences the result without a null
    # check. Vanilla entries only ever carry the ten vanilla countries, so an AI-controlled A87
    # house got a null pointer and died with C0000005 at 004F671D (player's dump: two ZJTRCountry
    # houses, IsHumanPlayer=1 and =0, and the AI one crashed). BaseUnit, BuildConst and
    # PrerequisiteBarracks already carried an A87 entry; this pins the rest, and pins the order
    # too, because the scan stops at the first match and a vanilla house must keep winning.
    role_lists = (
        ("GENERAL", "BASEUNIT", "A87BASEM"),
        ("GENERAL", "REPAIRBAY", "A87REPA"),
        ("GENERAL", "SHIPYARD", "A87SHIP"),
        ("GENERAL", "HARVESTERUNIT", "A87MM"),
        ("GENERAL", "PREREQUISITEPOWER", "A87POWER"),
        ("GENERAL", "PREREQUISITEFACTORY", "A87GARA"),
        ("GENERAL", "PREREQUISITEBARRACKS", "A87BARR"),
        ("GENERAL", "PREREQUISITERADAR", "A87RADAR"),
        ("GENERAL", "PREREQUISITETECH", "A87LIBR"),
        ("GENERAL", "PREREQUISITEPROC", "A87MMM"),
        ("GENERAL", "PREREQUISITEPROCALTERNATE", "A87MM"),
        ("AI", "BUILDCONST", "A87BASE"),
        ("AI", "BUILDPOWER", "A87POWER"),
        ("AI", "BUILDREFINERY", "A87MMM"),
        ("AI", "BUILDBARRACKS", "A87BARR"),
        ("AI", "BUILDTECH", "A87LIBR"),
        ("AI", "BUILDWEAPONS", "A87GARA"),
        ("AI", "ALLIEDBASEDEFENSES", "A87FLAK"),
        ("AI", "BUILDRADAR", "A87RADAR"),
        ("AI", "CONCRETEWALLS", "A87WALL"),
        ("AI", "BUILDNAVALYARD", "A87SHIP"),
        ("AI", "BUILDDUMMY", "A87BELIEF"),
    )
    for section_name, key, a87_type in role_lists:
        entries = [item.strip() for item in sections[section_name].get(key, "").split(",")
                   if item.strip()]
        require(a87_type in entries,
                f"[{section_name}] {key} does not list {a87_type}: an A87 house scans this list "
                "for its own version of the building and the engine dereferences the empty result")
        require(entries.index(a87_type) == len(entries) - 1,
                f"[{section_name}] {key} must keep {a87_type} after the vanilla entries: the "
                "scan takes the first owner match and every vanilla house has to keep winning")

    # 0.8.37 (docs/sync-update section 2): the infantry build-tray order. The tray is
    # NOT sorted by the [InfantryTypes] registration order - Phobos compares
    # CameoPriority first (greater wins) and only then falls back to the vanilla
    # AIBasePlanningSide / TechLevel / Cost / UIName chain. Pinning the whole table
    # here is what keeps a future "cleanup" from silently re-scrambling the sidebar.
    cameo_order = (
        ("A87N", 12), ("A87DOG", 11), ("A87ENGINEER", 10), ("A87PROTO", 9),
        ("A87BLUE", 8), ("A87YELLOW", 7), ("A87SNIPE", 6), ("A87DESO", 5),
        ("A87IVAN", 4), ("A87SPY", 3), ("A87TANY", 2), ("A87MINER", 1),
    )
    for object_id, priority in cameo_order:
        actual = sections[object_id].get("CAMEOPRIORITY")
        require(actual == str(priority),
                f"{object_id} CAMEOPRIORITY is {actual!r}, expected {priority!r}")
    priorities = [int(sections[object_id]["CAMEOPRIORITY"]) for object_id, _ in cameo_order]
    require(len(set(priorities)) == len(priorities),
            "A87 infantry CameoPriority values must be distinct or the tray order is undefined")

    # 0.8.38 (docs/sync-update 7.5 item 21): the mutual-hostility pulse. It is on every A87
    # techno including the buildings, because one section serves both owners - a neutral
    # card is an A87BLUE instance owned by the Neutral house, so the switch cannot live on
    # the house. The generator applies it as one sweep over the three registries, so the
    # gate re-derives that sweep from the registries instead of trusting a list that would
    # silently rot the next time a unit is added. 0.8.39 (item 22) subtracts the four
    # utility members whose primary is a tool rather than a gun; that exclusion is the
    # design, so the gate has to hold it open instead of just counting. 0.8.53 adds the two
    # graded miners to the same exclusion - same SHOVEL harvest tool, same reason.
    exemption = frozenset(("A87MINER", "A87MINERB", "A87MINERY",
                           "A87ENGINEER", "A87SPY", "A87IVAN"))
    pulsed = {oid for oid, fields in sections.items()
              if fields.get("A87.NEUTRALHOSTILITY.ENABLED") == "yes"}
    registered_a87 = {value for registry in ("INFANTRYTYPES", "VEHICLETYPES", "BUILDINGTYPES")
                      for value in sections[registry].values() if value.startswith("A87")}
    expected_pulsed = registered_a87 - exemption
    missing = sorted(expected_pulsed - pulsed)
    require(not missing, f"A87 technos without A87.NeutralHostility.Enabled: {missing}")
    opted_out = sorted(pulsed & exemption)
    require(not opted_out,
            f"non-combat members were given the hostility pulse after all: {opted_out}")
    extra = sorted(pulsed - registered_a87)
    require(not extra,
            f"A87.NeutralHostility.Enabled leaked onto non-techno sections: {extra}")
    require("Crash" not in pulsed and "A87CrashWH" not in pulsed,
            "weapon and warhead sections must not carry techno keys")

    # 0.8.39 (docs/sync-update 7.5 item 23) / 0.8.40 (item 25): the A8 admin's on-placement
    # card sweep, and the weapon it used to have. The radius is pinned in the rules now: it
    # used to be derived from the tower's mind-control weapon, and that weapon is gone, so a
    # missing Range would silently collapse the sweep to the tower's Sight of 5.
    admin = sections["A87ADMIN"]
    require(admin.get("A87.ADMINONBUILD.ENABLED") == "yes",
            "A87ADMIN lost A87.AdminOnBuild.Enabled")
    require(admin.get("A87.ADMINONBUILD.RANGE") == "12",
            f"A87ADMIN A87.AdminOnBuild.Range is {admin.get('A87.ADMINONBUILD.RANGE')!r}, "
            "expected the 12 the mind-control weapon used to imply")
    targets = admin.get("A87.ADMINONBUILD.TYPES", "").split(",")
    roster = {v for table in ("INFANTRYTYPES","VEHICLETYPES","BUILDINGTYPES","AIRCRAFTTYPES")
              for v in sections[table].values() if v.startswith("A87")}
    require(set(targets) == roster and len(targets) == len(roster) == 42,
            f"admin roster mismatch: {set(targets) ^ roster}, entries={len(targets)}")
    require("PRIMARY" not in admin and "SECONDARY" not in admin,
            "A87ADMIN must carry no weapon since 0.8.40 - it no longer mind-controls")
    require("POWERED" not in admin,
            "A87ADMIN must not require power: as a power source it would shut itself down "
            "in a brownout and never bring the base back up")
    require(admin.get("POWEREDSPECIAL") == "yes",
            "A87ADMIN must carry PoweredSpecial like the power plants it now resembles")
    for other in ("A87BELIEF", "A87FLAK", "A87COIL", "A87DOT"):
        require("A87.ADMINONBUILD.ENABLED" not in sections[other],
                f"{other} must not carry the admin's on-build sweep")


    # Stage F producibility and clone-residue rules (docs/30 sections 2.1/3.5/3.7).
    # Blue/Yellow cards keep none of the GI deploy abilities. Since 0.8.28 they do carry a
    # prerequisite and TechLevel=1 because docs/update_a87_1010 row 7 makes them a spy
    # unlock; A87.SpyUnlock.Required is what keeps them out of the sidebar until then.
    #
    # 0.8.53 follow-up (player: "blue and yellow cards still cannot enter the A87 mining
    # factory"): the occupy family is no longer one of the forbidden abilities. Whether an
    # infantry may walk into an occupation-capable building is decided by the stock rule
    # the Phobos click path itself reads - CanBeOccupied and (Occupier or Assaulter) - so
    # leaving the cards without Occupier is exactly what kept them out while the recruit
    # could board (docs/77's player right-click proof ran on A87N, which has it). The blast
    # radius is small on purpose and re-checked here: A87MMM is the only A87 building that
    # is CanBeOccupied, so the family buys garrison of the mining factory (and, as in
    # vanilla, of any neutral occupation-capable structure this house comes to own), plus a
    # place in the factory's garrison sum once the 20-miner roster is full.
    for object_id, occupy_weapon in (("A87BLUE", "A87BlueCrash"),
                                     ("A87YELLOW", "A87YellowCrash")):
        card = sections[object_id]
        require(card.get("PREREQUISITE") == "A87BARR", f"{object_id} prerequisite is wrong")
        require("SECONDARY" not in card, f"{object_id} kept the GI secondary weapon")
        require(card.get("OCCUPIER") == "yes",
                f"{object_id} has no Occupier, so the engine will refuse to let it "
                "garrison the mining factory")
        require(card.get("OCCUPYWEAPON") == occupy_weapon,
                f"{object_id} OCCUPYWEAPON is {card.get('OCCUPYWEAPON')!r}, expected the "
                f"card's own {occupy_weapon}")
        require("DEPLOYER" not in card, f"{object_id} kept the GI deploy ability")
    require("FORBIDDENHOUSES" not in sections["A87ENGINEER"], "A87ENGINEER kept Yuri's ForbiddenHouses")
    # 0.8.37: Kuangchuan's kill spawn was removed outright, so the whole key family
    # has to be gone - a leftover A87.SpawnOnKill.Types would silently re-arm it.
    for key in [k for k in sections["A87KUANG"] if k.startswith("A87.SPAWNONKILL")]:
        require(False, f"A87KUANG still carries kill-spawn key {key}")
    for object_id in ("A87KC", "A87KUANG", "A87FC", "A87TY", "A87WX", "A87YZJ"):
        require(object_id not in base_units, f"{object_id} must not be a skirmish BaseUnit")
    for object_id, keys in (
        ("A87TY", ("PASSENGERS", "PIPSCALE", "SIZELIMIT")),
        ("A87BLUE", ("PASSENGERS", "PIPSCALE")),
        ("A87YELLOW", ("PASSENGERS", "PIPSCALE")),
    ):
        for key in keys:
            require(key not in sections[object_id], f"{object_id} kept transport key {key}")

    # Weapon table (docs/30 section 3.3-3.9). The cards must own independent weapons
    # so the shared [Crash] used by A87N and the mining-factory crew never changes.
    expected_weapons = {
        "CRUISELAUNCHER": {"SPAWNER": "yes", "BURST": "2", "MINIMUMRANGE": "8", "RANGE": "20"},
        "A87ATGUN": {"DAMAGE": "80", "ROF": "50", "RANGE": "5"},
        # docs/sync-update 7.2: the prototype's punch and smash are half of the
        # shared [Punch]/[Smash] (both 100), cloned so the Yuri Brute is untouched.
        "A87PROTOPUNCH": {"DAMAGE": "50", "ROF": "60", "RANGE": "1.4", "WARHEAD": "Battering"},
        "A87PROTOSMASH": {"DAMAGE": "50", "ROF": "60", "RANGE": "1.1", "WARHEAD": "Smashing"},
        # docs/sync-update 7.3: a mind-control weapon's Damage IS its link count, so
        # this clone is what gives the A8 admin its eight units. The shared
        # [MultipleMindControlTower] must keep its vanilla 3.
        "A87MINDBLAST": {"DAMAGE": "8", "ROF": "100", "RANGE": "12", "WARHEAD": "Controller"},
        "A87BLUECRASH": {"DAMAGE": "40", "ROF": "15", "RANGE": "6"},
        "A87YELLOWCRASH": {"DAMAGE": "60", "ROF": "15", "RANGE": "8"},
        "A87SWAPBEAM": {"DAMAGE": "5000", "ROF": "20", "RANGE": "12", "ISMAGBEAM": "yes"},
        "A87SWAPBEAME": {"DAMAGE": "10000", "ROF": "20", "RANGE": "12"},
        "A87_120MMX": {"DAMAGE": "80", "ROF": "80", "RANGE": "5.75"},
        # docs/sync-update 7.4: the resonance coil halves the shipped tesla coil by
        # cloning both of its weapons, so the shared pair never moves.
        "A87COILBOLT": {
            "DAMAGE": "100", "ROF": "80", "RANGE": "7", "WARHEAD": "Electric",
            "REPORT": "TeslaCoilAttack", "ISELECTRICBOLT": "true",
        },
        "A87OPCOILBOLT": {
            "DAMAGE": "150", "ROF": "80", "RANGE": "8", "WARHEAD": "Electric",
            "REPORT": "TeslaCoilSuper", "ISELECTRICBOLT": "true", "ISALTERNATECOLOR": "true",
        },
        # docs/sync-update 7.4: the A8 statue wears GAPILL, so it halves the pill
        # box's own [Vulcan2] by cloning it rather than editing the shared section.
        "A87PILLGUN": {
            "DAMAGE": "25", "ROF": "26", "RANGE": "5.5", "WARHEAD": "SA",
            "PROJECTILE": "InvisibleLow", "REPORT": "PillboxAttack",
        },
    }
    for weapon, values in expected_weapons.items():
        section = sections[weapon]
        for key, value in values.items():
            require(section.get(key) == value, f"{weapon} {key} is {section.get(key)!r}, expected {value!r}")
    missile = sections[sections["A87SUB"]["SPAWNS"]]
    require(missile.get("SPAWNED") == "yes" and missile.get("MISSILESPAWN") == "yes",
            "A87SUB needs a spawned cruise missile for its land attack")
    require(sections["A87SWAPBEAM"].get("ISMAGBEAM") == "yes", "A87SwapBeam lost IsMagBeam")
    require(sections["A87SWAPBEAM"].get("MINIMUMRANGE") == "3", "A87SwapBeam lost MinimumRange")
    require(sections["A87FC"].get("SECONDARY") == "MagneShake", "A87FC building weapon is not MagneShake")
    # The swap warhead must never apply the 5000 beam strength as real damage.
    swap_verses = sections["A87SWAPWH"].get("VERSES", "")
    require(swap_verses, "A87SwapWH has no Verses")
    require(all(part.strip().startswith("0%") for part in swap_verses.split(",")), "A87SwapWH deals conventional damage")
    require(sections["A87SWAPWH"].get("AFFECTSALLIES", "").lower() == "no", "A87SwapWH must not affect allies")
    require(sections["CRASH"].get("DAMAGE") == "25", "shared [Crash] was modified")
    # docs/sync-update 7.2: the prototype halves its weapons by cloning them. The
    # shared Brute sections must keep their original 100, or the vanilla Brute and
    # every other user of [Punch]/[Smash] would silently lose half their damage.
    require(sections["PUNCH"].get("DAMAGE") == "100", "shared [Punch] was modified")
    require(sections["SMASH"].get("DAMAGE") == "100", "shared [Smash] was modified")
    # Same story for the statue: [Vulcan2] is the pill box's stock gun, shared with
    # GAPILL itself and every other vanilla user, so halving it must have been done
    # through the [A87PillGun] clone instead.
    require(sections["VULCAN2"].get("DAMAGE") == "50", "shared [Vulcan2] was modified")
    require(sections["GAPILL"].get("PRIMARY") == "Vulcan2", "shared [GAPILL] was modified")
    # docs/sync-update 7.3: the admin's eight links are expressed by its own weapon,
    # so the shared Yuri tower must still hold three or every other user changes too.
    require(sections["MULTIPLEMINDCONTROLTOWER"].get("DAMAGE") == "3",
            "shared [MultipleMindControlTower] was modified")
    # docs/sync-update 7.4: the coil is halved by cloning, so the shipped pair must
    # keep 200/300. Editing them instead would quietly halve every Soviet tesla coil.
    require(sections["COILBOLT"].get("DAMAGE") == "200", "shared [CoilBolt] was modified")
    require(sections["OPCOILBOLT"].get("DAMAGE") == "300", "shared [OPCoilBolt] was modified")
    # Compare every effective key, including the audio, arc, speed and supercharged colour.
    for weapon in ("COILBOLT", "OPCOILBOLT"):
        original = sections[weapon]
        clone = sections["A87" + weapon]
        for key in (original.keys() | clone.keys()) - {"DAMAGE"}:
            require(clone.get(key) == original.get(key),
                    f"A87{weapon} {key} is {clone.get(key)!r}, expected {original.get(key)!r}")

    # ---------------------------------------------------------------------------
    # docs/sync-update 7.4: the red-dot bomb.
    # The whole point is a nuke that does nothing. The shipped nuke's damage carrier
    # is the hardcoded [NukePayload] weapon, fired by the descending missile, and it
    # is shared with the real Soviet nuke, so it can never be edited. The only
    # rules-level lever is the carrier warhead's NukeMaker flag: with it off the
    # descending missile is never spawned, so [NukePayload] is never reached.
    # ---------------------------------------------------------------------------
    require(sections["NUKEPAYLOAD"].get("DAMAGE") == "600",
            "shared [NukePayload] was modified; the real nuke would lose its damage")
    require(sections["NUKEPAYLOAD"].get("WARHEAD") == "NUKE",
            "shared [NukePayload] no longer points at [NUKE]")
    require(sections["NUKE"].get("DAMAGE", "") in ("", "0"),
            "shared [NUKE] warhead was given damage")
    require(sections["A87REDDOTMAKER"].get("NUKEMAKER", "").lower() == "no",
            "A87RedDotMaker must set NukeMaker=no or the descending nuke does damage")
    require(sections["A87REDDOTCARRIER"]["PROJECTILE"] == "A87GrubUp"
            and sections["A87GRUBUP"]["IMAGE"] == "A8GRUB"
            and sections["GIANTNUKEUP"]["IMAGE"] == "NKMSLUP", "red dot carrier art isolation")
    for key in ("ARM","SHADOW","ACCELERATION","VERTICAL","DETONATIONALTITUDE","FIRERSPALETTE"):
        require(sections["A87GRUBUP"][key] == sections["GIANTNUKEUP"][key], f"carrier mismatch {key}")
    with open(os.path.join(ROOT,"mod","a8grub.shp"),"rb") as stream:
        require(stream.read(8)==struct.pack("<4H",0,68,288,2),"invalid A8GRUB SHP")
    require(sections["A87REDDOTCARRIER"].get("WARHEAD") == "A87RedDotMaker",
            "A87RedDotCarrier no longer fires A87RedDotMaker")
    require(sections["A87REDDOTSPECIAL"].get("WEAPONTYPE") == "A87RedDotCarrier",
            "A87RedDotSpecial no longer fires the A87 carrier")
    require(sections["A87REDDOTSPECIAL"].get("ACTION", "").lower() == "nuke",
            "A87RedDotSpecial must keep Action=Nuke so targeting matches the real nuke")
    # 0.8.41: registered, not merely defined. The engine builds each house's superweapon
    # list from [SuperWeaponTypes], so a type that is only written as its own section is
    # invisible: the silo is buildable, powered and completely inert. That is how it
    # shipped from 0.8.33 to 0.8.40 - found by reading HouseClass::Supers on the real
    # machine and counting twelve vanilla entries with no A87 one.
    registry = sections["SUPERWEAPONTYPES"]
    require("A87RedDotSpecial" in registry.values(),
            "[SuperWeaponTypes] does not register A87RedDotSpecial, so the red-dot silo "
            "never grants its superweapon")
    require(registry.get("13") == "A87RedDotSpecial",
            f"[SuperWeaponTypes] 13 is {registry.get('13')!r}, expected A87RedDotSpecial")
    for slot, expected in (("1", "NukeSpecial"), ("12", "PsychicRevealSpecial")):
        require(registry.get(slot) == expected,
                f"[SuperWeaponTypes] {slot} is {registry.get(slot)!r}, expected {expected}")
    # The visual burst is a separate warhead so the silhouette survives while the
    # damage stays at zero. Both guarantees are checked independently.
    require(sections["WARHEADS"].get("105") == "BlimpHEEffect",
            "[Warheads] lost its last stock entry")
    for warhead in ("A87REDDOTMAKER", "A87REDDOTBLAST"):
        verses = sections[warhead].get("VERSES", "")
        require(verses, f"{warhead} has no Verses")
        require(all(part.strip().startswith("0%") for part in verses.split(",")),
                f"{warhead} deals conventional damage")
        require(sections[warhead].get("CELLSPREAD") == "0", f"{warhead} has a cell spread")
        require(sections[warhead].get("PERCENTATMAX") == "0", f"{warhead} has PercentAtMax")
    require(sections["A87REDDOTBLAST"].get("ANIMLIST") == "NUKEANIM",
            "A87RedDotBlast lost the nuke mushroom animation")
    require(sections["A87REDDOTBLAST"].get("RADLEVEL", "0") in ("", "0"),
            "A87RedDotBlast irradiates the ground")
    require(sections["CONTROLLER"].get("MINDCONTROL", "").lower() == "yes",
            "the [Controller] warhead is no longer a mind-control warhead")
    # The A87 wall must stay a wall; dropping Wall=yes would turn it into an
    # ordinary building that can no longer be placed segment by segment.
    require(sections["A87WALL"].get("WALL", "").lower() == "yes", "A87WALL is not a wall")
    require(sections["A87CLON"].get("CLONING", "").lower() == "no",
            "A87CLON must not enable vanilla cloning")
    for object_id, weapon in (("A87BLUE", "A87BlueCrash"), ("A87YELLOW", "A87YellowCrash")):
        require(sections[object_id].get("PRIMARY") == weapon, f"{object_id} primary is not its own card weapon")

    # Spawn vectors: type list and every rank count must agree in width (docs/30 6.1.9).
    for object_id in ("A87KUANG", "A87TY", "A87WX", "A87YZJ"):
        section = sections[object_id]
        for prefix in ("A87.SPAWNONDEATH", "A87.SPAWNONKILL"):
            if f"{prefix}.TYPES" not in section:
                continue
            width = len(section[f"{prefix}.TYPES"].split(","))
            for rank in ("ROOKIE", "VETERAN", "ELITE"):
                key = f"{prefix}.COUNTS.{rank}"
                require(key in section, f"{object_id} missing {key}")
                require(len(section[key].split(",")) == width, f"{object_id} {key} width mismatch")
    # Only Wanxiang and Caviar use the kill path, and only against units/buildings.
    for object_id in ("A87WX", "A87YZJ"):
        section = sections[object_id]
        require(section.get("A87.SPAWNONKILL.VICTIMUNITS", "").lower() == "yes", f"{object_id} must affect units")
        require(section.get("A87.SPAWNONKILL.VICTIMBUILDINGS", "").lower() == "yes", f"{object_id} must affect buildings")
        require(section.get("A87.SPAWNONKILL.REQUIREDIFFERENTOWNER", "").lower() == "yes", f"{object_id} must require a different owner")

    require("A87BASE" in sections["AI"].get("BUILDCONST", "").split(","), "A87BASE missing from BuildConst")
    require("A87BARR" in sections["GENERAL"].get("PREREQUISITEBARRACKS", "").split(","), "A87BARR missing from PrerequisiteBarracks")
    require(sections["GENERICPREREQUISITES"].get("A87BUILD") == "A87BASE", "A87BUILD generic prerequisite is wrong")
    require(sections["CRASH"].get("DAMAGE") == "25", "Crash damage is wrong")
    require(sections["CRASH"].get("ROF") == "15", "Crash ROF is wrong")
    require(sections["CRASH"].get("RANGE") == "4", "Crash range is wrong")
    # 0.8.46 (player): the cross-group attack permission is cancelled, so the crash
    # warhead no longer needs to hurt allies - it must stay on the engine default.
    require(sections["A87CRASHWH"].get("AFFECTSALLIES", "").lower() == "no",
            "A87CrashWH must not permit friendly-fire damage any more")
    require("DEPLOYER" not in sections["A87N"], "A87N inherited the GI deploy ability")
    require(sections["A87N"].get("OCCUPIER") == "yes", "A87N lost its fortress occupy ability")
    require("UPGRADES" not in sections["A87POWER"], "A87POWER inherited Allied power upgrades")
    for object_id in ("A87RADAR", "A87LIBR", "A87BELIEF"):
        require("SUPERWEAPON" not in sections[object_id], f"{object_id} inherited an undeclared superweapon")

    belief = sections["A87BELIEF"]
    # The statue wears GAPILL now, so it carries exactly one gun of its own. What it
    # must not inherit is any Gattling staging key: GAPILL has none, and a leftover
    # one would silently add a second, unhalved weapon next to the cloned pill gun.
    forbidden_belief_keys = (
        "SECONDARY", "ELITEPRIMARY", "ELITESECONDARY", "ISGATTLING", "TURRETCOUNT",
        "WEAPONCOUNT", "WEAPON1", "WEAPON2", "WEAPON3", "WEAPON4", "WEAPON5", "WEAPON6",
        "WEAPONSTAGES", "STAGE1", "STAGE2", "STAGE3",
        "ELITESTAGE1", "ELITESTAGE2", "ELITESTAGE3", "RATEUP", "RATEDOWN",
    )
    for key in forbidden_belief_keys:
        require(key not in belief, f"A87BELIEF inherited Gattling key {key}")
    require(belief.get("PRIMARY") == "A87PillGun", "A87BELIEF does not fire the halved pill gun")
    # The statue used to be a purely passive grouping pedestal, pinned to neither
    # acquiring nor retaliating. It shoots now, so that pair has to stay gone rather
    # than quietly creep back with the next rules edit.
    require("CANPASSIVEAQUIRE" not in belief, "A87BELIEF must be able to acquire targets")
    require("CANRETALIATE" not in belief, "A87BELIEF must be able to retaliate")
    # Adjacent=4 is what makes GAPILL a 2x2; dropping it would shrink the statue back
    # to one cell and leave the grouping radius anchored on a footprint that no longer
    # matches what the player sees.
    require(belief.get("ADJACENT") == "4", "A87BELIEF lost GAPILL's 2x2 Adjacent=4")

    # 0.8.46 (player): the statue no longer groups anything and no unit carries the
    # cross-group attack permission any more. Both are reverse-pinned so a rules edit
    # cannot quietly bring the retired behaviour back.
    for key in ("A87.GROUPING.ENABLED", "A87.GROUPING.RANGE", "A87.GROUPING.CAPACITY",
                "A87.GROUPING.TRIGGER", "A87.GROUPING.ALGORITHM", "A87.GROUPING.HEALTHMODE",
                "A87.GROUPING.HEALTHINTERVAL", "A87.GROUPING.SAFEZONE"):
        require(key not in belief, f"A87BELIEF still carries the retired grouping key {key}")
    group_combat_users = sorted(oid for oid, fields in sections.items()
                                if fields.get("A87.GROUPCOMBAT", "").lower() == "yes")
    require(not group_combat_users,
            f"A87.GroupCombat=yes users remain after the 0.8.46 cancellation: {group_combat_users}")
    require("ATTACKFRIENDLIES" not in sections["A87N"],
            "A87N still carries the AttackFriendlies pair of the retired GroupCombat")

    # The mobile form is still a fortress, not a gunship: any inherited Yuri 20mm or turret
    # key would let the truck self-attack and fake the "crew-only firepower" rule player kept.
    # The deployed form changed in 0.8.53 - it fires the garrison sum through
    # A87GarrisonGun/A87GarrisonAA (pinned above) - but it must not inherit the vanilla
    # miner's elite gun, turret or opportunity fire, which would move the shot off the
    # two slots the runtime scales.
    mobile_forbidden = (
        "PRIMARY", "ELITEPRIMARY", "SECONDARY", "ELITESECONDARY",
        "TURRET", "OPPORTUNITYFIRE",
    )
    for key in mobile_forbidden:
        require(key not in sections["A87MM"], f"A87MM inherited combat key {key}")
    deployed_forbidden = ("ELITEPRIMARY", "ELITESECONDARY", "TURRET", "OPPORTUNITYFIRE")
    for key in deployed_forbidden:
        require(key not in sections["A87MMM"], f"A87MMM inherited combat key {key}")
    for key in ("TURRETANIM", "TURRETANIMISVOXEL", "TURRETANIMX", "TURRETANIMY", "TURRETANIMZADJUST"):
        require(key not in sections["A87MMM"], f"A87MMM inherited turret art key {key}")

    for object_id in ("GAPOWR", "GAREFN", "GAPILE", "GAWEAP", "AMCV", "GACNST"):
        owners = sections[object_id].get("OWNER", "").split(",")
        require("ZJTRCountry" not in owners, f"{object_id} leaked into the A87 tech tree")

    for name in REQUIRED_RUNTIME:
        require(os.path.exists(os.path.join(ROOT, "mod", name)), f"missing extension runtime: {name}")

    art_sections, _ = parse_ini(ART)
    for unit, icon in (("A87DESO", "A87DICON"), ("A87PROTO", "A87PICON")):
        art = art_sections[sections[unit].get("IMAGE", unit).upper()]
        for key in ("CAMEO", "ALTCAMEO"):
            require(art.get(key) == icon, f"{unit} {key} must use {icon}")
        with open(os.path.join(ROOT, "mod", icon.lower() + ".shp"), "rb") as stream:
            require(stream.read(8) == struct.pack("<4H", 0, 60, 48, 1),
                    f"{icon} must be a single 60x48 SHP frame")
    a87n_image = sections["A87N"].get("IMAGE", "A87N").upper()
    require(a87n_image in art_sections, f"A87N Image={a87n_image} has no artmd.ini section")
    require(art_sections[a87n_image].get("SEQUENCE") == "GISequence", "A87N infantry sequence is unresolved")
    require(art_sections[a87n_image].get("CAMEO") == "A87NICON", "A87N production cameo is unresolved")
    belief_image = sections["A87BELIEF"].get("IMAGE", "A87BELIEF").upper()
    require(belief_image == "GAPILL", "A87BELIEF must reuse the Allied pill box image")
    require(belief_image in art_sections, f"A87BELIEF Image={belief_image} has no artmd.ini section")
    require(art_sections[belief_image].get("CAMEO", "").upper() == "PILLICON", "A87BELIEF production cameo is unresolved")
    require(art_sections[belief_image].get("BUILDUP") == "GAPILLMK", "A87BELIEF buildup art is unresolved")
    # docs/sync-update 7.5 item 32 (0.8.46): the cartoonist reuses the civilian
    # lighthouse art, which only became buildable because this mod's artmd gave the
    # section a sidebar icon (the Allied light tower's) and the buildup the vanilla
    # comment already hinted at. Both pins hold that hand-off in place.
    cartoon_image = sections["A87CARTOON"].get("IMAGE", "A87CARTOON").upper()
    require(cartoon_image == "A8STUDIO", "A87CARTOON must use the studio")
    require(cartoon_image in art_sections, f"A87CARTOON Image={cartoon_image} has no artmd.ini section")
    require(art_sections[cartoon_image].get("FOUNDATION") == "1x1", "Studio footprint changed")
    for asset, dims in (("a8studio", (200,214,8)), ("a8stmk", (200,214,24)), ("a8cticon", (60,48,1))):
        with open(os.path.join(ROOT,"mod",asset+".shp"), "rb") as stream:
            require(stream.read(8)==struct.pack("<4H",0,*dims), asset+" incorrect SHP layout")
    require(art_sections[cartoon_image].get("CAMEO", "").upper() == "A8CTICON",
            "A87CARTOON production cameo is unresolved")
    require(art_sections[cartoon_image].get("BUILDUP", "").upper() == "A8STMK",
            "A87CARTOON buildup art is unresolved")
    # Mining factory art chain: every form redirects Image= to a proven vanilla art
    # section, so cameo/foundation/buildup/sequence all resolve without new assets.
    # This is the exact class of check the A87N Image=E1 regression needed.
    mmm_image = sections["A87MMM"].get("IMAGE", "A87MMM").upper()
    require(mmm_image == "A8STALL", "A87MMM must use the deployed BBQ stall")
    require(mmm_image in art_sections, f"A87MMM Image={mmm_image} has no artmd.ini section")
    require(art_sections[mmm_image].get("FOUNDATION") == "2x2", "A87MMM foundation is not 2x2")
    require(art_sections[mmm_image].get("BUILDUP") == "A8STLMK", "A87MMM buildup art is unresolved")
    require(art_sections[mmm_image].get("CAMEO") == "A8BBICON", "A87MMM production cameo is unresolved")
    mm_image = sections["A87MM"].get("IMAGE", "A87MM").upper()
    require(mm_image == "A8BBQ", "A87MM must use the BBQ truck")
    require(mm_image in art_sections, f"A87MM Image={mm_image} has no artmd.ini section")
    require(art_sections[mm_image].get("VOXEL", "").lower() == "yes", "A87MM voxel art is unresolved")
    require(art_sections[mm_image].get("CAMEO") == "A8BBICON", "A87MM production cameo is unresolved")
    # All three chefs retain the mining action table.
    validate_hva(os.path.join(ROOT,"mod","a8bbq.hva"), "BODY")
    with open(os.path.join(ROOT, "mod", "a8bbq.vxl"), "rb") as stream:
        truck = stream.read()
    require(truck[:15] == b"Voxel Animation" and truck[802:806] == b"BODY"
            and truck[-4:] == bytes((65,30,78,4))
            and len(truck) == 830 + struct.unpack_from("<I",truck,28)[0] + 92,
            "invalid BBQ truck VXL")
    for name, frames in (("a8stall",6), ("a8stlmk",40)):
        with open(os.path.join(ROOT,"mod",name+".shp"),"rb") as stream:
            require(stream.read(8) == struct.pack("<4H",0,210,220,frames), f"invalid {name}")
    for miner_id in ("A87MINER", "A87MINERB", "A87MINERY"):
        miner_image = sections[miner_id].get("IMAGE", miner_id).upper()
        require(miner_image == miner_id, f"{miner_id} must use its own art section")
        require(miner_image in art_sections, f"{miner_id} Image={miner_image} has no artmd.ini section")
        require(art_sections[miner_image].get("SEQUENCE") == "SlaveSequence",
                f"{miner_id} infantry sequence is unresolved")
        with open(os.path.join(ROOT, "mod", f"{miner_id.lower()}.shp"), "rb") as stream:
            require(stream.read(8) == struct.pack("<4H",0,164,86,568), f"invalid {miner_id} sprite")
    for base, frames in (("DOG",344), ("ENGINEER",506), ("SNIPE",602), ("SPY",408),
                         ("IVAN",534), ("TANY",1238)):
        unit = "A87"+base
        require(art_sections[unit]["SEQUENCE"] == art_sections[base]["SEQUENCE"],
                f"{unit} must preserve {base} sequence")
        with open(os.path.join(ROOT, "mod", unit.lower()+".shp"), "rb") as stream:
            require(struct.unpack("<4H", stream.read(8))[3] == frames, f"{unit} SHP frame count")
    # Every Stage F Image= must resolve to a real art section that supplies either a
    # voxel or an infantry sequence, plus a production cameo.
    stage_f_images = {
        "A87ENGINEER": "A87ENGINEER", "A87KC": "YTNK", "A87KUANG": "LTNK",
        "A87BLUE": "A87BLUE", "A87YELLOW": "A87YELLOW", "A87FC": "TTNK", "A87TY": "HTK",
        "A87WX": "MTNK", "A87YZJ": "ZEP",
        # docs/update_a87_1010 rows 1-9: every new unit reuses a vanilla art ID that
        # must resolve to real infantry/voxel art plus a production cameo.
        "A87YUN": "TRS", "A87SUB": "SUB", "A87DOG": "A87DOG",
        # docs/112: the caster has its own 322-frame sprite, so its Image is
        # its own art ID rather than the desolator it used to borrow
        "A87DESO": "A87DESO", "A87SNIPE": "A87SNIPE", "A87SPY": "A87SPY",
        "A87IVAN": "A87IVAN", "A87TANY": "A87TANY",
        # docs/sync-update 7.2: the prototype no longer borrows the Yuri Brute's
        # art; it has its own white grub sprite (mod/a87proto.shp) rendered
        # by scripts/a87proto_model.py.
        "A87PROTO": "A87PROTO",
    }
    for object_id, image in stage_f_images.items():
        require(sections[object_id].get("IMAGE", "").upper() == image, f"{object_id} Image is not {image}")
        require(image in art_sections, f"{object_id} Image={image} has no artmd.ini section")
        art = art_sections[image]
        is_voxel = art.get("VOXEL", "").lower() == "yes"
        require(is_voxel or art.get("SEQUENCE"), f"{object_id} Image={image} has neither voxel nor sequence art")
        require(art.get("CAMEO"), f"{object_id} Image={image} has no cameo")
    # The prototype ships its own sprite, so the file has to be on disk with
    # the frame count the BruteSequence layout expects (285 action frames
    # plus 285 empty shadow slots).
    proto_sprite = os.path.join(ROOT, "mod", "a87proto.shp")
    require(os.path.exists(proto_sprite), "missing mod/a87proto.shp")
    with open(proto_sprite, "rb") as fh:
        header = fh.read(8)
    proto_frames = struct.unpack_from("<H", header, 6)[0]
    require(proto_frames == 570,
            f"a87proto.shp has {proto_frames} frames, expected 570 "
            f"(285 action + 285 shadow)")
    # docs/sync-update 7.3: the four new structures reuse proven vanilla structure
    # art. Structures are SHP based, so unlike the units above they carry neither
    # Voxel= nor Sequence=; what has to resolve is the production cameo, because a
    # missing one is what leaves an unbuildable grey icon in the sidebar.
    # docs/sync-update 7.4 adds three more reusers: the signal device borrows the
    # psychic sensor, the coil borrows the Soviet tesla coil, the silo borrows the
    # Soviet nuke silo. All three are SHP structures, so only the cameo matters.
    building_images = {
        "A87CLON": "A8CLON", "A87WALL": "NAWALL",
        "A87FLAK": "NAFLAK", "A87ADMIN": "A8ADMIN",
        "A87DOT": "A8DOT", "A87COIL": "NATSLA", "A87REDBOMB": "A8SILO",
    }
    for object_id, image in building_images.items():
        require(sections[object_id].get("IMAGE", "").upper() == image, f"{object_id} Image is not {image}")
        require(image in art_sections, f"{object_id} Image={image} has no artmd.ini section")
        require(art_sections[image].get("CAMEO"), f"{object_id} Image={image} has no production cameo")
    dot = art_sections["A8DOT"]
    require(dot["FOUNDATION"] == "2x2" and dot["CAMEO"] == "A8DTICON", "signal tower art mismatch")
    for key in (dot["ACTIVEANIM"], dot["ACTIVEANIMDAMAGED"]):
        require(key in sections["ANIMATIONS"].values() and art_sections[key]["LOOPSTART"] == "75",
                f"invalid tower pulse {key}")
    for name, count in (("a8dot",6),("a8dotmk",50),("a8dot_a",154),("a8dot_d",154),("a8dticon",1)):
        with open(os.path.join(ROOT,"mod",name+".shp"),"rb") as stream:
            dims = (60,48) if count==1 else (200,360)
            require(stream.read(8)==struct.pack("<4H",0,*dims,count),f"invalid {name} SHP")
    silo = art_sections["A8SILO"]
    require(silo["FOUNDATION"] == "3x3" and silo["CAMEO"] == "A8RDICON"
            and silo["BUILDUP"] == "A8SILOMK", "red dot silo art mismatch")
    for phase, suffix in zip("EFGH", ("","TWO","THREE","FOUR")):
        for damaged in ("","DAMAGED"):
            key = silo["SUPERANIM"+suffix+damaged]
            require(key in sections["ANIMATIONS"].values() and key in art_sections
                    and art_sections[key].get("IMAGE", key) == "A8SILO_"+phase,
                    f"invalid silo phase {key}")
    for name, count in (("a8silo",6),("a8silomk",40),("a8silo_e",4),("a8silo_f",64),
                        ("a8silo_g",4),("a8silo_h",64),("a8rdicon",1)):
        with open(os.path.join(ROOT,"mod",name+".shp"),"rb") as stream:
            dims = (60,48) if count==1 else (238,202)
            require(stream.read(8)==struct.pack("<4H",0,*dims,count),f"invalid {name} SHP")
    wall_art = art_sections["NAWALL"]
    require(wall_art.get("FOUNDATION") == "1x1", "A87WALL art is no longer a 1x1 wall segment")
    require(art_sections["A8ADMIN"].get("FOUNDATION") == "1x1", "A87ADMIN must remain 1x1")
    for name, count in (("a8admin", 6), ("a8admin_a", 48), ("a8admk", 40)):
        with open(os.path.join(ROOT, "mod", name + ".shp"), "rb") as stream:
            require(stream.read(8) == struct.pack("<4H", 0, 200, 214, count), f"invalid {name} SHP")
    require(art_sections["A8CLON"].get("FOUNDATION") == "2x2", "A87CLON art is no longer 2x2")
    for name, count in (("a8clon", 6), ("a8clon_a", 44), ("a8clonmk", 50)):
        with open(os.path.join(ROOT, "mod", name + ".shp"), "rb") as stream:
            require(stream.read(8) == struct.pack("<4H", 0, 214, 174, count), f"invalid {name} SHP")
    require(art_sections["ZJTRMCV"].get("VOXEL", "").lower() == "yes", "missing ZJTRMCV voxel art entry")
    require(art_sections["ZJTRMCV"].get("CAMEO") == "A8MVICON", "MCV cameo mismatch")
    with open(os.path.join(ROOT, "mod", "a8mvicon.shp"), "rb") as stream:
        require(stream.read(8) == struct.pack("<4H", 0, 60, 48, 1), "invalid MCV cameo")
    require(art_sections["ZJTRCY"].get("FOUNDATION") == "4x4", "bad ZJTRCY art foundation")
    require(art_sections["ZJTRCY"].get("BUILDUP") == "ZJTRCYMK", "missing custom buildup art")
    require(art_sections["ZJTRCY"].get("ACTIVEANIM") == "ZJTRCY_A", "missing custom active animation")
    require(art_sections["ZJTRCY"].get("PRODUCTIONANIM") == "ZJTRCY_B", "missing custom production animation")
    section_name = validate_vxl(os.path.join(ROOT, "mod", "zjtrmcv.vxl"))
    validate_hva(os.path.join(ROOT, "mod", "zjtrmcv.hva"), section_name)
    validate_shp(os.path.join(ROOT, "mod", "zjtrcy.shp"), 6, True)
    validate_shp(os.path.join(ROOT, "mod", "zjtrcymk.shp"), 48)
    validate_shp(os.path.join(ROOT, "mod", "zjtrcy_a.shp"), 12)
    validate_shp(os.path.join(ROOT, "mod", "zjtrcy_b.shp"), 24)

    with open(STRING_MIX, "rb") as stream:
        mix = ra2mix.read(mix_data=stream.read())
    strings = csf_values(mix["ra2md.csf"])
    expected = {
        "NAME:ZJTRCOUNTRY": "A87阵营",
        "NAME:A87N": "新兵A87",
        "NAME:A87BELIEF": "A8雕塑",
        "NAME:A87BASEM": "A87機動基地車",
        "NAME:A87BASE": "A87建造場",
        "NAME:A87POWER": "A87發電廠",
        "NAME:A87BARR": "A87兵營",
        "NAME:A87GARA": "A87戰車工廠",
        "NAME:A87SHIP": "A87海軍船塢",
        "NAME:A87REPA": "A87維修廠",
        "NAME:A87RADAR": "A87雷達",
        "NAME:A87LIBR": "A87作戰實驗室",
        "NAME:A87MM": "A8烤串",
        "NAME:A87MMM": "A8烤串",
        "NAME:A87MINER": "矿工A87",
        "NAME:A87ENGINEER": "A87工程師",
        "NAME:A87KC": "空川坦克",
        "NAME:A87KUANG": "狂川坦克",
        "NAME:A87BLUE": "蓝牌A87",
        "NAME:A87YELLOW": "黄牌A87",
        "NAME:A87FC": "繁川坦克",
        "NAME:A87TY": "天引坦克",
        "NAME:A87WX": "万象坦克",
        "NAME:A87YZJ": "鱼子酱空艇",
        # docs/update_a87_1010 rows 1-9. Names come from the unit-name column of the
        # table; the broadcaster keeps the A87 prefix for the same reason its ID does.
        "NAME:A87YUN": "A87裝甲運兵船",
        "NAME:A87SUB": "A87攻擊潛艦",
        "NAME:A87DOG": "警犬",
        "NAME:A87DESO": "A8明星",
        "NAME:A87SNIPE": "A87狙擊手",
        "NAME:A87SPY": "A87間諜",
        "NAME:A87IVAN": "A87伊文",
        "NAME:A87TANY": "A87譚雅",
        "NAME:A87PROTO": "A87原型",
        # docs/sync-update 7.3. The admin keeps the established "A8" display name,
        # exactly like the A8 statue, while its ID still carries the A87 prefix.
        "NAME:A87CLON": "A87生产中心",
        "NAME:A87WALL": "A87围墙",
        "NAME:A87FLAK": "A87防空炮",
        "NAME:A87ADMIN": "A8管理员",
        # docs/sync-update 7.5 item 32 (0.8.46): the cartoonist keeps the "A8" family.
        "NAME:A87CARTOON": "A8漫画家",
    }
    for label, value in expected.items():
        require(strings.get(label) == value, f"bad CSF value for {label}")
    for label in ("NAME:A87ENGINEER", "NAME:A87KC", "NAME:A87KUANG", "NAME:A87BLUE",
                  "NAME:A87YELLOW", "NAME:A87FC", "NAME:A87TY", "NAME:A87WX", "NAME:A87YZJ",
                  "NAME:A87YUN", "NAME:A87SUB", "NAME:A87DOG", "NAME:A87DESO",
                  "NAME:A87SNIPE", "NAME:A87SPY", "NAME:A87IVAN", "NAME:A87TANY",
                  "NAME:A87PROTO", "NAME:A87CLON", "NAME:A87WALL", "NAME:A87FLAK",
                  "NAME:A87ADMIN"):
        require(strings.get(label), f"missing CSF label {label}")
        require(not strings[label].upper().startswith("MISSING"), f"unresolved CSF label {label}")

    # Generator idempotency (docs/30 6.1.13): regenerating must not change either the
    # rules file or the packed string mix. The string-mix builder reads the local game's
    # rad2/langmd.mix as its vanilla-string source; that file is a machine asset outside
    # the repository, so on a clean clone the strings sub-check is skipped with an explicit
    # notice instead of failing (docs/42).
    targets = [RULES]
    if os.path.exists(STRING_MIX) and os.path.exists(os.path.join(ROOT, "rad2", "langmd.mix")):
        targets.append(STRING_MIX)
        idempotency_scripts = ("build_a87_faction.py", "build_zjtr_strings.py")
    else:
        print("SKIP: strings idempotency needs rad2/langmd.mix (local game asset absent)")
        idempotency_scripts = ("build_a87_faction.py",)
    before = {path: hashlib.sha256(open(path, "rb").read()).hexdigest() for path in targets}
    for script in idempotency_scripts:
        result = subprocess.run(
            [sys.executable, os.path.join(ROOT, "scripts", script)],
            capture_output=True, text=True,
        )
        require(result.returncode == 0, f"{script} failed during idempotency check: {result.stderr.strip()}")
    after = {path: hashlib.sha256(open(path, "rb").read()).hexdigest() for path in targets}
    for path in targets:
        require(before[path] == after[path], f"generator is not idempotent: {os.path.basename(path)}")

    if "--deployed" in sys.argv:
        # mod/Phobos.dll and mod/Phobos.pdb keep the *official* upstream pair on
        # purpose: deploy.ps1 never copies them and instead validates the A87
        # DevBuild (size + version string) before installing it into rad2 (docs/42
        # section 7). A byte comparison would therefore always fail, and the real
        # rad2-vs-DevBuild identity check lives in verify_release_inputs.py.
        replaced_runtime = {"Phobos.dll", "Phobos.pdb"}
        for name in ("rulesmd.ini", "artmd.ini", "expandmd99.mix", *REQUIRED_ART, *REQUIRED_RUNTIME):
            source = os.path.join(ROOT, "mod", name)
            target = os.path.join(ROOT, "rad2", name)
            require(os.path.exists(target), f"not deployed: {name}")
            if name in replaced_runtime:
                continue
            with open(source, "rb") as left, open(target, "rb") as right:
                require(left.read() == right.read(), f"deployed file differs: {name}")

    print("PASS: A87 rules skeleton, exclusive tech tree, base art chain, CSF, and Ares runtime")


if __name__ == "__main__":
    main()
