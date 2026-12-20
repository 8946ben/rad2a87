# -*- coding: utf-8 -*-
"""Build one deterministic Stage-F runtime case map from the lab source.

The source map is never modified.  A case changes exactly one player attacker
to Hunt and, where useful, moves it close to its intended fixed target.  This
lets the real game execute attacks without depending on DirectInput mouse drag
automation.

Usage:
  python scripts/build_a87_stagef_case.py wx-rookie
  python scripts/build_a87_stagef_case.py wx-veteran
  python scripts/build_a87_stagef_case.py wx-elite
  python scripts/build_a87_stagef_case.py yzj-vehicle
  python scripts/build_a87_stagef_case.py fc-ground
"""
import argparse
import os
import base64
import importlib.util
import json
import re
import struct
import sys


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SOURCE = os.path.join(ROOT, 'maps', 'testing', 'A87_STAGEF_LAB.map')
OUT_DIR = os.path.join(ROOT, 'maps', 'testing', 'generated')


# Complete low-concrete-bridge overlay extracted from the vertical 11-row bridge
# in official TEMPERATE map reference/maps/mp03t4.map (source cells x=118..120,
# y=54..64). A low bridge is not a one-cell-wide decorative line: the three
# columns must carry OverlayData frames 0/1/2 and matching terrain, and the two
# end rows must be the tile 294 cap overlays (index 227 top / 229 bottom) before
# the engine marks the span BridgeHead/BridgeBody. A 9-row body alone -- the
# 0.8.16 fixture -- decoded offline to 27 real LOBRDB cells yet logged
# containsBridge=0 for every one of them, because CellClass::ContainsBridge()
# needs the caps (docs/55 §3.1, docs/52 §5.3).
#
# The literals below keep the historical single-entry shape, but they must be run
# through wrap_map_pack() before they reach the map. The engine's map loader
# silently drops an over-long pack entry and then reports zero overlay cells for
# the entire scenario: in the v3 round these bytes decoded to all bridge cells
# offline (tools/a87-overlay-inspect) while the runtime logged
# "overlays=0 candidates=0" (docs/evidence/stagef/
# FC07_v3_single_line_overlay_zero_FAIL_0.8.16.log). Every map in this family
# that the engine actually read wraps at 70 chars.
#
# Regenerate with tools/a87-overlay-inspect --make-low-bridge maps/testing/A87_STAGEF_LAB.map 108 149
LOW_BRIDGE_OVERLAY_PACK = [
    '1=BQAAIP4AIP+ABQAAIP4AIP+ABQAAIP4AIP+ABQAAIP4AIP+ABQAAIP4AIP+ABQAAIP4AIP'
    '+ABQAAIP4AIP+ABQAAIP4AIP+ABQAAIP4AIP+AXQAAIP5sCv+D4+Pj/v0B/4PW19f+/QH/'
    'g9bZ1/79Af+D19jZ/v0B/4PW19n+/QH/g9nY2P79Af+D2dnX/v0B/4PW2Nf+/QH/g9jW2P'
    '79Af+D2NjX/v0B/4Pl5eX+kQH/gAUAACD+ACD/gAUAACD+ACD/gAUAACD+ACD/gAUAACD+'
    'ACD/gAUAACD+ACD/gAUAACD+ACD/gAUAACD+ACD/gAUAACD+ACD/gAUAACD+ACD/gAUAAC'
    'D+ACD/gAUAACD+ACD/gAUAACD+ACD/gAUAACD+ACD/gAUAACD+ACD/gAUAACD+ACD/gAUA'
    'ACD+ACD/gAUAACD+ACD/gAUAACD+ACD/gAUAACD+ACD/gAUAACD+ACD/gAUAACD+ACD/gA'
    'UAACD+ACD/gA==',
]

LOW_BRIDGE_OVERLAY_DATA_PACK = [
    '1=BQAAIP4AIACABQAAIP4AIACABQAAIP4AIACABQAAIP4AIACABQAAIP4AIACABQAAIP4AIA'
    'CABQAAIP4AIACABQAAIP4AIACABQAAIP4AIACAUgAAIP5tCgCCAQL+/gEAggEC/v4BAIIB'
    'Av7+AQCCAQL+/gEAggEC/v4BAIIBAv7+AQCCAQL+/gEAggEC/v4BAIIBAv7+AQCCAQL+/g'
    'EAggEC/pEBAIAFAAAg/gAgAIAFAAAg/gAgAIAFAAAg/gAgAIAFAAAg/gAgAIAFAAAg/gAg'
    'AIAFAAAg/gAgAIAFAAAg/gAgAIAFAAAg/gAgAIAFAAAg/gAgAIAFAAAg/gAgAIAFAAAg/g'
    'AgAIAFAAAg/gAgAIAFAAAg/gAgAIAFAAAg/gAgAIAFAAAg/gAgAIAFAAAg/gAgAIAFAAAg'
    '/gAgAIAFAAAg/gAgAIAFAAAg/gAgAIAFAAAg/gAgAIAFAAAg/gAgAIAFAAAg/gAgAIA=',
]

# Exact 3x11 terrain footprint under the vertical low bridge in the official
# TEMPERATE map reference/maps/mp03t4.map (source cells x=118..120/y=54..64),
# translated to x=108..110/y=149..159 in the Stage-F lab. The first and last
# rows are the tile 294 bridge caps (sub_tiles 0/1/2), the middle nine rows are
# the 495/93/122/92/96/317/318/325/324/323/105/106 deck. Overlay-only bridges
# remain decorative: these tile/sub-tile records provide the real bridgehead and
# channel geometry from which the engine derives CellFlags::BridgeHead/Body.
# Note the body rows are unchanged from the 0.8.16 fixture (y=150..158); only
# the two cap rows are new, so the LOBRDB overlay pattern is identical there.
LOW_BRIDGE_TERRAIN_ORIGIN = (108, 149)
LOW_BRIDGE_TERRAIN_TEMPLATE = [
    (294, 0), (294, 1), (294, 2),
    (495, 0), (495, 0), (122, 0),
    (93, 1), (493, 0), (122, 2),
    (93, 3), (92, 0), (96, 0),
    (93, 5), (92, 1), (96, 2),
    (317, 0), (317, 1), (318, 0),
    (317, 2), (317, 3), (318, 2),
    (325, 0), (324, 0), (323, 0),
    (105, 1), (106, 0), (106, 1),
    (105, 3), (106, 2), (106, 3),
    (294, 0), (294, 1), (294, 2),
]


def build_low_bridge_isomap_lines():
    """Return a source IsoMapPack5 with the tracked TEMPERATE bridge footprint."""
    path = os.path.join(ROOT, 'tools', 'a87_isomap.py')
    spec = importlib.util.spec_from_file_location('a87_isomap_stagef_builder', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    cells = module.decode(SOURCE)
    positions = {(int(cell['x']), int(cell['y'])): cell for cell in cells}
    origin_x, origin_y = LOW_BRIDGE_TERRAIN_ORIGIN
    for index, (tile, sub_tile) in enumerate(LOW_BRIDGE_TERRAIN_TEMPLATE):
        x = origin_x + index % 3
        y = origin_y + index // 3
        replacement = {
            'x': x, 'y': y, 'tile': tile, 'sub_tile': sub_tile,
            'level': 4, 'ice': 0,
        }
        if (x, y) in positions:
            positions[(x, y)].update(replacement)
        else:
            cells.append(replacement)
    payload = module.encode(cells)
    return wrap_map_pack(payload)


# ---------------------------------------------------------------------------
# FC07 (natural-overlay fixture): high-concrete-bridge OVERLAY injection.
#
# docs/58 §3 assumed the TEMPERATE Bridges tileset footprint (absolute tiles
# 277..292, here tile 280) alone establishes CellClass::BridgeHead. The 0.8.17
# full-map scan disproved that (containsBridge=0 on all 15 footprint cells).
# Re-reading the shipped editor config shows why: World-Altering Editor's own
# bridge definition (tools/wae/Config/Default/Bridges.ini) declares a high
# concrete bridge by a *pair* of records --
#     [High Concrete Bridge]
#     Kind=High
#     BridgePieces.EW=BRIDGE1
#     BridgePieces.NS=BRIDGE2
#     TileSet=19
# i.e. the deck terrain tile from TileSet0019 AND an overlay type from the
# BRIDGE1/BRIDGE2 family (rulesmd [OverlayTypes] indices 25/26/27, art
# BRIDGE/BRIDGB). Every official TEMPERATE map with a real bridge carries those
# overlays (tools/a87-overlay-inspect: 2peaks / bridgegap / austintx / downtown
# all show overlayIndex=25 frame=9 lines); the lab source OverlayPack is
# entirely 0xFF (no overlay anywhere). The lab "bridge" was therefore only the
# decorative tileset footprint, missing the overlay half of the engine's bridge
# representation.
#
# The packs below stamp that missing half onto the tile-280 footprint at
# x=100..104 / y=148..150, using the same BRIDGE1 index/frame the official maps
# use. This is map construction (exactly what WAE's bridge tool writes), not a
# harness override: the DevBuild fixture still only *reads* engine state.
FC07_BRIDGE_OVERLAY_INDEX = 25   # [OverlayTypes] 25=BRIDGE1 (High Concrete Bridge, EW)
FC07_BRIDGE_OVERLAY_FRAME = 9    # straight span piece, as in every official bridge
FC07_BRIDGE_OVERLAY_CELLS = [(x, y) for y in (148, 149, 150) for x in range(100, 105)]


def _format80_encode_chunk(chunk):
    """Encode one <=0xFFFF-byte chunk as RA2 Format80.

    Opcodes match C&C World-Altering Editor's own encoder byte-for-byte (the
    ground truth is the historical LOW_BRIDGE_OVERLAY_PACK literal, which this
    encoder reproduces): 0xFE <u16 count LE> <value> fills a run, 0x80|count
    copies 1..0x3F literal bytes, and a trailing 0x80 closes the chunk. The
    earlier 0x80+u16 and 0xC0+u16 guesses decoded in the local Python verifier
    but crashed the authoritative CNCMaps decoder behind tools/a87-overlay-inspect.
    """
    out = bytearray()
    i, n = 0, len(chunk)
    while i < n:
        j = i
        while j < n and chunk[j] == chunk[i]:
            j += 1
        run = j - i
        if run >= 4:
            while run > 0:
                take = min(run, 0xFFFF)
                out.append(0xFE)
                out += struct.pack('<H', take)
                out.append(chunk[i])
                run -= take
            i = j
            continue
        # literal run up to the next >=4 byte fill
        k = i
        while k < n:
            m = k
            while m < n and chunk[m] == chunk[k]:
                m += 1
            if m - k >= 4:
                break
            k = m
        p = i
        while p < k:
            take = min(k - p, 0x3F)
            out.append(0x80 | take)
            out += chunk[p:p + take]
            p += take
        i = k
    out.append(0x80)
    return bytes(out)


def encode_overlay_pack(pack):
    """Encode a 512x512 overlay byte array as packed Format80 chunks (base64)."""
    out = bytearray()
    for offset in range(0, len(pack), 8192):
        chunk = bytes(pack[offset:offset + 8192])
        encoded = _format80_encode_chunk(chunk)
        out += struct.pack('<HH', len(encoded), len(chunk)) + encoded
    return base64.b64encode(bytes(out)).decode('ascii')


def build_fc07_bridge_overlay_lines():
    """Return (OverlayPack, OverlayDataPack) section bodies for the FC07 bridge."""
    overlays = bytearray(b'\xff' * (512 * 512))
    data = bytearray(512 * 512)
    for x, y in FC07_BRIDGE_OVERLAY_CELLS:
        index = y * 512 + x
        overlays[index] = FC07_BRIDGE_OVERLAY_INDEX
        data[index] = FC07_BRIDGE_OVERLAY_FRAME
    return (wrap_map_pack(encode_overlay_pack(overlays)),
            wrap_map_pack(encode_overlay_pack(data)))


def build_engineer_bridge_lines():
    """Translate the complete official bridgegap bridge, retaining its two heads.

    The tracked template carries terrain, overlay and hut provenance; generation
    does not depend on the untracked reference extraction. FC fixtures keep their
    existing footprint. Only the repair case imports this complete bridge span.
    """
    template_path = os.path.join(ROOT, 'maps', 'testing', 'fixtures',
                                 'engineer_high_bridge.json')
    with open(template_path, encoding='utf-8') as fp:
        template = json.load(fp)
    dx = template['destination'][0] - template['origin'][0]
    dy = template['destination'][1] - template['origin'][1]
    spec = importlib.util.spec_from_file_location(
        'a87_isomap_engineer_bridge', os.path.join(ROOT, 'tools', 'a87_isomap.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    cells = module.decode(SOURCE)
    positions = {(cell['x'], cell['y']): cell for cell in cells}
    for x, y, tile, sub_tile, level, ice in template['terrain']:
        replacement = dict(x=x + dx, y=y + dy, tile=tile, sub_tile=sub_tile,
                           level=level + template['heightOffset'], ice=ice)
        if (x + dx, y + dy) in positions:
            positions[(x + dx, y + dy)].update(replacement)
        else:
            cells.append(replacement)
    overlays = bytearray(b'\xff' * (512 * 512))
    data = bytearray(512 * 512)
    for x, y, overlay, frame in template['overlay']:
        index = (y + dy) * 512 + x + dx
        overlays[index], data[index] = overlay, frame
    return (wrap_map_pack(module.encode(cells)),
            wrap_map_pack(encode_overlay_pack(overlays)),
            wrap_map_pack(encode_overlay_pack(data)))


# fc-ramp-invalid landing cell. The 0.8.16 fixture put the target on (84,164),
# which reference/temperat.ini maps to tile 518 -- TileSet0043 "Ramp edge fixup",
# NOT a cliff. The engine accepted it as standable, so the swap was not rejected
# (docs/55 §3.3). Replace it with a real water tile so IsClearToMove is false for
# the ground vehicle and the production precheck must reject with
# "source cannot stand on target cell". Tile 322 is TileSet0021 "Water" local 8;
# it is already the low ground of this very lab (3283 cells), so it is a proven
# TEMPERATE water surface, not a hand-picked number.
RAMP_INVALID_WATER_CELL = (84, 164)
RAMP_INVALID_WATER = (322, 0, 0)  # tile, sub_tile, level


def build_ramp_invalid_isomap_lines():
    """Return a source IsoMapPack5 with the fc-ramp-invalid target cell as water."""
    path = os.path.join(ROOT, 'tools', 'a87_isomap.py')
    spec = importlib.util.spec_from_file_location('a87_isomap_stagef_water', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    cells = module.decode(SOURCE)
    positions = {(int(cell['x']), int(cell['y'])): cell for cell in cells}
    x, y = RAMP_INVALID_WATER_CELL
    tile, sub_tile, level = RAMP_INVALID_WATER
    replacement = {
        'x': x, 'y': y, 'tile': tile, 'sub_tile': sub_tile,
        'level': level, 'ice': 0,
    }
    if (x, y) in positions:
        positions[(x, y)].update(replacement)
    else:
        cells.append(replacement)
    payload = module.encode(cells)
    return wrap_map_pack(payload)


# ---------------------------------------------------------------------------
# A87 mining ore fixture (0.8.24).
#
# OverlayPack stores one byte per cell = index into the engine's OverlayTypeClass
# array, which this rules set fills from [OverlayTypes] in mod/rulesmd.ini. That
# map is NOT the shipping YR one: here 105=TIB01 (Riparius, Tiberium=yes) while
# index 102 is LOBRDG26, a bridge. A hardcoded "shipped ore" index would therefore
# lay bridges on plain ground, so the ore index is derived from the rules -- the
# overlay types that both carry Name= and set Tiberium=yes, restricted to the
# classic surface-ore TIB0x family so TIB01 (green Riparius, frames 0..11) is the
# one the A87 miner harvests. The DevBuild runtime ore probe cross-checks this.
MIN_ORE_FACTORY = (20, 112)
ORE_FRAMES = 12  # TIB01 growth frames 0..11
# The [OverlayTypes] key is NOT the engine's OverlayTypeClass array index. The
# 0.8.24 runtime ore probe (A87MapOverrides.cpp StageFLogOreProbe) shows this rules
# set puts engine index 102=TIB01, 105=TIB04, 106=TIB05, 117=TIB16 -- i.e. engine
# index = [OverlayTypes] key - 3 (TIB01's key is 105, its engine index is 102).
# The offset is derived from that run, not guessed; a wrong index would lay a
# non-ore overlay and the fixture's own probe would refuse the run.
ORE_ENGINE_KEY_OFFSET = 3


def _rules_ore_overlay_indices():
    """(index, name) overlay entries mod/rulesmd.ini marks as tiberium, map order."""
    with open(os.path.join(ROOT, 'mod', 'rulesmd.ini'), encoding='utf-8',
              errors='replace') as fp:
        text = fp.read()
    ore_types = {
        name.strip().lower()
        for name, body in re.findall(r'(?ims)^\[([^\]]+)\]\s*\n(.*?)(?=^\[|\Z)', text)
        if re.search(r'(?im)^\s*Tiberium\s*=\s*(yes|true|1)\s*$', body)
        and re.search(r'(?im)^\s*Name\s*=', body)
    }
    block = re.search(r'(?ims)^\[OverlayTypes\]\s*\n(.*?)(?=^\[|\Z)', text)
    if not block:
        return []
    return [(int(i), name) for i, name
            in re.findall(r'(?im)^\s*(\d+)\s*=\s*([A-Za-z0-9_]+)\s*$', block.group(1))
            if name.strip().lower() in ore_types]


def _default_cells(fx, fy, x_range, y_range):
    """Ground cells near the factory that the lab does not override.

    The lab stores only 3564 special cells; every other cell is absent from its
    IsoMapPack5 and therefore plain walkable ground, which is exactly where an
    ore field can be laid without touching terrain.
    """
    path = os.path.join(ROOT, 'tools', 'a87_isomap.py')
    spec = importlib.util.spec_from_file_location('a87_isomap_min_ore', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    explicit = {(int(c['x']), int(c['y'])) for c in module.decode(SOURCE)}
    return [(x, y) for x in x_range for y in y_range
            if (x, y) not in explicit]


def build_min_ore_pack_lines(anchors):
    """Return (OverlayPack, OverlayDataPack) with a real ore field per factory anchor."""
    ore = [(i, n) for i, n in _rules_ore_overlay_indices()
           if n.upper().startswith('TIB0')]
    if not ore:
        raise RuntimeError('no classic tiberium overlay in mod/rulesmd.ini')
    ore_index = ore[0][0] - ORE_ENGINE_KEY_OFFSET  # TIB01 -> engine index 102
    overlays = bytearray(b'\xff' * (512 * 512))
    data = bytearray(512 * 512)
    order = 0
    for fx, fy in anchors:
        for x, y in sorted(_default_cells(fx, fy, range(fx + 4, fx + 13),
                                          range(fy - 4, fy + 5))):
            offset = y * 512 + x
            overlays[offset] = ore_index
            data[offset] = order % ORE_FRAMES
            order += 1
    return (wrap_map_pack(encode_overlay_pack(overlays)),
            wrap_map_pack(encode_overlay_pack(data)))


# min-* entrants are staged on the clear ground west/south of the factory anchor
# (20,112). 40 covers MIN-V04's 20 miners + 15 garrison + the rejected 36th. The
# region is filtered by the same 100x100 diamond rule the static map gate uses, so
# a cell near the map's west edge is never authored.
MIN_ENTRANT_REGION = (range(6, 27), range(104, 123))
# 0.8.25: MIN-M06b's second factory sits at (44,112), so it needs its own crowd of
# recruits on the clear ground east of it. Both regions are filtered by the same
# diamond bound and the lab's default (non-explicit) cells.
MIN_ENTRANT_REGION_B = (range(37, 48), range(104, 117))
# 0.8.26: MIN-M05's idle A87N recruits stand on the clear ground just south of the
# lab's own A87 base (ConYard (10,98)) and its ore field, so selecting one and
# right-clicking the factory the player builds is short. They sit clear of the ore
# (y >= 106) so they never block the spot the player wants to place the factory on.
MIN_ENTRANT_REGION_M05 = (range(14, 22), range(106, 113))

# 0.8.27 MIN-V03: the enemy sample the garrison is expected to shoot at. It has
# to sit inside Crash's Range=1.5 of the map-placed A87MM at (20,112), so one
# cell east of it. The cell is excluded from the recruit crowd above.
MIN_V03_TARGET_CELL = ('21', '112')

# 0.8.27 MIN-B05: the engineer's waiting cell. It sits in the proven recruit
# region next to the factory's start cell; the factory is later driven onto ore
# at (26,92) and the engine deploys it there, and the engineer walks the ~20
# cells to it after the harness issues the repair order.
MIN_B05_ENGINEER_CELL = ('19', '112')


def _within_diamond(x, y, width=100):
    """Mirror the WAE square-map cell bound used by verify_a87_stagef_map.py."""
    if y < 1 or y >= width * 2:
        return False
    if y <= width:
        min_x, max_x = width + 1 - y, width - 1 + y
    else:
        min_x, max_x = y - width + 1, width * 3 - y
    return min_x <= x <= max_x


def build_min_entrants(count, region=MIN_ENTRANT_REGION, type_id='A87N', offset=0):
    """(owner, type, x, y, mission) convertible entrants on clear, in-bounds ground.

    0.8.53 (MIN-M07): the type is a parameter now, so one fixture can stage recruits,
    blue cards and yellow cards on disjoint cells and watch each pay out its own miner
    grade. `offset` skips the first cells so the groups never collide.
    """
    cells = sorted(c for c in _default_cells(0, 0, *region)
                   if _within_diamond(*c))
    if len(cells) < count + offset:
        raise RuntimeError(f'only {len(cells)} clear entrant cells for {count} entrants')
    return [('ZJTRCountry', type_id, str(x), str(y), 'Guard') for x, y in cells[offset:offset + count]]


def wrap_map_pack(payload, width=70):
    """Return numbered `N=<chunk>` INI lines for a base64 map pack payload.

    The engine's map loader reads these sections entry by entry and silently
    drops an entry that exceeds the line width the shipped maps use, which
    leaves the whole scenario with no overlay data. Always emit 70-char lines.
    """
    return [f'{index + 1}={payload[offset:offset + width]}'
            for index, offset in enumerate(range(0, len(payload), width))]


def join_pack_payload(pack_lines):
    """Strip the `N=` prefixes from pack literals and return the raw base64."""
    return ''.join(line.split('=', 1)[1] for line in pack_lines if '=' in line)


def replace_section(lines, section_name, replacement):
    """Return lines with exactly one INI section body replaced."""
    header = f'[{section_name}]'
    try:
        start = lines.index(header)
    except ValueError as exc:
        raise RuntimeError(f'missing [{section_name}] section') from exc
    end = start + 1
    while end < len(lines) and not re.match(r'^\[[^]]+\]$', lines[end].strip()):
        end += 1
    return lines[:start + 1] + list(replacement) + [''] + lines[end:]


CASES = {
    # type, veterancy, zero-based occurrence among matching rank, logical u/v
    # 0.8.37: these three were vestigial (no harness wiring, no verifier branch). They
    # now reuse the WX08 layout, which is proven to put the C-zone victims in reach,
    # and differ only in the attacker's rank so the 1 blue / 1 yellow / 1 yellow + 2
    # blue table can be read per rank.
    'wx-rookie': ('A87WX', '0', 0, 43, 37),
    'wx-veteran': ('A87WX', '100', 0, 43, 37),
    'wx-elite': ('A87WX', '200', 0, 43, 37),
    'yzj-vehicle': ('A87YZJ', '0', 0, 20, 43),
    'fc-ground': ('A87FC', '0', 0, 54, 38),
    # FC01 helper: same rank-0 Fanchuan dropped directly adjacent (map 85,93)
    # to the C-zone MTNK cluster so the beam is in range at mission start and
    # the FireAt swap path executes without any mouse automation.
    'fc-ground-close': ('A87FC', '0', 0, 46, 39),
    # FC01 helper: A87SwapBeam has MinimumRange=3 while A87FC has Sight=10, so the
    # attacker must start 4..10 cells from its victim. This entry sits ~6 cells
    # east of the C-zone MTNK cluster (map 89,93), inside sight and outside the
    # minimum range, so Hunt can acquire and FireAt can execute the swap.
    'fc-ground-range': ('A87FC', '0', 0, 48, 41),
    # FC01 helper: A87FC ships CanPassiveAquire=no in rulesmd.ini and a case map
    # cannot override TechnoType rules, so assigning Hunt alone never makes the
    # Fanchuan pick a target. This entry instead parks the Fanchuan 4 cells from
    # the C-zone MTNK cluster and turns that MTNK loose on Hunt, so the enemy
    # fires first and the Fanchuan answers by retaliation. Retaliation reaches
    # FireAt regardless of CanPassiveAquire, which is what the swap hook needs.
    'fc-retaliate': ('A87FC', '0', 0, 47, 41),
    # FC01 primary case. Moving the Fanchuan itself proved unreliable (the D-zone guards
    # are the copies that were observed firing), so this case leaves the attacker on its
    # authored cell (map 34,90) and instead brings the C-zone MTNK cluster to it, 5..7
    # cells away -- inside A87SwapBeam's Range=12 and the type's Sight=10, outside its
    # MinimumRange=3. The Kirov sample stays far away so it cannot steal acquisition.
    'fc-ground-adjacent': ('A87FC', '0', 0, 22, 12),
    # FC01 reach case. This case is ARCHIVED: it was designed for the pre-rebase magnetron
    # (A87SwapBeam Range=12) and tried to widen acquisition through an A87FC.Sight=40 map
    # override, which the extension never applied (cached field, removed from the whitelist
    # in 0.8.6). Kept for history only -- do not run it.
    'fc-ground-reach': ('A87FC', '0', 0, 22, 12),
    # FC01 sweep case. Appending a [Units] record is proven to spawn the unit (an appended
    # Kirov was acquired and fired on), so the only unknown left is which cells around the
    # penned D-zone Fanchuans are walkable for a ground victim. This case rings eleven MTNK
    # candidates at 4..6 iso cells around those guards; the first walkable one produces the
    # ground swap the range window allows.
    'fc-ground-sweep': ('A87FC', '0', 0, 22, 12),
    # FC01 annulus case. Ground cells around the penned guards are mostly unwalkable, so
    # instead of guessing a few, this case fills every cell 4..6 iso cells around the one
    # Fanchuan proven to acquire targets (index 31 at map 98,78). One walkable cell is
    # enough to produce the ground swap.
    'fc-ground-annulus': ('A87FC', '0', 0, 22, 12),
    # FC01 ground-swap case. The WX cases already proved the pair (map 53,123) and the
    # Russian MTNK at (58,118) are both walkable and 7.07 iso cells apart -- that is how
    # the Wanxiang sample auto-killed its MTNK victims. Moving the Fanchuan onto that same
    # proven cell therefore puts attacker and victim inside A87SwapBeam's window (Sight=10,
    # MinimumRange=3, Range=12) on terrain the swap precheck accepts.
    'fc-ground-swap': ('A87FC', '0', 0, 15, 38),
    # FC01 paired case. Two attempts in one run, both built only from cells that already
    # hold a ground unit (the only walkability evidence available):
    #   A) the Fanchuan replaces the C-zone sample at (84,92); the surviving MTNK at
    #      (83,95) is 3.2 cells away -- inside Sight=10/Range=12, just outside MinimumRange=3;
    #   B) a second Fanchuan takes the A87N cell at (80,108); the Russian INIT at (74,102)
    #      is 8.5 cells away, comfortably inside the window.
    'fc-ground-pair': ('A87FC', '0', 0, 46, 38),
    # FC01 clean case. The paired case showed both failure modes: on a vehicle cell the
    # nearest cluster tank sat 1.4 cells away (inside MinimumRange=3, so the weapon never
    # fires), and the infantry cell was probably not tank-passable. This case puts the
    # Fanchuan on the vehicle cell (84,92) and deletes the three tanks that would sit
    # inside its minimum range, leaving exactly one victim at (83,95), 3.2 cells away.
    'fc-ground-one': ('A87FC', '0', 0, 46, 38),
    # Post-rebase case: the Fanchuan is now a Tesla Tank (A87TankBolt, Range=4), so the
    # victim has to sit inside 4 iso cells rather than the old beam's 12. It takes the C-zone
    # sample cell at (84,92) and keeps the surrounding MTNK cluster, nearest victim 2.0 cells
    # away. No override beyond the default passive-acquisition opt-in is needed because the
    # rebased unit no longer ships CanPassiveAquire=no.
    'fc-tesla': ('A87FC', '0', 0, 46, 38),
    # FC02 enemy-infantry case. Attacker keeps the proven cell (84,92); the whole ground
    # MTNK cluster is deleted so the only in-range acquisition is an INIT relocated onto
    # the proven swap cell (82,94), 2.0 iso cells away. The remaining INIT at (77,99) is
    # 7.0 cells out of Range=4.
    'fc-inf': ('A87FC', '0', 0, 46, 38),
    # FC03 enemy-building case, v3 (dual-attacker split-zap). Findings so far: passive
    # acquire never picks a passive building (v2's attacker walked clear across the map to
    # a tank), and the only way a building gets engaged is retaliation against the armed
    # ATESLA coil -- but a lone attacker eats ~3 coil zaps (lethal) before its third
    # ROF=120 shot. This case parks TWO Fanchuans beside the full-health coil at (123,31):
    # occurrence 0 at (121,33) and the D-zone guard from (92,84) at (120,34). The coil
    # alternates zaps between them, each retaliates on hit, and at least one should reach
    # the third-shot swap gate -> attempt + reject(rule) on a building target.
    'fc-bldg': ('A87FC', '0', 0, 94, 27),
    # FC04 clean air case, v2. v1 finding: a map-added Kirov with mission Sleep sits
    # PARKED, reads as IsInAir()==false, and the swap SUCCEEDS with it (documented
    # divergence). This run tests the actual airborne state instead: the map's own Kirov
    # sample is relocated 2.0 cells east of the attacker and given Area Guard so it floats
    # at flight level. Every ground target is still deleted so the air unit is the only
    # in-range acquisition.
    'fc-air': ('A87FC', '0', 0, 46, 38),
    # FC08 shore-rejection case. Attacker on the west bank of the vertical water channel
    # (48,60); a Russian hovercraft is added on the water at (50,60), 2.0 iso cells east.
    # The hovercraft is a valid ground foot target, so the swap must reach the terrain
    # precheck and be rejected because the tank cannot stand on a water cell.
    'fc-water': ('A87FC', '0', 0, 44, 4),
    # FC05 friendly force-attack case. All enemies are removed so nothing can be acquired
    # passively; a friendly A87N infantry is relocated onto (82,94) as the manual
    # Ctrl+right-click force-attack target.
    'fc-friendly': ('A87FC', '0', 0, 46, 38),
    # FC06 invalid-target cases (docs/44 stage C). The DevBuild harness in
    # A87MapOverrides.cpp drives these: once Fc06Delay frames have elapsed it injects the
    # requested invalid state into the designated target (limbo / borrowed Transporter /
    # zero health) and calls the real swap entry Fc06Rounds*3 times in one frame. The map
    # geometry only has to provide the actors - no range or acquisition geometry matters,
    # because the gate is exercised directly instead of through live fire.
    'fc06-limbo': ('A87FC', '0', 0, 46, 38),
    'fc06-transport': ('A87FC', '0', 0, 46, 38),
    'fc06-kill': ('A87FC', '0', 0, 46, 38),
    # Same-cell guard case (0.8.5). Identical geometry to fc-tesla except the MTNK that
    # shares the attacker's own cell (84,92) is NOT deleted: shooter and victim co-exist on
    # one cell. Before the guard this produced the degenerate same-cell swap; now the third
    # shot must log `swap rejected reason=same cell` and both units stay put.
    'fc-samecell': ('A87FC', '0', 0, 46, 38),
    # Stage-2 layering cases (docs/41 stage 2): split "A87 units do not respond to manual
    # move commands" (docs/34 section 8.4) from "A87 units cannot locomote at all".
    # mv-script is the map-driven locomotion control: both samples get Hunt and the far
    # INITs are the nearest enemies, so with zero player input both should walk off their
    # spawn cells toward the south-west corridor fight. The vanilla control is a
    # ZJTR-owned MTNK parked next to the A87KC.
    'mv-script': ('A87KC', '0', 0, 46, 38),
    # mv-manual is the manual-command path. Both samples sit on Guard at spawn until an
    # injected left-click selection + right-click move arrives. The ZJTR MTNK next to it
    # is the control docs/34 section 8.4 never had: selection, production and attack were
    # verified through the same channels, but a vanilla unit's right-click MOVE never was.
    'mv-manual': ('A87KC', '0', 0, 46, 38),
    # ---- FC07 桥上/桥下（0.8.17 真实高混凝土桥）----------------------------
    # 验收基准是实验图真源自带的 TEMPERATE TileSet0019 "Bridges" 高桥：绝对
    # tile 280，5x3 footprint x=100..104 / y=148..150（桥面 level 4、桥下 level 0）。
    # docs/57 §3 已证明 LOBRDB 低桥覆盖物在本引擎不建立 ContainsBridge()，生成器
    # 因此不再注入任何低桥 overlay，派生图与真源地形逐字节一致。这里 (100,150)
    # 只是 DevBuild 夹具查找 A87FC 的锚点；夹具再确定性选择两块真实桥格。
    'fc-bridge-top-to-under': ('A87FC', '0', 0, 25, 75),
    # 反向用例是 synthetic：正式 A87FC 带 TooBigToFitUnderBridge=yes，桥下状态
    # 不可自然到达；harness 人工摆放以覆盖"桥下换到桥面"的成功分支。
    'fc-bridge-under-to-top': ('A87FC', '0', 0, 25, 75),
    # ---- FC08 斜坡 --------------------------------------------------------
    # 坡地形落点 map x82..91 / y160..164（RAMP_TEMPLATE）：台顶 level 4 在 x82..85，
    # 坡面 0/1/2/3 过渡带在 x85..91，坡脚 level 0 在 x89..91。
    # fc-ramp-valid：繁川在**坡面 L2 踏步** (86,162 R39)，目标是台顶的 A87KUANG
    # @(82,160 L4)，两端都是合法可站立层，预期互换成功（`swap source=`），交换后
    # 两者高度互换（L2 <-> L4）。
    # 源格必须是 (86,162)：StageFRunSwapFixture（ext/a87/A87MapOverrides.cpp）与
    # verify_a87_stagef_runtime_log.py 都按 (86,162)/(82,160) 断言，两图同源格。
    'fc-ramp-valid': ('A87FC', '0', 0, 12, 74),
    # fc-ramp-invalid：同一个坡面 L2 踏步 (86,162 R39)，目标改到**崖壁格**
    # (84,164 tile 518 L3)——518 是 CliffSet 的崖面 tile，载具无法站立其上。两者相距
    # 2.83 iso 格（在 Range=4 内），预期在坡面预检被明确拒绝
    # （`swap rejected reason=... cannot stand on ...`）且双方 cell/Z/OnBridge 原位不变。
    'fc-ramp-invalid': ('A87FC', '0', 0, 12, 74),
    # ---- InputDiag ---------------------------------------------------------
    # inputdiag is the minimal map that arms the DevBuild-only input diagnostic
    # timer ([A87.Debug] InputDiag=yes). It is NOT a swap case: occurrence 5 is the
    # E-zone Fanchuan already at logical (4,76) = map (80,172), and the case aims it
    # at that same cell, so the map is byte-identical to the source except for the
    # appended diagnostic section. The run then measures the sampler itself (2Hz,
    # single registration line) with no swap geometry in play. Ordinary maps never
    # carry the section, which is what makes "no inputdiag output on a normal map"
    # checkable.
    'inputdiag': ('A87FC', '0', 5, 4, 76),
    # ---- Remaining Stage-F matrix -----------------------------------------
    # Engineer is parked next to the isolated Russian power plant.  The runtime
    # test issues only the final capture/repair command; geometry is deterministic.
    'e-capture': ('A87ENGINEER', '0', 0, 85, 27),       # map (112,42)
    'e-repair': ('A87ENGINEER', '0', 0, 17, 7),         # map (24,90)
    # 0.8.18 engineer bridge/disarm fixtures. The engineer has to start within
    # walking range of the object it will be ordered onto, because these cases
    # depend on the engine's own engineer logic making the trip. u/v are the
    # generator's logical coordinates. The complete official repair bridge has
    # its hut at (104,147); the engineer starts one cell away at (104,146).
    'e-bridge-repair': ('A87ENGINEER', '0', 0, 29, 75),
    'e-disarm': ('A87ENGINEER', '0', 0, 86, 28),
    # Ground/air/cadence Gatling probes.  Occurrence 1 is the D-zone A87KC.
    'kc-ground': ('A87KC', '0', 1, 18, 38),             # map (56,120)
    'kc-air': ('A87KC', '0', 1, 66, 44),                # map (110,78)
    'kc-cycle': ('A87KC', '0', 1, 52, 42),              # map (94,90)
    # Rookie Kuang beside the powered Tesla coil; after it dies the operator saves
    # and reloads the same process for KU07.
    'ku-save': ('A87KUANG', '0', 2, 92, 28),            # map (120,36)
    # Negative victim-kind probes.
    'wx-infantry': ('A87WX', '0', 0, 34, 37),           # map (71,103)
    'wx-same-owner': ('A87WX', '0', 0, 34, 37),         # map (71,103)
    'wx-multi': ('A87WX', '0', 0, 43, 37),              # map (80,94)
    'yzj-infantry': ('A87YZJ', '0', 0, 35, 37),         # map (72,102)
    # The five 32-HP C-zone tanks are one compact Kirov bomb footprint.
    'yzj-multi': ('A87YZJ', '0', 0, 43, 37),            # map (80,94)
    # Cross-effect and pressure cases.
    'x-wx-kuang': ('A87WX', '0', 0, 18, 38),            # map (56,120)
    'x-yzj-ty': ('A87YZJ', '0', 0, 22, 38),             # map (60,116)
    'x-pressure': ('A87YZJ', '0', 0, 56, 70),           # map (126,114)
    # ---- YZJ06 基洛夫行为（飞行 / 炸弹 / 死亡表现）------------------------
    # A87YZJ 预置在空中走廊起点 (60,120)（logical (20,40)），mission=Hunt，靠自动索敌
    # 起飞巡航，不需要任何玩家命令（docs/63 §4.1）。三台俄军 MTNK 落点被排在一条短
    # 航线上：(62,118)->(64,116)->(66,114)，都在防空炮 3.2 格以内，A87YZJ 投弹与
    # 巡飞时始终留在 NAFLAK 的索敌半径内。防空炮 (63,115) 是 FlakWeapon
    # (Damage=40/ROF=20/Range=12)，实测其目标获取半径远小于 12（约等于 Sight=5），
    # 因此必须贴近航线，否则整段观测窗内一炮不发（2026-10-09 首轮实测：满距 11.3 格
    # 零命中）。生命值由 CASES_HEALTH 压到 ~37%（750 HP），保证在 1200 帧（约 41 秒）
    # 观测窗内先投弹、后被击落。
    'yzj06': ('A87YZJ', '0', 0, 20, 40),                # map (60,120)
}

# Cases that deliberately make no attacker edit.  They still pass through the same
# deterministic section writer and receive an [A87.TestCase] manifest.
PASSIVE_CASES = {
    # 0.8.37: the admin-filter case has no attacker unit of its own - the tower,
    # the A87 card and the vanilla enemy are all pre-placed and the tower does
    # the acquiring.
    'a87-admin-filter',
    # 0.8.38: the hostility pulse. Neither case edits an attacker - the harness only
    # reads targets back, and in lock mode it manufactures the bad lock the user
    # reported instead of waiting for the engine to produce one (waiting for it is what
    # made the 0.8.38 'neutral-acq' run pass vacuously).
    'a87-neutral-hostility',
    'a87-neutral-lure',
    # 0.8.38, the user's item 2 directly: one of our own foot units two cells from a
    # Neutral A87 card. No harness - the pulse's own acquire line is the evidence, and it
    # is only emitted when the order is issued.
    'a87-own-hunts-card',

    # 0.8.39, player's second request: a placed A8 admin subverts the neutral cards around
    # it. Passive because nothing is ordered - the sweep is the building's own, and the
    # whole point is that no player touched anything.
    'a87-admin-onbuild',

    # 0.8.40, player's bug report: a superweapon building that is destroyed must free its
    # build slot again. Passive: nothing is ordered, the staged attackers do the work and
    # the harness reads the buildability table back at every phase.
    'a87-sw-rebuild',

    # 0.8.42, player's crash: an A87 house that a human does not control kills the game on its
    # first house AI tick, because HouseClass::UpdateAI walks the rules' role lists looking
    # for the A87 house's own war factory and dereferences the null it gets back. Nothing is
    # ordered and no harness branch is involved: the map is handed to the Russian house and
    # the A87 house is left to the AI, which is the whole variable under test.
    'a87-ai-house',

    # 0.8.43 (player): neutral A87 cards must leave the faction's utility units alone - the
    # engineer, the mining vehicle and its miner, the Tianyin tank and the spy. Passive: the
    # card's own acquisition is the test, so nothing orders it, and the five protected types
    # plus the control are silenced (see EXTRA_OVERRIDES) so the card survives to keep
    # re-deciding inside the observation window.
    'a87-neutral-protect',
    'p-no-libr', 'p-with-libr',
    'e-group', 'kc-group', 'card-neutral', 'card-group', 'x-coexist',
    # ivan-plant: the normal-IVAN control for the 0.8.20 observe crash. The
    # e-disarm fixture plants with BombListClass::Plant on an INIT, but INIT is
    # "Yuri Initiate" -- a psychic unit with Primary=PsychicJab and no bomb
    # weapon at all -- so that bomb never carries a real Ivan warhead. This case
    # is passive on purpose: a real Russian IVAN with Primary=IvanBomber /
    # Warhead=IvanBomb walks onto a real target and plants through the engine's
    # own weapon path, so "does a genuine Ivan bomb detonate safely" is answered
    # without A87 code planting anything.
    'ivan-plant',
    # ivan-plant-detector: passive on purpose (see ADDITIONS_INF). It only asks
    # whether a real bomb detonates safely while a BombSight engineer exists on
    # the map far outside its detection range; it never runs an engineer action,
    # so it is not a disarm result.
    'ivan-plant-detector',
    # ivan-plant-adjacent: also passive (see ADDITIONS_INF). Pairs with
    # ivan-plant-detector to isolate BombSight adjacency from any A87 order.
    'ivan-plant-adjacent',
    # ku-saveload: KU07 save/load fixture. It is passive (no attacker edit) because
    # the rookie Kuang must be relocated by hand and killed naturally by the B-zone
    # execution tower. The ku-save fixture puts the Kuang at (120,36) but leaves the
    # ATESLA at full health, so the tower survives and kills the three spawned cards
    # too -- a control run (no save/load) proved the mid dump shows 3 cards and the
    # final dump shows 0, so ku-save cannot distinguish "lost on load" from "killed
    # by the tower". Here the tower is weakened (see STRUCTURE_HEALTH_EDITS) so the
    # cards destroy it right after spawning and survive to the final dump.
    'ku-saveload',
    # min-convert-building: the 0.8.23 A87 mining harness case. It is passive
    # (no attacker edit) because the DevBuild harness in A87MapOverrides.cpp finds
    # the factory and the adjacent recruit and issues the engine's own Enter
    # order; the map only has to stage an explainable initial state.
    'min-convert-building',
    # min-m03: the deploy+harvest fixture. Passive (no attacker edit); the harness
    # orders the adjacent A87N to board the mobile A87MM, waits for the real
    # conversion, then deploys it and watches the miner harvest ore and the house's
    # harvested credits grow. The map carries the ore fields.
    'min-m03',
    # min-v04 / min-m06a / min-m06b: passive multi-entrant rosters. The harness
    # delivers one legal Enter at a time from the staged A87N crowd (see MinBatch
    # in the map manifest); MIN-M06b alternates between its two factories.
    'min-v04', 'min-m06a', 'min-m06b',
    # min-m07 (0.8.53): the graded conversion. Same packed-vehicle batch path, but the
    # staged crowd is recruits plus blue and yellow cards, so the log has to show each
    # type paying out its own miner grade (A87MINER / A87MINERB / A87MINERY).
    'min-m07',
    # min-m05: the 0.8.26 player-build case. Fully passive -- the harness issues no
    # order at all. The map only stages the explainable starting state (the lab's
    # own A87 Construction Yard / Power Plant pre-requisites, credits, a marked ore
    # field and idle A87N recruits); the player really produces and places the
    # mining factory and, on the strict path, boards an A87N onto it, and the
    # harness only reads the engine's conversion/harvest/income evidence.
    'min-m05',
    # min-v05: the 0.8.27 permission fixture. Passive (no attacker edit); the
    # harness orders the engine's own Mission::Enter from four staged infantry --
    # one A87N control, one same-owner non-A87 occupier, two enemy samples -- and
    # reads which of them actually converted. Only A87N may convert; the occupier
    # must become an ordinary garrison and the enemy samples must survive.
    'min-v05',
    # min-v06: the 0.8.27 conversion-disturbance fixture. Passive; the harness
    # orders one A87N Enter and a same-tick Move on the packed factory, then the
    # verifier proves the conversion still completes exactly once with nothing
    # duplicated or swallowed while the move was in flight.
    'min-v06',
    # min-m08: 0.8.53 click-path legality (player's report that blue / yellow cards cannot
    # enter the mining truck). Passive and read-only: the harness asks the engine's own
    # QueryCanEnter radio -- the gate a player's click goes through, which the
    # QueueMission(Mission::Enter) path used by the other mining cases does NOT consult --
    # for one sample of every relevant infantry type, in two phases so an instance that
    # changed ownership can be told from one that was ours from the start.
    'min-m08',
    # min-m09: the same probe against the DEPLOYED form. With an ore field under the
    # factory the engine keeps it as the A87MMM building, which is the layer where the
    # stock occupy rule (CanBeOccupied and Occupier or Assaulter) actually decides the
    # click - the truck answered QueryCanEnter for every type, so the card complaint has
    # to be measured here.
    'min-m09',
    # min-v03: 0.8.27 garrison-firepower fixture. Passive; the batch machinery
    # boards MinBatch=30 recruits, of which 20 hit the miner cap and the
    # remaining 10 stay on as the open-topped garrison, and the harness then only
    # samples the health of the enemy tank parked one cell away.
    'min-v03',
    # min-b05: 0.8.27 damage / blackout / engineer-repair fixture. Passive; the
    # batch boards a small roster, the harness drives the packed factory onto ore
    # with a legal Move so the engine deploys the A87MMM, and then the fixture
    # only watches (a real weapon hit, a real engineer order, read-only state).
    'min-b05',
    # min-p01-*: 0.8.27 form round-trip fixtures. Passive; the batch machinery
    # boards N miners, then the harness deploys via TryToDeploy and watches the
    # count survive the deploy/undeploy round trip.
    'min-p01-1',
    'min-p01-10',
    'min-p01-20',
    # 0.8.28: the five new-unit mechanics fixtures (docs/update_a87_1010 rows 5-9).
    # All passive: the harness in A87MapOverrides.cpp stages the starting state and
    # then issues exactly one engine command per case (Mission::Unload to deploy the
    # broadcaster, Mission::Attack for the sniper, Mission::Capture for the spy
    # infiltration) or one engine weapon detonation for the Tanya kills. Nothing on
    # the map arms them.
    'a87-studio',
    'a87-deso-heal',        # row 5: the deployed broadcaster's heal aura
    'a87-snipe-convert',    # row 6: the sniper promotes an A87 infantry victim
    'a87-spy-unlock',       # row 7: infiltrating an enemy barracks unlocks production
    'a87-ivan-immune',      # row 8: neutral A87 cards may not attack the Ivan
    'a87-tany-convert',     # row 9: the Tanya's kills turn into friendly cards
    'a87-neutral-building', # neutral recruit/card damage receiver matrix
    'a87-kuang',            # rank-dependent kill and death cards
}

# Cases whose maps carry a real ore field, keyed to the map's factory anchor(s)
# so a miner has something to harvest near each factory (see
# build_min_ore_pack_lines).
#
# 0.8.24 (t-014): only MIN-M03 carries ore. The engine packs/unpacks the A87
# factory according to nearby ore -- with ore in range it stays the deployed
# A87MMM BUILDING, which never completes a scripted Mission::Enter (occupants
# stayed 0 across five runs), so the batch rosters could never fill. With no ore
# it stays the packed A87MM VEHICLE, the exact form whose cargo path min-m03 and
# min-convert-building proved. MIN-M03 needs ore for the harvest/income leg; the
# cap/regen/dual-factory cases (V04/M06a/M06b) must run ore-free so their
# entrants can actually board. This is the deliberate ore/no-ore control pair.
ORE_CASES = {
    'a87-neutral-building': [(20, 112)],
    'min-m03': [(20, 112)],
    'min-m09': [(20, 112)],
    # 0.8.25 (t-015): MIN-M06a/MIN-M06b now use the same ore/no-ore control the
    # main model asked for, but with the two zones separated in space instead of
    # by case. Each factory anchor is at (20,112) / (44,112) on a large stretch of
    # clear ground with NO ore within ~20 cells, so the map-placed A87MM stays the
    # packed vehicle while its 20-strong roster boards through the proven cargo
    # path. A compact ore field ~20 cells north (anchor y=92, laid at
    # x+4..x+12/y-4..y+4) is the destination a legal move order drives to, where
    # the engine deploys the A87MMM and the slaves materialise to harvest.
    'min-m06a': [(20, 92)],
    'min-m06b': [(20, 92), (44, 92)],
    # 0.8.27: MIN-B05 needs the deployed A87MMM building sitting on ore so its
    # miners really harvest during the damage/repair window -- same field and
    # same move target MIN-M06a already proved.
    'min-b05': [(20, 92)],
    # 0.8.26 (t-016): MIN-M05 is a player-build case, so its ore field has to sit
    # right beside the lab's own pre-placed A87 base (ConYard at (10,98), Power at
    # (16,92)/(19,89)/(22,86)) -- a structure can only be placed on the build
    # border around an existing building, so the ore must be within that border for
    # a single player placement to land near ore and keep the factory a building.
    # Two overlapping anchors cover the clear ground immediately south/south-east
    # of the ConYard, so whichever border cell the player uses is within the ore
    # scan that decides building-vs-vehicle.
    'min-m05': [(8, 102), (4, 96)],
}

# case -> mission written into the attacker record instead of the default Hunt.
CASES_MISSION = {
    'mv-manual': 'Guard',
    'e-capture': 'Guard',
    'e-repair': 'Guard',
    # 0.8.18: both engineer cases must stand still until the harness has armed
    # the start state and issued the order at frame 90. Guard would let the
    # engineer wander off before the order, and Hunt would kill the INIT target
    # before the bomb is even planted.
    'e-bridge-repair': 'Guard',
    'e-disarm': 'Guard',
    # DevBuild detonates these cases at frame 30. Sleep is required because Guard
    # still permits passive acquisition and can kill the fixture first.
    'wx-infantry': 'Sleep',
    'wx-same-owner': 'Guard',
    'wx-multi': 'Sleep',
    'wx-rookie': 'Sleep',
    'wx-veteran': 'Sleep',
    'wx-elite': 'Sleep',
    'yzj-infantry': 'Sleep',
    'yzj-multi': 'Sleep',
    'x-wx-kuang': 'Sleep',
    'x-yzj-ty': 'Sleep',
    'x-pressure': 'Sleep',
    'ku-save': 'Guard',
    # FC07/FC08 are driven once by the DevBuild harness at frame 90. Sleep keeps
    # the authored source on its fixture cell and prevents unrelated acquisition.
    'fc-bridge-top-to-under': 'Sleep',
    'fc-bridge-under-to-top': 'Sleep',
    'fc-ramp-valid': 'Sleep',
    'fc-ramp-invalid': 'Sleep',
}


# case -> extra [A87.TechnoOverrides] lines besides the default passive-acquisition opt-in.
# Only the runtime-read switches (CanPassiveAquire/CanRetaliate/OpportunityFire) are
# supported by the extension; Sight/GuardRange were removed from the whitelist in 0.8.6
# because those fields are cached at rules-parse time and the override never reached units.
EXTRA_OVERRIDES = {
    'a87-kuang': [
        f'{type_id}.{key}=no'
        for type_id in ('A87KUANG', 'MTNK', 'E1', 'A87BLUE', 'A87YELLOW')
        for key in ('CanPassiveAquire', 'CanRetaliate', 'OpportunityFire')
    ],
    'a87-neutral-building': [
        f'{type_id}.{key}=no'
        for type_id in ('A87N', 'A87BLUE', 'A87YELLOW', 'E1')
        for key in ('CanPassiveAquire', 'CanRetaliate', 'OpportunityFire')
    ],
    # yzj06 does not carry the A87FC default opt-in; its own airship needs passive
    # acquisition so Hunt alone reliably picks the corridor MTNKs (the shipped ZEP/
    # A87YZJ do not declare the flag either).
    'yzj06': ['A87YZJ.CanPassiveAquire=yes'],
    # Keep the armed carrier from acquiring the planter or nearby engineer.
    # CanRetaliate alone does not disable passive acquisition. Disable all
    # supported autonomous fire switches for this fixture, retaining the real
    # explicit IVAN Attack order and the engineer's ordinary defuse weapon.
    # These flags do not establish the killer in earlier failed runs.
    'e-disarm': ['A87N.CanPassiveAquire=no', 'A87N.CanRetaliate=no',
                 'A87N.OpportunityFire=no', 'IVAN.CanPassiveAquire=no',
                 'IVAN.CanRetaliate=no', 'IVAN.OpportunityFire=no'],
    # min-v03: the enemy sample must be a target, not a second shooter. Turning
    # off all three autonomous-fire switches for MTNK leaves the garrison's own
    # Crash weapon as the only damage source in the scenario, so a falling enemy
    # health can only mean the garrison fired. A87N's opt-in is made explicit so
    # the case never depends on what the cloned rules happen to ship.
    'min-v03': ['MTNK.CanPassiveAquire=no', 'MTNK.CanRetaliate=no',
                'MTNK.OpportunityFire=no', 'A87N.CanPassiveAquire=yes'],
    # 0.8.28 new-unit fixtures. Each one silences the *other* side so the movement
    # under test is the only movement in the scenario.
    #   row 6: only the victim is silenced. It must not shoot the sniper before the
    #   AWP's first shot, or the conversion could never be reached. The sniper keeps
    #   its shipped switches on purpose: the accepted run showed that switching off
    #   its own acquisition (A87SNIPE.CanPassiveAquire=no) also stopped it from firing
    #   on the fixture's explicit Attack order, so the conversion never happened.
    'a87-snipe-convert': [f'{name}.{flag}=no'
                          for name in ('A87BLUE', 'A87N', 'A87PROTO', 'A87YELLOW', 'E1')
                          for flag in ('CanPassiveAquire', 'CanRetaliate', 'OpportunityFire')],
    #   row 8: the immune unit and the control must not shoot the neutral card, so
    #   the card survives the whole observation window and keeps re-deciding. The
    #   neutral card keeps its shipped values because its acquisition IS the test.
    'a87-ivan-immune': ['A87IVAN.CanPassiveAquire=no', 'A87IVAN.CanRetaliate=no',
                        'A87IVAN.OpportunityFire=no',
                        'A87YELLOW.CanPassiveAquire=no', 'A87YELLOW.CanRetaliate=no',
                        'A87YELLOW.OpportunityFire=no'],
    #   row 28: the five protected types and the control must not shoot back, or a returning
    #   shot would end the card before it has to choose between them. The neutral card keeps
    #   its shipped switches because its acquisition is exactly what is under test.
    'a87-neutral-protect': [
        switch
        for type_id in ('A87ENGINEER', 'A87MM', 'A87MINER', 'A87TY', 'A87SPY', 'A87YELLOW')
        for switch in (f'{type_id}.CanPassiveAquire=no', f'{type_id}.CanRetaliate=no',
                       f'{type_id}.OpportunityFire=no')
    ],
    #   row 9: all three of them are silenced. The victims must not fight back, and the
    #   Tanya must not shoot them herself: with her switches on, the previous run showed
    #   her killing the infantry victim before the fixture's staged detonation, which
    #   left that detonation nothing to hit. Her identity as the killer is what the case
    #   needs, and the staged detonations carry it explicitly.
    'a87-tany-convert': ['MTNK.CanPassiveAquire=no', 'MTNK.CanRetaliate=no',
                         'MTNK.OpportunityFire=no',
                         'E1.CanPassiveAquire=no', 'E1.CanRetaliate=no',
                         'E1.OpportunityFire=no',
                         'A87TANY.CanPassiveAquire=no', 'A87TANY.CanRetaliate=no',
                         'A87TANY.OpportunityFire=no'],
}


# case -> replacement health for the edited attacker record (map field 2, 0..256 scaled
# onto the type's Strength). yzj06 is the only case that needs a finite time-to-kill: a
# full 2000-HP airship outlives a 1200-frame observation even under continuous FlakWeapon
# fire, so the fixture flies it at ~37% health (750 HP) and the single NAFLAK can down it
# inside the window. This is a fixture-only health value; shipped rules are untouched.
CASES_HEALTH = {
    'yzj06': '96',
}


# case -> list of (unit type, cell X, cell Y, new mission) applied to enemy
# (non-player) records so a case can provoke a reaction without mouse input.
PROVOKERS = {
    'fc-retaliate': [('MTNK', '84', '94', 'Hunt')],
    # mv-script: the ZJTR-owned vanilla control must Hunt exactly like the A87KC sample,
    # so both walk off their spawn cells with zero player input.
    'mv-script': [('MTNK', '88', '88', 'Hunt')],
    # FC04 v2: wake the relocated Kirov into an airborne Area Guard so the swap gate sees
    # a genuinely in-air target. Matches the post-relocation coordinates because
    # relocations are applied to the same record first.
    'fc-air': [('ZEP', '86', '92', 'Area Guard')],
    'kc-air': [('ZEP', '106', '82', 'Area Guard')],
    # KU07: the relocated Kuang must not shoot back at the weakened tower (one card
    # volley equivalent would destroy it before the Kuang dies and no cards would
    # spawn), so put it to Sleep. It is still a valid target for the tower.
    'ku-saveload': [('A87KUANG', '120', '36', 'Sleep')],
}


# case -> list of (unit type, X, Y) records to drop outright. The Kirov sample steals the
# Fanchuan's acquisition everywhere, so the ground cases remove it; the paired case also
# frees the two cells it wants to reuse.
DELETIONS = {
    'fc-ground-adjacent': [('ZEP', '106', '82')],
    'fc-ground-reach': [('ZEP', '106', '82')],
    'fc-ground-sweep': [('ZEP', '106', '82')],
    'fc-ground-annulus': [('ZEP', '106', '82')],
    'fc-ground-swap': [('ZEP', '106', '82')],
    'fc-ground-pair': [('ZEP', '106', '82'), ('MTNK', '84', '92'), ('A87N', '80', '108')],
    'fc-ground-one': [
        ('ZEP', '106', '82'),
        ('MTNK', '84', '92'),   # freed for the Fanchuan
        ('MTNK', '83', '93'),   # would sit 1.4 cells away, inside MinimumRange=3
        ('MTNK', '84', '94'),   # 2.0 cells
        ('MTNK', '82', '94'),   # 2.8 cells
    ],
    # Post-rebase: the Fanchuan's own cell is freed and the Kirov sample removed so the only
    # reachable enemies are the adjacent ground MTNKs inside the Tesla Tank's Range=4.
    'fc-tesla': [('MTNK', '84', '92'), ('ZEP', '106', '82')],
    # fc-samecell: like fc-tesla but the tank ON (84,92) stays -- the whole point is that
    # the shooter and this victim share the cell. The rest of the cluster is cleared so the
    # overlapping tank is the only possible acquisition.
    'fc-samecell': [
        ('MTNK', '82', '94'), ('MTNK', '83', '93'),
        ('MTNK', '83', '95'), ('MTNK', '84', '94'),
        ('ZEP', '106', '82'),
    ],
    # FC02: clear the ground cluster and the roaming Kirov so the relocated INIT plus the
    # two added INITs below are the only in-range targets; the far INIT (77,99) is 7.0 cells
    # out of Range=4 and stays as the verifier's enemy-infantry negative control.
    'fc-inf': [
        ('MTNK', '82', '94'), ('MTNK', '83', '93'),
        ('MTNK', '83', '95'), ('MTNK', '84', '94'),
        ('ZEP', '106', '82'),
    ],
    # FC03: the Kirov sample is roaming-acquisition insurance; nothing else is within
    # Range=4 of the coil pocket at (121,33)/(120,34) -- NAPOWR(116,38) is 5.0 cells out
    # and passive buildings are not auto-acquired anyway (v2 finding).
    'fc-bldg': [('ZEP', '106', '82')],
    # FC04 v2: ground cluster goes; the Kirov sample STAYS and becomes the airborne target.
    'fc-air': [
        ('MTNK', '82', '94'), ('MTNK', '83', '93'),
        ('MTNK', '83', '95'), ('MTNK', '84', '94'),
    ],
    # FC08: Kirov insurance only; the nearest other unit, MTNK (52,52), is 8.0 cells out.
    'fc-water': [('ZEP', '106', '82')],
    # FC05 v4: the map verifier demands >=8 enemy vehicles and a neutral vehicle as
    # negative controls, so they cannot simply be deleted. Compromise: delete only the
    # eight vehicles nearest the attacker (C cluster + west corridor); the other eight
    # Russian vehicles and the Neutral sentinel are relocated ~58 iso cells into the SE
    # corner, far beyond anything the Hunt attacker can reach during the short manual
    # force-attack window. Records survive, so the verifier stays green.
    'fc-friendly': [
        ('MTNK', '84', '92'), ('MTNK', '82', '94'), ('MTNK', '83', '93'),
        ('MTNK', '83', '95'), ('MTNK', '84', '94'),
        ('MTNK', '58', '118'), ('MTNK', '62', '114'), ('MTNK', '66', '110'),
    ],
    # mv-script / mv-manual: clear the C-zone cluster (the freed cells become the sample
    # pair) and send the Kirov away; in mv-script the corridor tanks are ~18 iso cells out
    # (the A87KC walks to the nearer far INIT instead), and in mv-manual everything stays
    # out of acquisition while the samples wait for manual orders.
    'mv-script': [
        ('MTNK', '84', '92'), ('MTNK', '82', '94'), ('MTNK', '83', '93'),
        ('MTNK', '83', '95'), ('MTNK', '84', '94'),
        ('ZEP', '106', '82'),
    ],
    'mv-manual': [
        ('MTNK', '84', '92'), ('MTNK', '82', '94'), ('MTNK', '83', '93'),
        ('MTNK', '83', '95'), ('MTNK', '84', '94'),
        ('ZEP', '106', '82'),
    ],
    # FC06: the proven fc-tesla geometry (attacker onto (84,92), Kirov sample away).
    # The harness drives the gate directly, so no victim cluster is needed and the
    # remaining MTNKs stay as the transport mode's borrowable vehicle pool.
    'fc06-limbo': [('MTNK', '84', '92'), ('ZEP', '106', '82')],
    'fc06-transport': [('MTNK', '84', '92'), ('ZEP', '106', '82')],
    'fc06-kill': [('MTNK', '84', '92'), ('ZEP', '106', '82')],
    # Keep the airborne target unique for KC02.
    'kc-air': [('MTNK', '114', '74')],
    # Replace the first low-health C-zone tank with the special victim type.
    'x-wx-kuang': [('MTNK', '58', '118')],
    # Free the player-owned fixture cell used by the WX07 harness.
    'wx-same-owner': [('INIT', '74', '102')],
    # Keep X02's special TY as the unique closest victim.
    'x-yzj-ty': [('MTNK', '58', '118'), ('MTNK', '62', '114')],
}

# F-zone authored stress units (type, map X, map Y).  x-pressure replaces all of them with
# enemy-owned copies so a single Hunt Kirov can drive the complete chain autonomously.
F_STRESS_UNITS = [
    ('A87KUANG', '126', '118'), ('A87TY', '130', '114'),
    ('A87KUANG', '130', '122'), ('A87TY', '131', '121'),
    ('A87KUANG', '132', '120'), ('A87TY', '133', '119'),
    ('A87KUANG', '134', '118'), ('A87TY', '131', '123'),
    ('A87KUANG', '132', '122'), ('A87TY', '133', '121'),
    ('A87KUANG', '134', '120'), ('A87TY', '135', '119'),
    ('A87KUANG', '132', '124'), ('A87TY', '133', '123'),
    ('A87KUANG', '134', '122'), ('A87TY', '135', '121'),
    ('A87KUANG', '136', '120'), ('A87TY', '133', '125'),
    ('A87KUANG', '134', '124'), ('A87TY', '135', '123'),
    ('A87KUANG', '136', '122'), ('A87TY', '137', '121'),
]
DELETIONS['x-pressure'] = list(F_STRESS_UNITS)

# Structure-only case transforms.
STRUCTURE_DELETIONS = {
    'p-no-libr': [('A87LIBR', '42', '66')],
    # KU07 fixture: remove the Russian power plant beside the execution tower so the
    # spawned cards target the (1-HP) tower and destroy it, instead of ignoring it and
    # shooting the plant while the tower kills them (see STRUCTURE_HEALTH_EDITS).
    'ku-saveload': [('NAPOWR', '116', '38')],
}

# case -> list of (type, X, Y, new health) edits applied to authored structures.
STRUCTURE_HEALTH_EDITS = {
    'e-repair': [('A87POWER', '19', '89', '128')],
    # KU07: the execution tower must survive only long enough to kill the sleeping
    # Kuang and must then die immediately. A 20-HP tower is not enough: the run log
    # showed the spawned cards preferring the nearby NAPOWR at (116,38), so they
    # never shot the tower, which then whittled them down. The tower is therefore
    # set to 1 HP *and* the competing power plant is deleted (DELETIONS), leaving
    # the tower as the only nearby enemy target: the first card volley destroys it
    # and the three spawned cards survive to the harness final dump.
    'ku-saveload': [('ATESLA', '123', '31', '1')],

}

# case -> list of (infantry type, cell X, cell Y) records to append to [Infantry]. Used where
# the third-shot swap gate needs more than the map's own infantry samples can offer: a basic
# INIT dies to a single 135-damage bolt, so FC02 chains through several of them.
ADDITIONS_INF = {
    # 0.8.38: the two objects the hostility pulse is asserted on. The card must survive
    # to the harness's later stages, so the real enemy it is expected to switch to is put
    # to Sleep - it can then be reached and shot at without shooting back.
    'a87-neutral-hostility': [
        ('Neutral', 'A87BLUE', '256', '32', '110', 'Guard'),
        ('Russians', 'E1', '256', '30', '112', 'Sleep'),
    ],
    # The exemption control needs nothing but the card; the signal device is a structure.
    # Two cards on purpose. The near one walks onto the device by itself - the device is an
    # A87 building and neutral cards do lock onto those - so it can only ever test the
    # exemption, never the magnet. The far one sits fourteen cells away, beyond its own
    # A87BlueCrash Range=6 and Sight=5, so if it ends up attacking the device, the
    # device's pulse is what put it there. That is the signal device's first runtime case
    # (docs item 6 has been open since 0.8.33).
    'a87-neutral-lure': [
        ('Neutral', 'A87BLUE', '256', '30', '110', 'Guard'),
        ('Neutral', 'A87BLUE', '256', '40', '110', 'Guard'),
    ],
    # One of ours and one card, ten cells apart. The card is put to Sleep: in the first two
    # runs the awake card reached our unit first, our unit answered by retaliation, and the
    # pulse correctly left a unit that already holds a target alone - which made the case
    # unable to tell the pulse from the engine. Asleep, the card can neither move nor shoot,
    # so the only way our sniper can ever hold it as a target is the pulse. A sleeping
    # target is still a perfectly legal thing to shoot.
    'a87-own-hunts-card': [
        ('ZJTRCountry', 'A87SNIPE', '256', '30', '110', 'Guard'),
        ('Neutral', 'A87BLUE', '256', '40', '110', 'Sleep'),
    ],


    # Ten cards, a dog and the vehicle in ADDITIONS are eligible.
    # The far blue card is the radius control.
    'a87-admin-onbuild': [
        ('Neutral', 'A87BLUE', '256', '28', '110', 'Sleep'),
        ('Neutral', 'A87BLUE', '256', '30', '110', 'Sleep'),
        ('Neutral', 'A87BLUE', '256', '32', '110', 'Sleep'),
        ('Neutral', 'A87BLUE', '256', '30', '112', 'Sleep'),
        ('Neutral', 'A87BLUE', '256', '28', '112', 'Sleep'),
        ('Neutral', 'A87BLUE', '256', '26', '112', 'Sleep'),
        ('Neutral', 'A87YELLOW', '256', '34', '112', 'Sleep'),
        ('Neutral', 'A87YELLOW', '256', '24', '112', 'Sleep'),
        ('Neutral', 'A87N', '256', '26', '108', 'Sleep'),
        ('Neutral', 'A87N', '256', '24', '108', 'Sleep'),
        ('Neutral', 'A87DOG', '256', '28', '108', 'Sleep'),
        ('Neutral', 'A87BLUE', '256', '44', '110', 'Sleep'),
    ],
    # 0.8.37 admin filter: the two candidates, two cells either side of the tower.
    'a87-admin-filter': [
        # Keep the neutral candidate outside the expanded on-build sweep.
        ('Neutral', 'A87DESO', '256', '44', '110', 'Sleep'),
        # Two facts decide this cell: it must stay outside the freshly controlled
        # card's Range=6 (it shot the first attempt's rifleman dead), and it must sit
        # *beyond* the old Range=7 so the tower firing on it also proves the new 12.
        ('Russians', 'E1', '256', '18', '112', 'Sleep'),
    ],
    'a87-kuang': [('Russians', 'E1', '256', str(18+rank*8), str(112+rank*8), 'Guard')
                  for rank in range(3)] + [
        ('ZJTRCountry', 'E1', '256', '74', '112', 'Guard'),
        ('Russians', 'E1', '256', '80', '112', 'Guard'),
    ],
    # FC02: two more in-range INITs on proven-walkable cells freed by the deletions above.
    # Nearest-first the attacker should fire at (83,93) 1.0, then (82,94) 2.0, then (84,94)
    # 2.0 -- the third FireAt is the one that reaches the swap.
    'fc-inf': [('INIT', '83', '93'), ('INIT', '84', '94')],
    # FC07 uses a real infantry type under the imported bridge footprint. The harness
    # selects this exact record and constructs the layer flags deterministically.
    'fc-bridge-top-to-under': [('INIT', '104', '150')],
    'fc-bridge-under-to-top': [('INIT', '104', '150')],
    # 0.8.21 e-disarm: a real Russian IVAN and a real A87N carrier, both with
    # explicit owners so the two are hostile -- that hostility is what makes the
    # Ivan willing to plant at all. The previous fixture used two INITs and had
    # the runtime call BombListClass::Plant directly; docs/71 section 4 showed
    # that run was the only one that fatal-errored while the real-IVAN control
    # over the same window was clean, and INIT carries no bomb weapon at all
    # (Primary=PsychicJab), so the bomb it produced was never a real one.
    # Now nothing plants: the IVAN is ordered onto the carrier and its own
    # IvanBomber/IvanBomb weapon chain does the work.
    # Geometry: the carrier sits at (113,43), the Ivan at (111,43) two cells west,
    # and the engineer is parked at (114,42) -- one cell from the carrier, inside
    # BombSight=4, so BombVisible genuinely becomes true.
    #
    # 0.8.21: the Ivan is on **Guard** and the harness pins it onto the carrier
    # with SetTarget + Attack. Hunt was tried first and is wrong here: the Ivan
    # plants on the *nearest* hostile, which is the engineer one cell away, so the
    # bomb landed on the engineer at frame 32 -- 58 frames before the harness armed
    # -- and the case never reached the carrier at all.
    'e-disarm': [('Russians', 'IVAN', '111', '43', 'Guard'),
                 ('ZJTRCountry', 'A87N', '113', '43', 'Guard')],
    # ivan-plant: a real Russian IVAN (Primary=IvanBomber, Warhead=IvanBomb) and
    # a real A87 recruit as its victim. The two must be hostile, so the explicit
    # 5-tuple form sets the owners: the Ivan is Russian and the recruit belongs
    # to the map player, ZJTRCountry. They are two cells apart so the Ivan's own
    # Range=1.5 weapon closes by itself under Hunt, with no A87 order involved.
    'ivan-plant': [('Russians', 'IVAN', '111', '43', 'Hunt'),
                   ('ZJTRCountry', 'A87N', '113', '43', 'Guard')],
    # ivan-plant-detector: the 0.8.21 single-variable control. ivan-plant passes
    # with a real IVAN bomb; e-disarm fatals with the same real IVAN bomb plus an
    # engineer parked one cell away. The only difference between those two runs
    # is the engineer, whose BombSight=4 makes the engine set BombVisible=1 on the
    # carrier -- something no passing run ever reached. This case keeps the
    # engineer but parks it at (100,144), 30+ cells from the carrier and far
    # outside BombSight, so the bomb is planted exactly as in ivan-plant while
    # BombVisible stays 0. Pass => the engineer being able to *see* the bomb is
    # the trigger. Fail => merely having an engineer on the map is enough, and
    # the trigger is something else about the unit.
    'ivan-plant-detector': [('Russians', 'IVAN', '111', '43', 'Hunt'),
                            ('ZJTRCountry', 'A87N', '113', '43', 'Guard'),
                            ('ZJTRCountry', 'A87ENGINEER', '100', '144', 'Guard')],
    # ivan-plant-adjacent: the other half of the 0.8.21 pair, and the cleanest
    # test of the adjacency hypothesis. ivan-plant and ivan-plant-detector both
    # PASS with a real Ivan bomb and an engineer 30+ cells away; e-disarm FATALS
    # with the same bomb and an engineer one cell away. This case keeps the
    # engineer adjacent but removes every A87 order -- passive, like the other two
    # controls, so the only variable left versus ivan-plant-detector is the
    # engineer's distance. If it passes, A87's SetTarget/QueueMission was required
    # for the crash; if it fatals, mere BombSight adjacency is enough.
    'ivan-plant-adjacent': [('Russians', 'IVAN', '111', '43', 'Hunt'),
                             ('ZJTRCountry', 'A87N', '113', '43', 'Guard'),
                             ('ZJTRCountry', 'A87ENGINEER', '112', '42', 'Guard')],
    # Explicit owner+mission form: (owner, type, x, y, mission).
    'card-neutral': [
        ('Neutral', 'A87BLUE', '80', '100', 'Hunt'),
        ('Neutral', 'A87YELLOW', '81', '101', 'Hunt'),
    ],
    'card-group': [
        ('ZJTRCountry', 'A87BLUE', '40', '100', 'Guard'),
        ('ZJTRCountry', 'A87YELLOW', '41', '99', 'Guard'),
    ],
    # Preserve the verifier's second enemy-infantry negative control after the
    # authored INIT cell is freed for WX07's same-owner vehicle fixture.
    'wx-same-owner': [('INIT', '80', '100')],
    # 0.8.23 mining harness: one friendly recruit beside the A87MMM at (20,112),
    # on Guard so it stays put until the harness issues the Enter order. The
    # generator writes it on the cell west of the building.
    'min-convert-building': [('ZJTRCountry', 'A87N', '19', '112', 'Guard')],
    # min-m03: three recruits near the factory. The harness orders the nearest
    # idle one; the rest are ordinary Guard samples that the miner-cap tests can
    # draw on later. All sit on default (clear) ground west of the factory.
    'min-m03': [
        ('ZJTRCountry', 'A87N', '19', '112', 'Guard'),
        ('ZJTRCountry', 'A87N', '18', '112', 'Guard'),
        ('ZJTRCountry', 'A87N', '19', '114', 'Guard'),
    ],
    # min-v04: 40 recruits cover the 20-miner roster, the 15 garrison and the
    # rejected 36th entrant. min-m06a: 30 cover 20 miners, 3 killed by damage and
    # one extra delivery; min-m06b: 30 split between its two factories.
    'min-v04': build_min_entrants(40),
    # min-m07 (0.8.53): 2 recruits + 2 blue cards + 2 yellow cards on disjoint cells.
    # The harness always picks the nearest not-yet-ordered convertible, so the six orders
    # interleave the three types; what matters is that every type is ordered once and each
    # order resolves into its own miner grade.
    'min-m07': (build_min_entrants(2)
                + build_min_entrants(2, type_id='A87BLUE', offset=2)
                + build_min_entrants(2, type_id='A87YELLOW', offset=4)),
    # 0.8.25: MIN-M06a boards 20 miners + the one extra delivery (21st) beside
    # factory A. MIN-M06b boards 20 beside factory A and 6 beside factory B, so the
    # two rosters genuinely differ (the task asks for different counts).
    'min-m06a': build_min_entrants(24),
    'min-m06b': build_min_entrants(22) + build_min_entrants(12, MIN_ENTRANT_REGION_B),
    # min-m05: idle recruits beside the base/ore so the player can board one onto
    # the factory they build. The harness issues no order for this case.
    'min-m05': build_min_entrants(8, MIN_ENTRANT_REGION_M05),
    # min-v05: three staged infantry for the permission fixture. The A87N is the
    # positive control (carries A87.MiningFactory.Convertible=yes, must convert);
    # the E1 and E2 are same-owner non-A87 occupiers (no Convertible flag, must
    # become ordinary garrison passengers and never miners). All three share one
    # owner on purpose: an open-topped A87MM lets its armed garrison fire out, so
    # any enemy sample parked next to it is simply shot dead by that garrison --
    # combat, not the conversion gate. Keeping the samples same-owner removes that
    # confound and leaves the test deterministic; the rule's owner/garrison branches
    # are already exhaustively covered by the pure-rule truth table in
    # scripts/verify_a87_mining.py. They sit on clear ground west of the map-placed
    # A87MM at (20,112) in a no-ore area, so the factory stays a packed vehicle whose
    # cargo path is the proven boarding route.
    'min-v05': [
        ('ZJTRCountry', 'A87N', '19', '112', 'Guard'),
        ('ZJTRCountry', 'E1', '18', '112', 'Guard'),
        ('ZJTRCountry', 'E2', '18', '114', 'Guard'),
    ],
    # min-v06: one recruit beside the packed A87MM. The harness orders its Enter
    # and, in the same tick, a player-level Move on the factory (dest 24,112,
    # clear strip at y=112), so the disturbance provably lands inside the
    # enter/convert window. The verifier checks the conversion still completes
    # exactly once and nothing is duplicated or swallowed mid-move.
    'min-v06': [
        ('ZJTRCountry', 'A87N', '19', '112', 'Guard'),
    ],
    # min-m08: one sample per type the answer could depend on. The three convertible ones
    # (recruit + two cards) are the subject; the engineer / sniper / dog are the
    # comparators that decide whether the answer tracks a data flag or card-hood.
    'min-m08': [
        ('ZJTRCountry', 'A87N', '19', '112', 'Guard'),
        ('ZJTRCountry', 'A87BLUE', '19', '114', 'Guard'),
        ('ZJTRCountry', 'A87YELLOW', '19', '116', 'Guard'),
        ('ZJTRCountry', 'A87ENGINEER', '18', '114', 'Guard'),
        ('ZJTRCountry', 'A87SNIPE', '18', '116', 'Guard'),
        ('ZJTRCountry', 'A87DOG', '17', '112', 'Guard'),
    ],
    'min-m09': [
        ('ZJTRCountry', 'A87N', '19', '112', 'Guard'),
        ('ZJTRCountry', 'A87BLUE', '19', '114', 'Guard'),
        ('ZJTRCountry', 'A87YELLOW', '19', '116', 'Guard'),
        ('ZJTRCountry', 'A87ENGINEER', '18', '114', 'Guard'),
        ('ZJTRCountry', 'A87SNIPE', '18', '116', 'Guard'),
        ('ZJTRCountry', 'A87DOG', '17', '112', 'Guard'),
    ],
    # min-v03: 30 recruits -- 20 fill the miner cap and the 10 that cannot
    # convert stay on the A87MM's open top as the armed garrison whose firepower
    # this case measures. The enemy sample itself is a unit (below), so no
    # recruit may stand on its cell.
    'min-v03': [c for c in build_min_entrants(30)
                if (c[2], c[3]) != MIN_V03_TARGET_CELL],
    # min-b05: a small roster (6 recruits -> 6 miners) is enough to prove the
    # manager survives; the spare pair covers a dropped delivery the way the
    # M06a margin does. The A87ENGINEER is the repair crew (docs/81 3.4 Q3) and
    # waits on Guard at MIN_B05_ENGINEER_CELL, which is excluded from the crowd.
    'min-b05': [c for c in build_min_entrants(8)
                if (c[2], c[3]) != MIN_B05_ENGINEER_CELL]
               + [('ZJTRCountry', 'A87ENGINEER', MIN_B05_ENGINEER_CELL[0],
                   MIN_B05_ENGINEER_CELL[1], 'Guard')],
    # min-p01-*: the 0.8.27 form round-trip fixtures (docs/28 section 8.5 P01,
    # N in {1, 10, 20}). MinBatch=N boards and converts exactly N miners, then
    # the harness triggers the deploy with UnitClass::TryToDeploy (user decision
    # docs/81 section 3.4 Q1) and passively logs every vehicle<->building
    # transition; the count must stay N across deploy and the engine's own
    # no-ore undeploy. Two spare recruits cover a failed delivery without
    # exceeding the batch target (the m06a margin pattern).
    'min-p01-1': build_min_entrants(3),
    'min-p01-10': build_min_entrants(12),
    'min-p01-20': build_min_entrants(22),
    # ---- 0.8.28 new-unit fixtures (docs/update_a87_1010 rows 5-9) -------------
    # Every fixture sits on the same proven-clear strip as the mining cases
    # (map y=112, x>=13 inside the 100x100 diamond) so no terrain work is needed
    # and the geometry is a known quantity. Health is the map's 0..256 field, so
    # '128' is ~50% of the type's Strength -- the heal targets have to start
    # damaged or the aura has nothing to do.
    #
    # row 5: the broadcaster plus one damaged member of each listed type and one
    # damaged non-listed friendly (E1) as the negative control. All three heal
    # candidates are one cell from the broadcaster, well inside Range=4, and the
    # control sits two cells away so "it was simply out of range" cannot explain
    # a control that never heals.
    'a87-studio': [('ZJTRCountry', 'A87ENGINEER', '256', '16', '112', 'Guard')],
    'a87-deso-heal': [
        ('ZJTRCountry', 'A87DESO', '256', '16', '112', 'Guard'),
        ('ZJTRCountry', 'A87N', '128', '17', '112', 'Guard'),
        ('ZJTRCountry', 'A87BLUE', '128', '15', '112', 'Guard'),
        ('ZJTRCountry', 'E1', '128', '18', '112', 'Guard'),
    ],
    # row 6: the sniper and its victim. The victim is a Russian A87BLUE (400 HP)
    # rather than a 200-HP A87N so the 125-damage AWP cannot kill it outright --
    # A87.ConvertOnFire only fires while the victim is still alive, which is the
    # whole point of "convert after dealing damage". Four cells apart: inside the
    # AWP's Range=14 and outside the sniper's own vulnerability window, with the
    # victim's autonomous fire switched off below so the only shot in the scenario
    # is the sniper's.
    'a87-snipe-convert': [
        ('ZJTRCountry', 'A87SNIPE', '256', '14', '112', 'Guard'),
        ('Russians', 'A87BLUE', '256', '18', '112', 'Guard'),
        # Outside the sniper's 14-cell reach. The harness sends the real AWP
        # damage through ReceiveDamage separately from the blue card's shots.
        ('Russians', 'A87N', '256', '34', '112', 'Sleep'),
        ('Russians', 'A87PROTO', '256', '38', '112', 'Sleep'),
        ('ZJTRCountry', 'A87YELLOW', '256', '42', '112', 'Sleep'),
        ('Russians', 'E1', '256', '46', '112', 'Sleep'),
    ],
    # row 7: the spy and nothing else. The enemy barracks it has to infiltrate is
    # a structure (ADDITIONS_STRUCT) so that the case proves the unlock the way the
    # design does: walking into an enemy *infantry factory*.
    'a87-spy-unlock': [
        ('ZJTRCountry', 'A87SPY', '256', '14', '112', 'Guard'),
    ],
    # row 8: one neutral A87BLUE flanked symmetrically -- the immune A87IVAN four
    # cells west, a non-immune A87YELLOW four cells east. Equal distances mean the
    # neutral card's acquisition choice is decided by the immunity filter alone,
    # and the control proves the card really does pick and fight a target it is
    # allowed to pick. Both player-side units have their autonomous fire switched
    # off below so a returning shot cannot end the observation early.
    #
    # A second, non-immune A87YELLOW sits 16 cells east, well outside the neutral
    # card's Range=7, and is never acquired. It exists for the manual-fire half of
    # the immunity: the card's fire entry is only informative while its timer is
    # idle, and its timer is only idle once it has nothing left to shoot -- which is
    # after the near control dies. Probing the far control and the immune Ivan in the
    # same frame then compares one weapon at one instant, with only the target
    # differing (range is neutralised by the ignoreRange flag), instead of comparing
    # two readings that are both "still reloading" and therefore identical.
    # row 28: the card sits in the middle of the five protected types, with the control one
    # cell further out than any of them. If the card could attack any of the five, the
    # protection would have to be what stops it - every one of them is a closer, more
    # attractive target than the control.
    'a87-neutral-protect': [
        ('Neutral', 'A87BLUE', '256', '18', '112', 'Guard'),
        ('ZJTRCountry', 'A87ENGINEER', '256', '16', '112', 'Guard'),
        ('ZJTRCountry', 'A87SPY', '256', '17', '113', 'Guard'),
        ('ZJTRCountry', 'A87MINER', '256', '16', '114', 'Guard'),
        ('ZJTRCountry', 'A87YELLOW', '256', '22', '112', 'Guard'),
    ],
    'a87-ivan-immune': [
        ('ZJTRCountry', 'A87IVAN', '256', '14', '112', 'Guard'),
        ('Neutral', 'A87BLUE', '256', '18', '112', 'Guard'),
        ('ZJTRCountry', 'A87YELLOW', '256', '22', '112', 'Guard'),
        ('ZJTRCountry', 'A87YELLOW', '256', '34', '112', 'Guard'),
    ],
    # row 9: the Tanya plus one enemy vehicle and one enemy infantry. The harness
    # detonates the Tanya's own weapons on each with the Tanya as the killer, so
    # both the vehicle table and the infantry table of A87.SpawnOnKill are
    # exercised in one run.
    'a87-tany-convert': [
        ('ZJTRCountry', 'A87TANY', '256', '14', '112', 'Guard'),
        ('Russians', 'E1', '256', '18', '112', 'Guard'),
    ],
    'a87-neutral-building': [
        ('Neutral', 'A87N', '256', '14', '112', 'Guard'),
        ('Neutral', 'A87BLUE', '256', '15', '112', 'Guard'),
        ('Neutral', 'A87YELLOW', '256', '16', '112', 'Guard'),
        ('Russians', 'A87N', '256', '20', '116', 'Guard'),
        ('Russians', 'A87BLUE', '256', '21', '116', 'Guard'),
        ('Russians', 'A87YELLOW', '256', '22', '116', 'Guard'),
        ('Neutral', 'E1', '256', '17', '112', 'Guard'),
        # 0.8.35 P1-1 (the A8 statue's own firing test): every hostile the map already
        # owns inside our build aura is either A87-prefixed or Neutral-house, and the
        # engine's passive acquisition skips Neutral units, so nothing in the statue's
        # Range=5.5 is something it will shoot at. Two plain Russian GIs are parked 4 and
        # 2 cells from the authored A87BELIEF at (38,112) so the statue acquires them on
        # mission start -- no player action and no placement geometry involved. E1 has no
        # armor (the SA warhead applies full damage) and 100 HP, so time-to-kill
        # separates Damage=25 (4 shots, ~7 s at ROF=26) from the stock Vulcan2 50
        # (2 shots, ~3.5 s).
        ('Russians', 'E1', '256', '34', '112', 'Sleep'),
        ('Russians', 'E1', '256', '36', '110', 'Sleep'),
    ],
}


# case -> list of (unit type, fromX, fromY, toX, toY), applied to [Units] or [Infantry].
# Cell edits are proven to move a unit in game, so a case may place attacker or victim on
# any cell -- provided that cell is walkable for the unit (see the walkability note below).
RELOCATIONS = {
    # Archived geometry still has to generate a structurally valid map.  Park the Kirov on
    # a proven far south-east cell instead of the historical out-of-map sentinel (5,5).
    'fc-ground-range': [('ZEP', '106', '82', '126', '154')],
    # Second Fanchuan for the paired case: take the A87N infantry cell at (80,108).
    'fc-ground-pair': [('A87FC', '76', '168', '80', '108')],
    # FC02: bring one INIT onto the proven swap cell (82,94), freed by the deletion above.
    'fc-inf': [('INIT', '74', '102', '82', '94')],
    # FC04 v2: the map's own Kirov becomes the airborne victim, 2.0 iso cells east.
    'fc-air': [('ZEP', '106', '82', '86', '92')],
    # FC03 v3: bring the D-zone guard from (92,84) next to the occurrence-0 attacker, so
    # two Fanchuans split the ATESLA coil's zaps at (123,31).
    'fc-bldg': [('A87FC', '92', '84', '120', '34')],
    # FC05 v5: the manual force-attack target is a FRIENDLY VEHICLE, not infantry -- the
    # twice-attempted A87N relocation onto (82,94) never showed up on screen (and the same
    # cell's relocated INIT in fc-inf was never confirmed either), while VEHICLE relocations
    # are proven every run. Two D-zone guards flank the attacker so the screen geometry
    # identifies each tank: (83,93) is 1.0 iso cell NW (48 screen-px left, same row) and
    # (88,94) is 4.0 cells NE (48 px right, 72 px down). Force-attack the left one.
    'fc-friendly': [
        ('INIT', '74', '102', '93', '157'),
        ('INIT', '77', '99', '111', '143'),
        ('MTNK', '98', '90', '120', '150'),
        ('MTNK', '114', '74', '122', '150'),
        ('MTNK', '91', '157', '118', '152'),
        ('MTNK', '110', '144', '120', '154'),
        ('MTNK', '109', '169', '124', '152'),
        ('MTNK', '52', '52', '116', '150'),
        ('ZEP', '106', '82', '126', '150'),
        ('HORV', '117', '137', '122', '154'),
        ('MTNK', '67', '127', '118', '148'),
    ],
    # mv-script: the vanilla locomotion control. The Russian MTNK sample at (98,90) moves
    # to (88,88), 4.0 iso cells NE of the A87KC sample -- close enough for Hunt to acquire,
    # far enough that the two walk APART (KC toward the far INITs, MTNK toward the KC)
    # instead of brawling on their spawn cells, which would prove nothing about locomotion.
    'mv-script': [('MTNK', '98', '90', '88', '88')],
    # ---- FC07 bridge cases: clear the E zone of competing acquisition -------
    # A87FC ships Sight=8, so anything left inside that radius of the bridge anchor
    # (102,148)/(102,150) would be acquired instead of the intended layer partner.
    # The Russian MTNK at (110,144) is 8.9 cells out -- just outside Sight, but the
    # Fanchuan is a Hunt attacker that closes distance, so it is parked in the far
    # south-east corner for both bridge cases. The Kirov sample goes too: it is the
    # usual acquisition thief across every ground case.
    'fc-bridge-top-to-under': [('MTNK', '110', '144', '122', '150'),
                               ('ZEP', '106', '82', '126', '152')],
    'fc-bridge-under-to-top': [('MTNK', '110', '144', '122', '150'),
                               ('ZEP', '106', '82', '126', '152')],
    # ---- FC08 ramp cases: clear the plateau neighbourhood -------------------
    # The A87KUANG at (82,160) is the known-good target selected by the harness;
    # only unrelated enemy objects are moved out of the fixture.
    'fc-ramp-valid': [('MTNK', '91', '157', '116', '150'),
                      ('ZEP', '106', '82', '126', '154')],
    'fc-ramp-invalid': [('MTNK', '91', '157', '116', '150'),
                        ('ZEP', '106', '82', '126', '154')],
    # ---- KU07 save/load fixture ---------------------------------------------
    # Move a rank-0 Kuang onto the execution-tower cell (120,36) that the ku-save
    # case proved lethal, so it dies there and spawns its three neutral cards right
    # beside the (weakened) tower. The source must already sit inside the B-zone
    # matrix footprint (logical u=52..98, v>=28): map (120,36) maps to logical
    # (92,28), so pulling in an out-of-zone Kuang would raise the verifier's
    # "exactly seven isolated matrix units" count. (82,74) is the rank-0 KU_R1
    # matrix sample, so the move keeps the count and its tag binding intact.
    'ku-saveload': [('A87KUANG', '82', '74', '120', '36')],
    # ---- YZJ06 airship corridor (see the CASES comment) ---------------------
    # The three authored Russian MTNKs are re-laid as a tight short corridor ahead
    # of the airship, so it bombs on its own Hunt mission with no player command.
    # The enemy NAFLAK is appended beside the corridor (ADDITIONS_STRUCT): it must
    # sit inside its own acquisition radius (~5 cells, well under its Range=12) or
    # it never fires at all (2026-10-09 first round: zero hits from 11.3 cells).
    'yzj06': [
        ('MTNK', '58', '118', '62', '118'),
        ('MTNK', '62', '114', '64', '116'),
        ('MTNK', '66', '110', '66', '114'),
    ],
}


# case -> list of (unit type, cell X, cell Y) enemy records to append to [Units].
# Ground cells in the sample areas turned out to be mostly unwalkable, so appended ground
# units are silently dropped there while appended air units are not. Use this only to probe
# or to place a victim on a cell already known to hold a ground unit.
ADDITIONS = {
    'a87-admin-onbuild': [('Neutral', 'A87BASEM', '256', '30', '108', 'Sleep')],
    # row 28, vehicle half: A87MM and A87TY are UnitClass, so they belong in [Units]. The
    # first version of this fixture put all seven entries in [Infantry] and the two vehicles
    # simply never appeared; the verifier's "was never staged" check is what caught it.
    'a87-neutral-protect': [
        ('ZJTRCountry', 'A87MM', '256', '19', '114', 'Guard'),
        ('ZJTRCountry', 'A87TY', '256', '20', '112', 'Guard'),
    ],
    'a87-kuang': [
        ('Russians', 'MTNK', '256', str(24+rank*8), str(112+rank*8), 'Guard')
        for rank in range(3)
    ] + [('ZJTRCountry', 'A87KUANG', str(52+rank*8), '112') for rank in range(3)],
    # Anchor on the A87FC copies that are proven to fire: the D-zone guards at iso cells
    # (92,84), (95,81), (98,78). Each added MTNK sits 5..7 iso cells from all three, i.e.
    # inside Sight=10 and outside A87SwapBeam's MinimumRange=3, so a successful swap is the
    # one outcome the range window allows.
    'fc-ground-adjacent': [
        ('MTNK', '98', '85'),
        ('MTNK', '100', '88'),
        ('MTNK', '95', '88'),
        ('MTNK', '102', '84'),
        # Air control: a Kirov ignores ground passability, so if only the air addition shows
        # up in the log the appended records do spawn and the MTNK cells were simply
        # unwalkable (the D-zone Fanchuans sit in cliff-isolated pens).
        ('ZEP', '104', '80'),
    ],
    # Ring of ground candidates around the D-zone guards, 4..6 iso cells out (inside
    # Sight=10, outside MinimumRange=3). Every cell is a guess at walkable terrain.
    'fc-ground-sweep': [
        ('MTNK', '102', '78'), ('MTNK', '104', '80'), ('MTNK', '102', '82'),
        ('MTNK', '100', '84'), ('MTNK', '98', '84'), ('MTNK', '94', '78'),
        ('MTNK', '98', '72'), ('MTNK', '102', '74'), ('MTNK', '94', '82'),
        ('MTNK', '96', '74'), ('MTNK', '100', '72'),
    ],
    # ('<type>', 'ring', centreX, centreY, minDist, maxDist) expands to every whole cell in
    # that annulus, so a single run tests walkability across the whole ring at once.
    'fc-ground-annulus': [('MTNK', 'ring', '98', '78', '4', '6')],
    # Control for fc-ground-swap: an air unit proves whether the relocated Fanchuan actually
    # occupies (53,123), and the MTNK ring probes which cells around it accept ground units.
    'fc-ground-swap': [
        ('ZEP', '57', '121'),
        ('MTNK', '57', '123'), ('MTNK', '53', '117'), ('MTNK', '49', '123'),
        ('MTNK', '53', '129'), ('MTNK', '59', '127'),
    ],
    # Placement control for fc-ground-one: if the relocated Fanchuan really sits on (84,92)
    # it will acquire this Kirov; a silent run means it never spawned there.
    'fc-ground-one': [('ZEP', '88', '92')],
    # FC08: the water victim on the vertical channel, 2.0 iso cells east of the attacker.
    'fc-water': [('HORV', '50', '60')],
    # Stage-2 layering pair: a ZJTR-owned vanilla MTNK on the proven cell (83,93), 1.0 iso
    # cell from the A87KC sample at (84,92). Same owner means the manual-command test can
    # select and order both; the KC-vs-MTNK sprites are visually distinct.
    'mv-manual': [('ZJTRCountry', 'MTNK', '83', '93')],
    # FC05 human-assisted: the force-attack target is an ADDED ZJTR MTNK on the proven
    # cell (83,95), freed by the deletions above (1.0 iso cell SW of the attacker at
    # (84,92)). The two RELOCATED guards from the v5 design never spawned on screen, so
    # the additions channel (proven to spawn on proven cells) is used instead.
    'fc-friendly': [('ZJTRCountry', 'MTNK', '83', '95')],
    'x-wx-kuang': [('Russians', 'A87KUANG', '58', '118')],
    'x-yzj-ty': [('Russians', 'A87TY', '58', '118')],
    # Full form (owner, type, health, x, y, mission) is reserved for deterministic
    # harness fixtures whose owner/health are part of the test assertion.
    'wx-same-owner': [('ZJTRCountry', 'MTNK', '32', '74', '102', 'Guard')],
    # min-m03: the mobile mining factory as a map-placed UNIT so it stays a
    # vehicle until the harness deploys it through UnitClass::TryToDeploy. A
    # map-placed A87MMM would auto-undeploy instead (docs/75 batch-A finding).
    'min-m03': [('ZJTRCountry', 'A87MM', '20', '112')],
    # 0.8.24 (t-014): the batch fixtures also start as the map-placed A87MM
    # VEHICLE, not the A87MMM building. The only proven boarding path in this
    # DevBuild is the vehicle cargo path (min-m03/min-convert-building): ordering
    # Mission::Enter into the deployed A87MMM never completed -- every batch run
    # left occupants=0 with the entrants idling at the door. Starting as the
    # vehicle lets the same real Enter chain used by min-m03 fill the roster.
    # min-m06b keeps two far-apart anchors for independent rosters.
    'min-v04': [('ZJTRCountry', 'A87MM', '20', '112')],
    # min-m07 (0.8.53): no ore either, so the factory stays the packed vehicle and every
    # boarding happens through the cargo container - the one Enter path this harness owns.
    'min-m07': [('ZJTRCountry', 'A87MM', '20', '112')],
    'min-m06a': [('ZJTRCountry', 'A87MM', '20', '112')],
    'min-m06b': [('ZJTRCountry', 'A87MM', '20', '112'),
                 ('ZJTRCountry', 'A87MM', '44', '112')],
    # min-v05: the same no-ore packed A87MM vehicle as the other batch fixtures.
    'min-v05': [('ZJTRCountry', 'A87MM', '20', '112')],
    # min-v06: the same no-ore packed A87MM; the harness moves it along y=112.
    'min-v06': [('ZJTRCountry', 'A87MM', '20', '112')],
    # min-m08: the packed vehicle (no ore on this map, so it stays a truck) - the exact
    # object player clicked on.
    'min-m08': [('ZJTRCountry', 'A87MM', '20', '112')],
    'min-m09': [('ZJTRCountry', 'A87MM', '20', '112')],
    # min-v03: the packed A87MM plus the enemy sample its garrison should fire
    # at. MTNK (Grizzly, 300 HP / heavy armour) is heavy enough to survive the
    # first volleys so the health drop is observable instead of instantaneous,
    # and it stands on Guard with every autonomous-fire switch off (below) so
    # the only damage in the whole scenario comes from the garrison.
    'min-v03': [('ZJTRCountry', 'A87MM', '20', '112'),
                ('Russians', 'MTNK', '256', MIN_V03_TARGET_CELL[0],
                 MIN_V03_TARGET_CELL[1], 'Guard')],
    # min-b05: the packed A87MM, later driven onto ore with a legal Move so the
    # engine itself deploys it into the A87MMM this case damages and repairs.
    'min-b05': [('ZJTRCountry', 'A87MM', '20', '112')],
    # min-p01-*: the same no-ore packed A87MM; TryToDeploy deploys it in place
    # and the engine's own no-ore logic undeploys it back.
    'min-p01-1': [('ZJTRCountry', 'A87MM', '20', '112')],
    'min-p01-10': [('ZJTRCountry', 'A87MM', '20', '112')],
    'min-p01-20': [('ZJTRCountry', 'A87MM', '20', '112')],
    # 0.8.28 row 9: the enemy vehicle the Tanya's sapper kills. It stands on the
    # proven strip two cells east of her, on Guard with every autonomous-fire
    # switch off (EXTRA_OVERRIDES) so the only damage in the scenario is the
    # detonation the fixture issues.
    'a87-tany-convert': [
        ('Russians', 'MTNK', '256', '16', '112', 'Guard'),
    ],
    'a87-neutral-building': [('ZJTRCountry', 'A87MM', '32', '112')],
    # 0.8.40: the attackers that take the silo down. Two cells east of its foundation, on
    # the same flat corridor floor, so they engage without having to drive anywhere - the
    # case is about what happens after the loss, not about whether a tank can find a target.
    # The silo itself is set to 1 HP in STRUCTURE_HEALTH_EDITS so a single hit settles it.
    'a87-sw-rebuild': [
        ('Russians', 'MTNK', '256', '37', '109', 'Guard'),
        ('Russians', 'MTNK', '256', '37', '111', 'Guard'),
        ('Russians', 'MTNK', '256', '39', '109', 'Guard'),
        ('Russians', 'MTNK', '256', '39', '111', 'Guard'),
    ],
}

# Recreate the F-zone 20-unit grid as enemy special victims.  The first two authored
# samples are intentionally not recreated, so exactly twenty victims participate.
ADDITIONS['x-pressure'] = [
    ('Russians', unit_type, x, y)
    for unit_type, x, y in F_STRESS_UNITS[2:]
]

# case -> list of (owner, building type, health, map X, map Y) records appended to
# [Structures].  These are case-local runtime fixtures, never shipped rules.
ADDITIONS_STRUCT = {
    # 0.8.38: the building the card is force-locked onto. It carries no weapon and every
    # A87 building takes zero damage from a neutral card (0.8.29), which is exactly the
    # dead lock the user reported.
    'a87-neutral-hostility': [('ZJTRCountry', 'A87POWER', '256', '34', '110')],
    # The exemption control: the red-dot signal device is the one A87 building the pulse
    # must not clear a lock on, because pulling cards onto itself is its whole purpose.
    'a87-neutral-lure': [('ZJTRCountry', 'A87DOT', '256', '26', '110')],
    'a87-studio': [('ZJTRCountry', 'A87CARTOON', '256', '26', '110')],
    # Same tower cell as the admin-filter case, which is known to be buildable here.
    'a87-admin-onbuild': [('ZJTRCountry', 'A87ADMIN', '256', '26', '110')],

    # 0.8.40: the silo whose loss has to free its build slot. On the corridor floor that
    # A87POWER already proved buildable two cells either side of it, so the 3x3 foundation
    # has flat default grass all round (verified with tools/a87_isomap.py). Placed at 1 HP
    # so one hit settles it: STRUCTURE_HEALTH_EDITS only rewrites records the base map
    # already carries, and this building arrives with the case.
    'a87-sw-rebuild': [('ZJTRCountry', 'A87REDBOMB', '1', '34', '110')],

    # 0.8.37 (docs/sync-update section 4) repurposed in 0.8.40 (item 25): the A8 admin no
    # longer mind-controls anything, so this fixture is now the negative test for that. The
    # tower sits between a neutral A87 broadcaster and an enemy vanilla rifleman; the
    # harness orders an attack on each in turn and every owner has to come back unchanged.
    'a87-admin-filter': [('ZJTRCountry', 'A87ADMIN', '256', '26', '110')],
    'a87-kuang': [('Russians', 'NAPOWR', '256', str(30+rank*8), str(112+rank*8))
                  for rank in range(3)],
    'e-group': [('ZJTRCountry', 'A87BELIEF', '256', '42', '82')],
    'kc-group': [('ZJTRCountry', 'A87BELIEF', '256', '34', '90')],
    'card-group': [('ZJTRCountry', 'A87BELIEF', '256', '42', '98')],
    'x-coexist': [
        ('ZJTRCountry', 'A87MMM', '256', '20', '112'),
        ('ZJTRCountry', 'A87BELIEF', '256', '32', '108'),
    ],
    # YZJ06: the single enemy anti-air unit on the airship corridor. NAFLAK
    # (Soviet Flak Cannon) carries Primary=FlakWeapon (Damage=40/ROF=20/Range=12)
    # whose FlakWH warhead is 100% versus medium armour. Measured acquisition is
    # much shorter than Range=12 (roughly Sight=5), so the cannon sits *inside*
    # the corridor at (63,115): every bomb target is within 3.2 cells of it, so
    # the airship is shot at for the whole bomb run.
    'yzj06': [('Russians', 'NAFLAK', '256', '63', '115')],
    # A real CABHUT at the translated official bridgegap repair-hut position.
    # The complete span has two terrain heads and a continuous overlay deck.
    'e-bridge-repair': [('Neutral', 'CABHUT', '256', '104', '147')],
    # 0.8.23 mining harness: a ZJTR-owned A87MMM on the cell the x-coexist case
    # already proved buildable (20,112). The harness only issues the enter order.
    'min-convert-building': [('ZJTRCountry', 'A87MMM', '256', '20', '112')],
    # min-v04 / min-m06a / min-m06b: their factories are map-placed A87MM
    # VEHICLES in the ADDITIONS (unit) list above (t-014), not buildings here.
    # 0.8.26 min-m05: an extra A87 Power Plant inside the ore field south-east of
    # the ConYard. It is a pre-placed pre-requisite (not the tested object): a
    # structure may only be placed on the build border around an existing building,
    # so this extends that border right into the ore, giving the player a single-step
    # spot where a placed A87MMM stays a building (nearby ore -> deployed form).
    'min-m05': [('ZJTRCountry', 'A87POWER', '256', '14', '104')],
    # 0.8.28 row 7: the enemy infantry factory the A87 spy has to infiltrate.
    # NAHAND (Soviet Barracks) is a stock structure with Factory=InfantryType, so
    # it is exactly the building A87.SpyUnlock reacts to; it sits six cells east of
    # the spy on the same proven strip, on ground the diamond accepts for its
    # footprint as well.
    'a87-spy-unlock': [('Russians', 'NAHAND', '256', '20', '112')],
    'a87-neutral-building': [
        ('ZJTRCountry', 'A87MMM', '256', '20', '112'),
        ('ZJTRCountry', 'NAPOWR', '256', '26', '112'),
        ('ZJTRCountry', 'A87BELIEF', '256', '38', '112'),
        ('ZJTRCountry', 'A87SHIP', '256', '50', '60'),
    ],
}

# 0.8.19: which disarm hypothesis a generated map tests. The default (no entry)
# is "attack" on the C++ side, so only the two control runs are listed here.
# 'observe' = plant and issue no engineer order at all, covering the whole
# detonation countdown; 'probe' = plant, no order, but the engine's own
# BombSight/WhatAction/visibility answers are logged at every snapshot.
TEST_MODES = {
    'e-disarm': 'attack',
}

TEST_EXPECTATIONS = {
    'a87-admin-filter': 'A87ADMIN01:orderless-and-ordered-attacks-both-stay-inert',
    'a87-neutral-hostility': 'A87NEUTRALHOSTILITY01:card-drops-illegal-a87-building-lock',
    'a87-neutral-lure': 'A87NEUTRALLURE01:signal-device-claim-survives-the-pulse',
    'a87-own-hunts-card': 'A87OWNHUNT01:own-unit-acquires-neutral-card-without-orders',

    'a87-admin-onbuild': 'A87ADMINONBUILD01:placed-tower-converts-every-neutral-card-in-range',
    'a87-sw-rebuild': 'A87SWREBUILD01:destroyed-superweapon-building-frees-its-build-slot',
    'a87-ai-house': 'A87AIHOUSE01:every-role-list-answers-for-the-a87-house',
    'a87-neutral-protect': 'A87NEUTRALPROTECT01:neutral-cards-leave-the-five-utility-types-alone',

    'p-no-libr': 'P01:no-library-units-locked',
    'p-with-libr': 'P02:library-units-unlocked',
    'e-capture': 'E01:capture-repair-command',
    'e-repair': 'E02:repair-friendly-building',
    'e-bridge-repair': 'E03:engineer-repairs-damaged-bridge',
    'e-disarm': 'E04:engineer-defuses-planted-bomb',
    # 0.8.20: control for the observe-mode fatal. It asks a different question
    # from E04 and must never be read as a disarm result.
    'ivan-plant': 'CTRL:normal-ivan-bomb-plant-and-detonate',
    # 0.8.21: the single-variable control for the e-disarm fatal. Never a
    # disarm result -- it isolates whether BombSight visibility is the trigger.
    'ivan-plant-detector': 'CTRL:ivan-bomb-with-engineer-out-of-bombsight',
    # 0.8.21: the other half of that pair -- same bomb, engineer adjacent, and
    # provably no A87 order. Never a disarm result.
    'ivan-plant-adjacent': 'CTRL:ivan-bomb-with-engineer-in-bombsight',
    'e-group': 'E03:engineer-member-value-1',
    'kc-ground': 'KC01:ground-gatling',
    'kc-air': 'KC02:anti-air-gatling',
    'kc-cycle': 'KC03:gatling-stage-cycle',
    'kc-group': 'KC04:member-value-3',
    'ku-save': 'KU07:save-load-no-duplicate',
    'ku-saveload': 'KU07:save-load-no-duplicate',
    'card-neutral': 'C04-C05:neutral-hunt-uncontrollable',
    'card-group': 'C03-WX09:cards-member-value-1',
    'wx-infantry': 'WX06:infantry-no-spawn',
    'wx-same-owner': 'WX07:same-owner-no-spawn',
    'wx-multi': 'WX08:one-area-hit-spawns-per-victim',
    'wx-rookie': 'WX09:rookie-kill-one-blue',
    'wx-veteran': 'WX10:veteran-kill-one-yellow',
    'wx-elite': 'WX11:elite-kill-one-yellow-two-blue',
    'yzj-infantry': 'YZJ03:infantry-no-spawn',
    'yzj-multi': 'YZJ04:multi-victim-ten-each',
    'x-wx-kuang': 'X01:wanxiang-plus-kuang-both-once',
    'x-yzj-ty': 'X02-X03:18-blue-2-yellow-no-recursion',
    'x-pressure': 'X04-X05:twenty-victim-pressure-save-load',
    'x-coexist': 'X06:mining-statue-coexistence',
    'yzj06': 'YZJ06:kirov-flight-bomb-death',
    'fc-bridge-top-to-under': 'FC07:bridge-top-to-under',
    'fc-bridge-under-to-top': 'FC07:bridge-under-to-top',
    'fc-ramp-valid': 'FC08:ramp-valid-swap',
    'fc-ramp-invalid': 'FC08:ramp-invalid-rejected',
    'inputdiag': 'InputDiag:single-2Hz-stream',
    # Legacy case name stages a building which may pack up before the order.
    # The verifier checks the actual logged form; this is not a B01/M05 verdict.
    'min-convert-building': 'MIN-CONVERT:actual-form-enter-managed-node-only',
    # MIN-M03 needs the real deploy + a harvest delivery, not just the 0->1 node.
    'min-m03': 'MIN-M03:deploy-form-harvest-and-income',
    'min-v04': 'MIN-V04:20-miners-15-garrison-36th-rejected',
    'min-m07': 'MIN-M07:blue-and-yellow-cards-convert-to-graded-miners',
    'min-m06a': 'MIN-M06a:dead-node-still-caps-20-regen',
    'min-m06b': 'MIN-M06b:two-factories-independent-rosters',
    'min-m05': 'MIN-M05:player-built-factory-0-miners-then-conversion-income',
    'min-v05': 'MIN-V05:only-convertible-a87n-converts-others-garrison-or-rejected',
    'min-v06': 'MIN-V06:move-order-mid-conversion-completes-once-no-dup-no-swallow',
    'min-m08': 'MIN-M08:click-path-querycanenter-per-type-for-the-mining-truck',
    'min-m09': 'MIN-M09:click-path-querycanenter-per-type-against-the-deployed-form',
    'min-v03': 'MIN-V03:surplus-garrison-occupies-open-top-and-fires',
    'min-b05': 'MIN-B05:damaged-then-repaired-in-blackout-keeps-manager-and-mining',
    'min-p01-1': 'MIN-P01:1-miner-roster-survives-deploy-undeploy-roundtrip',
    'min-p01-10': 'MIN-P01:10-miner-roster-survives-deploy-undeploy-roundtrip',
    'min-p01-20': 'MIN-P01:20-miner-roster-survives-deploy-undeploy-roundtrip',
    'a87-studio': 'A87:studio-crate-pickup-and-expiry',
    'a87-deso-heal': 'A87-1010-R5:deployed-broadcaster-heals-listed-a87-only',
    'a87-snipe-convert': 'A87-1010-R6:sniper-promotes-and-keeps-a87-infantry-alive',
    'a87-spy-unlock': 'A87-1010-R7:barracks-infiltration-unlocks-blue-and-yellow',
    'a87-ivan-immune': 'A87-1010-R8:neutral-a87-never-attacks-the-immune-ivan',
    'a87-tany-convert': 'A87-1010-R9:tanya-kills-become-friendly-cards-per-rank',
    'a87-neutral-building': 'A87:neutral-recruits-and-cards-do-no-building-damage',
    'a87-kuang': 'A87:kuang-rank-kill-cards-and-one-three-five-death-cards',
}

# case -> extra [A87.TestCase] keys. The batch/damage schedule lives on the map so
# the C++ harness stays generic; MinBatch=0 (absent) keeps every other case on the
# single-order path.
TEST_EXTRA_KEYS = {
    # 0.8.37: the admin filter needs the new-unit observer so the verifier can
    # read the card's and the rifleman's owners back after the orders.
    'a87-admin-filter': [('NewUnits', '1')],
    'a87-neutral-hostility': [('NewUnits', '1')],
    'a87-neutral-lure': [('NewUnits', '1')],
    'a87-studio': [('NewUnits', '1'), ('MinFinal', '1800')],
    'a87-own-hunts-card': [('NewUnits', '1')],

    # SuperWeaponTrack is the read-only power table; this fixture also carries a power
    # source (the admin), so the house's powerOut reads 100 higher here than on a map
    # without one.
    # 0.8.42: BuildabilityTrack rides along because this map already pre-places the whole
    # A87 base, so it is the one fixture where the depot's and the base car's build slot can
    # be read with every prerequisite standing - which is what tells "TechLevel hides it"
    # apart from "the prerequisite is missing".
    'a87-admin-onbuild': [('NewUnits', '1'), ('MinFinal', '600'),
                          ('SuperWeaponTrack', 'yes'), ('BuildabilityTrack', 'yes')],

    # 0.8.42: the crash fixture. Nothing is staged and nothing is ordered - the map only
    # hands itself to the Russian house and takes player control away from the A87 one, so
    # the A87 house is the AI's. RoleListTrack then reads every rules role list back through
    # the engine's own lookup for every house: that lookup is what the AI base plan
    # dereferences without a null check, and an A87 house that cannot answer for a list is
    # player's crash. NewUnits is the map gate's requirement for every a87-* case; this case has
    # no harness branch of its own.
    'a87-ai-house': [('NewUnits', '1'), ('RoleListTrack', 'yes')],
    # 0.8.43: the card needs the full 30-second window to pick the control, shoot it and keep
    # deciding; the protected five have to be read at every phase in the meantime.
    'a87-neutral-protect': [('NewUnits', '1'), ('MinFinal', '1800')],

    # The silo dies early, so the default 1200-frame final is already well past the loss;
    # BuildabilityTrack is what makes every phase sample the build table, not just the end.
    'a87-sw-rebuild': [('NewUnits', '1'), ('BuildabilityTrack', 'yes'),
                      ('SuperWeaponTrack', 'yes')],
    'min-v04': [('MinBatch', '36')],
    # min-m07 (0.8.53): six orders over the mixed crowd (2 recruits + 2 blue + 2 yellow).
    # Without MinBatch the batch driver stays disarmed and the case would run with zero
    # Enter orders, which is exactly the empty-log FAIL this fixture first produced.
    'min-m07': [('MinBatch', '6'), ('MinFinal', '1200')],
    # 0.8.25: M06a/M06b board in the no-ore staging area, then drive to the ore
    # field with a legal move order (MinMoveX/Y for factory A, MinMoveBX/BY for
    # factory B) so the engine deploys the A87MMM and the slaves materialise.
    'min-m06a': [('MinBatch', '21'), ('MinDamage', '3'), ('MinDamageAfter', '20'),
                 ('MinMoveX', '26'), ('MinMoveY', '92')],
    'min-m06b': [('MinBatch', '20'), ('MinBatchB', '6'),
                 ('MinMoveX', '26'), ('MinMoveY', '92'),
                 ('MinMoveBX', '50'), ('MinMoveBY', '92')],
    # 0.8.26: MinM05 arms the player-build watcher. The harness then issues no
    # order; it waits for the player's factory to appear, asserts its roster is
    # empty at birth and reads the engine's conversion/income evidence.
    'min-m05': [('MinM05', '1')],
    # 0.8.27: MinV05 arms the permission fixture. MinFinal caps the final snapshot
    # at 1800 frames (~2 min) -- the four entrant orders land at frame 90 and the
    # A87N boards and converts well inside that window, so there is no reason to
    # wait out the 4800-frame default.
    'min-v05': [('MinV05', '1'), ('MinFinal', '1800')],
    # 0.8.27: MinV06 arms the conversion-disturbance fixture; MinFinal caps the
    # run at 1800 frames -- the chase, boarding and conversion all land inside it.
    'min-v06': [('MinV06', '1'), ('MinFinal', '1800')],
    # min-m08: arm the read-only legality probe; both phases (frame 20 and 300) must be
    # inside the run, so the final snapshot waits for the second one.
    'min-m08': [('MinEnterProbe', '1'), ('MinFinal', '500')],
    'min-m09': [('MinEnterProbe', '1'), ('MinFinal', '900')],
    # 0.8.27: MinV03 arms the garrison-firepower watcher. The batch delivery
    # starts at frame 400, so 30 recruits (one per 15 frames, at most 4 in
    # flight) complete their roster well before frame 1500 and the health watch
    # still gets 1500 frames of slack inside MinFinal=3000.
    'min-v03': [('MinBatch', '30'), ('MinV03', '1'), ('MinFinal', '4200')],
    # 0.8.27: MinB05 arms the damage/repair watcher. MinBatch=6 boards six miners,
    # then MinMoveX/Y drives the packed factory onto the ore field where the
    # engine deploys it. MinFinal=5400 leaves room for the walk, the deploy, the
    # damage, the engineer's walk, the repair and a harvest cycle afterwards.
    'min-b05': [('MinBatch', '6'), ('MinB05', '1'), ('MinMoveX', '26'),
                ('MinMoveY', '92'), ('MinFinal', '5400')],
    # 0.8.27: MinP01 arms the deploy + form-watch fixture. The final frame is
    # capped at 3000: batch delivery starts at frame 400 (one entrant per 15
    # frames), so even N=20 completes its roster near frame 1000 and the deploy/
    # undeploy round trip has 2000 frames of slack.
    'min-p01-1': [('MinBatch', '1'), ('MinP01', '1'), ('MinFinal', '3000')],
    'min-p01-10': [('MinBatch', '10'), ('MinP01', '1'), ('MinFinal', '3000')],
    'min-p01-20': [('MinBatch', '20'), ('MinP01', '1'), ('MinFinal', '3000')],
    # 0.8.28: NewUnits arms the shared new-unit watcher; which sub-fixture runs is
    # decided by the case id in the C++ harness. NewUnitsSample is the sampling
    # period in frames (the ivan-immune case samples faster because the neutral
    # card's acquisition is what has to be caught in the act). MinFinal caps each
    # run well below the 4800-frame mining default.
    #
    # row 5: the deploy order lands at frame 90 and the aura ticks once per
    # Interval=15 frames, so 1800 frames is ~120 heals -- far more than the ten
    # the damaged targets need to reach full health.
    'a87-deso-heal': [('NewUnits', '1'), ('NewUnitsSample', '120'), ('MinFinal', '1800')],
    # Four shots at ROF=150 fit before the lab's distant battles can reach the pair.
    'a87-snipe-convert': [('NewUnits', '1'), ('NewUnitsSample', '60'), ('MinFinal', '650')],
    # row 7: the spy has to walk six cells and then be processed by the building,
    # and the post reading is taken on the first frame the engine reports the type
    # buildable, so the window is wider.
    'a87-spy-unlock': [('NewUnits', '1'), ('NewUnitsSample', '120'), ('MinFinal', '2400')],
    # row 8: no order at all -- the whole run is one acquisition race, so sampling
    # is densest here.
    'a87-ivan-immune': [('NewUnits', '1'), ('NewUnitsSample', '60'), ('MinFinal', '1800')],
    # row 9: the two detonations are issued at frame 90 and the spawned cards appear
    # immediately, so the default 1200-frame window is already generous.
    'a87-tany-convert': [('NewUnits', '1'), ('NewUnitsSample', '120'), ('MinFinal', '1200')],
    'a87-neutral-building': [('NewUnits', '1'), ('MinFinal', '600')],
    'a87-kuang': [('NewUnits', '1'), ('MinFinal', '600')],
}


# case -> [A87.Debug] section lines. This reserved section is read by the A87
# extension while the scenario loads; the FC06 harness behind it exists only in
# DevBuild (docs/44 stage C), so a map without the section never arms anything
# and shipped games ignore the keys entirely.
DEBUG_SECTIONS = {
    # 0.8.38 (docs/sync-update 7.5 item 21): the mutual-hostility pulse. The harness
    # manufactures the precondition in lock mode - a neutral card force-locked onto an
    # A87 building it can never damage - and then only reads targets back, so "the pulse
    # cleared it" cannot pass vacuously the way waiting for the engine to produce the bad
    # lock did. Lure mode is the exemption control: the same lock on the red-dot signal
    # device must survive, because pulling cards onto itself is that building's purpose.
    # Wait=200 frames is ~2.7 pulse intervals at the shipped Interval=75.
    'a87-neutral-hostility': [
        '[A87.Debug]',
        'HostilityHarness=yes',
        'HostilityMode=lock',
        'HostilityCardType=A87BLUE',
        'HostilityCardX=32',
        'HostilityCardY=110',
        # No own unit is staged on purpose: a rifleman in reach would trade shots with the
        # card and the card could die before the harness reads the correction back.
        'HostilityHunterType=none',
        'HostilityBuildingType=A87POWER',
        'HostilityBuildingX=34',
        'HostilityBuildingY=110',
        'HostilityCellTolerance=3',
        'HostilityDelay=40',
        'HostilityWait=200',
    ],
    'a87-neutral-lure': [
        '[A87.Debug]',
        'HostilityHarness=yes',
        'HostilityMode=lure',
        'HostilityCardType=A87BLUE',
        'HostilityCardX=30',
        'HostilityCardY=110',
        'HostilityBuildingType=A87DOT',
        'HostilityBuildingX=26',
        'HostilityBuildingY=110',
        'HostilityCellTolerance=3',
        'HostilityDelay=40',
        'HostilityWait=200',
    ],
    # Acquire mode again, but the hunter is the A8 admin and there is a decoy on the
    # other side. The engine happily hands that tower a vanilla rifleman it can never
    # subvert, so this run is only closed by the tower ending up holding the neutral
    # card - and the card's owner flipping to ours, which is what dropping the
    # impossible lock has to buy in play for player's item 4 to be worth anything.

    # 0.8.37 admin mind-control filter, repurposed in 0.8.40 to prove the control is gone.
    # The harness samples the tower's own target while nobody has ordered anything, then
    # issues the engine's own Mission::Attack against each candidate in turn and reads the
    # owners back - both must stay exactly as they were.
    'a87-admin-filter': [
        '[A87.Debug]',
        'AdminFilterHarness=yes',
        'AdminFilterTowerType=A87ADMIN',
        'AdminFilterFriendType=A87DESO',
        'AdminFilterEnemyType=E1',
        'AdminFilterDelay=40',
    ],
    'fc06-limbo': [
        '[A87.Debug]',
        'Fc06Harness=yes',
        'Fc06Mode=limbo',
        'Fc06SourceType=A87FC',
        'Fc06TargetType=INIT',
        'Fc06Rounds=10',
    ],
    # transport borrows the pointer of the first live MTNK for the target's
    # Transporter field (one was kept alive on purpose by the deletion list).
    'fc06-transport': [
        '[A87.Debug]',
        'Fc06Harness=yes',
        'Fc06Mode=transport',
        'Fc06SourceType=A87FC',
        'Fc06TargetType=INIT',
        'Fc06TransportType=MTNK',
        'Fc06Rounds=10',
    ],
    'fc06-kill': [
        '[A87.Debug]',
        'Fc06Harness=yes',
        'Fc06Mode=kill',
        'Fc06SourceType=A87FC',
        'Fc06TargetType=INIT',
        'Fc06Rounds=10',
    ],
    # InputDiag arms the 500ms mouse-state sampler (0.8.9 revised). It is the only
    # section any map in this family carries for input work, so "a normal map
    # produces no inputdiag line" stays a meaningful check. Release builds contain
    # no inputdiag string at all, so the section is inert there.
    'inputdiag': [
        '[A87.Debug]',
        'InputDiag=yes',
    ],
}


def to_map_coords(u, v, width=100):
    return u + v, width - u + v


# case -> home-waypoint cell. The lab's own home waypoint 98 sits at (40,92), an
# empty stretch of grass; MIN-M05 is a player-build case, so its opening camera
# must frame the pre-placed A87 base (ConYard (12,100) area) and the ore field
# beside it. The waypoint value packs a cell as (x + y*1000), exactly as the
# shipped .map files store it (e.g. 92040 -> (40,92)).
HOME_WAYPOINT_OVERRIDES = {
    'min-m05': (16, 98),
}


def set_home_waypoint(lines, cell):
    """Rewrite the [Waypoints] 98=<x+y*1000> line so the opening camera frames the base."""
    value = str(cell[0] + cell[1] * 1000)
    in_waypoints = False
    found = False
    out = []
    for line in lines:
        section = re.match(r'^\[([^]]+)\]$', line.strip())
        if section:
            in_waypoints = section.group(1).lower() == 'waypoints'
        elif in_waypoints and re.match(r'^98\s*=', line):
            line = f'98={value}'
            found = True
        out.append(line)
    if not found:
        raise RuntimeError('the source map has no [Waypoints] 98= home cell to override')
    return out


def set_map_house(lines, section, key, value):
    """Rewrite one key inside a map's house/[Basic] section."""
    header = f'[{section}]'
    try:
        start = lines.index(header)
    except ValueError as exc:
        raise RuntimeError(f'the source map has no {header} section to edit') from exc
    end = start + 1
    while end < len(lines) and not re.match(r'^\[[^]]+\]$', lines[end].strip()):
        end += 1
    for index in range(start + 1, end):
        if re.match(rf'^{re.escape(key)}\s*=', lines[index]):
            out = list(lines)
            out[index] = f'{key}={value}'
            return out
    raise RuntimeError(f'the source map has no {key}= in {header} to override')


def main():
    valid_cases = set(CASES) | PASSIVE_CASES
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('case', choices=sorted(valid_cases))
    parser.add_argument('--disarm-mode', choices=('observe', 'probe', 'attack'))
    args = parser.parse_args()
    case = args.case
    if args.disarm_mode and case != 'e-disarm':
        parser.error('--disarm-mode requires e-disarm')
    if case in CASES:
        unit_type, veterancy, occurrence, u, v = CASES[case]
        x, y = to_map_coords(u, v)
    else:
        unit_type = veterancy = None
        occurrence = u = v = x = y = None

    with open(SOURCE, 'r', encoding='utf-8-sig', errors='strict') as fp:
        lines = fp.read().splitlines()

    # 0.8.42: hand the map to the Russian house and take player control away from the A87
    # house, so HouseClass::UpdateAI - which returns immediately for a house a human
    # controls - actually runs the A87 base plan. That is the only difference from every
    # other fixture here, and it is the whole of player's crash.
    if case == 'a87-ai-house':
        lines = set_map_house(lines, 'Basic', 'Player', 'Russians')
        lines = set_map_house(lines, 'ZJTRCountry', 'PlayerControl', 'no')
        lines = set_map_house(lines, 'Russians', 'PlayerControl', 'yes')

    # FC07 (natural-overlay fixture): the bridge cases keep the source tile-280 footprint but must
    # add the overlay half of the engine's high-bridge representation (see the
    # FC07_BRIDGE_OVERLAY_* block above). docs/57 §3's LOBRDB low-bridge overlays
    # stay retired; only the WAE BRIDGE1 index/frame is stamped, and the derived
    # maps still keep the source IsoMapPack5 byte-for-byte.
    if case in ('fc-bridge-top-to-under', 'fc-bridge-under-to-top'):
        overlay_pack, overlay_data = build_fc07_bridge_overlay_lines()
        lines = replace_section(lines, 'OverlayPack', overlay_pack)
        lines = replace_section(lines, 'OverlayDataPack', overlay_data)
    if case == 'e-bridge-repair':
        terrain, overlay_pack, overlay_data = build_engineer_bridge_lines()
        lines = replace_section(lines, 'IsoMapPack5', terrain)
        lines = replace_section(lines, 'OverlayPack', overlay_pack)
        lines = replace_section(lines, 'OverlayDataPack', overlay_data)
    if case == 'fc-ramp-invalid':
        # The rejection case needs a genuinely non-standable landing cell; the
        # 0.8.16 fixture's tile 518 was standable, so build a real water cell.
        lines = replace_section(lines, 'IsoMapPack5', build_ramp_invalid_isomap_lines())
    if case in ORE_CASES:
        # Stamp real ore overlays so a miner has something to harvest. The lab
        # source OverlayPack is entirely empty, so a straight replace is safe.
        overlay_pack, overlay_data = build_min_ore_pack_lines(ORE_CASES[case])
        lines = replace_section(lines, 'OverlayPack', overlay_pack)
        lines = replace_section(lines, 'OverlayDataPack', overlay_data)
    if case in HOME_WAYPOINT_OVERRIDES:
        # MIN-M05 opens the camera on the base instead of the lab's empty default
        # home cell, so the player immediately sees the factory site and its ore.
        lines = set_home_waypoint(lines, HOME_WAYPOINT_OVERRIDES[case])

    in_units = False
    in_infantry = False
    in_structures = False
    match_index = 0
    changed = 0
    provoked = 0
    provokers = PROVOKERS.get(case, [])
    relocations = RELOCATIONS.get(case, [])
    relocated = 0
    deletions = DELETIONS.get(case, [])
    deleted = 0
    additions = ADDITIONS.get(case, [])
    additions_inf = ADDITIONS_INF.get(case, [])
    structure_deletions = STRUCTURE_DELETIONS.get(case, [])
    structures_deleted = 0
    structure_health_edits = STRUCTURE_HEALTH_EDITS.get(case, [])
    structures_edited = 0
    additions_struct = ADDITIONS_STRUCT.get(case, [])
    max_units_index = -1
    max_inf_index = -1
    max_structures_index = -1
    units_tail = None
    infantry_tail = None
    structures_tail = None
    output = []
    for line in lines:
        sec = re.match(r'^\[([^]]+)\]$', line.strip())
        if sec:
            name = sec.group(1).lower()
            in_units = name == 'units'
            in_infantry = name == 'infantry'
            in_structures = name == 'structures'
        if in_structures and '=' in line and not line.lstrip().startswith(';'):
            key, value = line.split('=', 1)
            rec = [item.strip() for item in value.split(',')]
            if key.strip().isdigit():
                max_structures_index = max(max_structures_index, int(key.strip()))
            if len(rec) >= 5 and any(
                    rec[1] == del_type and rec[3] == del_x and rec[4] == del_y
                    for del_type, del_x, del_y in structure_deletions):
                structures_deleted += 1
                continue
            if len(rec) >= 5:
                for edit_type, edit_x, edit_y, edit_health in structure_health_edits:
                    if rec[1] == edit_type and rec[3] == edit_x and rec[4] == edit_y:
                        rec[2] = edit_health
                        line = key + '=' + ','.join(rec)
                        structures_edited += 1
        if (in_units or in_infantry) and '=' in line and not line.lstrip().startswith(';'):
            key, value = line.split('=', 1)
            rec = [item.strip() for item in value.split(',')]
            if in_units and key.strip().isdigit():
                max_units_index = max(max_units_index, int(key.strip()))
            if in_infantry and key.strip().isdigit():
                max_inf_index = max(max_inf_index, int(key.strip()))
            if len(rec) >= 9 and any(
                    rec[1] == del_type and rec[3] == del_x and rec[4] == del_y
                    for del_type, del_x, del_y in deletions):
                deleted += 1
                continue
            if len(rec) >= 9:
                for move_type, from_x, from_y, to_x, to_y in relocations:
                    if rec[1] == move_type and rec[3] == from_x and rec[4] == from_y:
                        rec[3], rec[4] = to_x, to_y
                        line = key + '=' + ','.join(rec)
                        relocated += 1
                for prov_type, prov_x, prov_y, prov_mission in provokers:
                    if rec[1] == prov_type and rec[3] == prov_x and rec[4] == prov_y:
                        rec[6] = prov_mission
                        line = key + '=' + ','.join(rec)
                        provoked += 1

            # Runs last so the attacker edit wins when a case both moves and arms one unit.
            rank_index = 8 if in_units else 9
            if ((in_units or in_infantry) and unit_type is not None
                    and len(rec) > rank_index and rec[0] == 'ZJTRCountry'
                    and rec[1] == unit_type and rec[rank_index] == veterancy):
                if match_index == occurrence:
                    rec[3], rec[4] = str(x), str(y)
                    rec[6] = CASES_MISSION.get(case, 'Hunt')
                    rec[2] = CASES_HEALTH.get(case, rec[2])
                    line = key + '=' + ','.join(rec)
                    changed += 1
                match_index += 1
        output.append(line)
        if in_units and '=' in line:
            units_tail = len(output)
        if in_infantry and '=' in line:
            infantry_tail = len(output)
        if in_structures and '=' in line:
            structures_tail = len(output)

    if additions_inf:
        if infantry_tail is None:
            raise RuntimeError(f'{case}: no [Infantry] section to append to')
        extra = []
        for spec in additions_inf:
            if len(spec) == 3:
                owner, add_type, add_x, add_y, add_mission = (
                    'Russians', spec[0], spec[1], spec[2], 'Sleep')
                health = '64'
            elif len(spec) == 5:
                owner, add_type, add_x, add_y, add_mission = spec
                health = '256'
            elif len(spec) == 6:
                # (owner, type, health, x, y, mission): the fully specified form,
                # needed whenever the fixture depends on the unit starting damaged
                # (the 0.8.28 broadcaster's heal targets) rather than at full health.
                owner, add_type, health, add_x, add_y, add_mission = spec
            else:
                raise RuntimeError(f'{case}: bad infantry addition {spec!r}')
            max_inf_index += 1
            extra.append(
                f'{max_inf_index}={owner},{add_type},{health},{add_x},{add_y},2,'
                f'{add_mission},0,None,0,-1,0,1,1')
        output[infantry_tail:infantry_tail] = extra

    if additions:
        if units_tail is None:
            raise RuntimeError(f'{case}: no [Units] section to append to')
        extra = []
        expanded = []
        for spec in additions:
            if len(spec) == 6 and spec[1] == 'ring':
                _, _, cx, cy, min_d, max_d = spec
                cx, cy, min_d, max_d = int(cx), int(cy), int(min_d), int(max_d)
                for dx in range(-max_d, max_d + 1):
                    for dy in range(-max_d, max_d + 1):
                        dist2 = dx * dx + dy * dy
                        if min_d * min_d <= dist2 <= max_d * max_d:
                            expanded.append(
                                ('Russians', spec[0], '256', str(cx + dx), str(cy + dy), 'Guard'))
            elif len(spec) == 6:
                # (house, type, health, x, y, mission): fully specified fixture.
                expanded.append(spec)
            elif len(spec) == 4:
                # (house, type, x, y): spawn for an arbitrary owner (e.g. a ZJTR-owned
                # vanilla MTNK as the manual-move control in the mv-manual case).
                expanded.append((spec[0], spec[1], '256', spec[2], spec[3], 'Guard'))
            else:
                expanded.append(('Russians', spec[0], '256', spec[1], spec[2], 'Guard'))
        for owner, add_type, health, add_x, add_y, add_mission in expanded:
            max_units_index += 1
            extra.append(
                f'{max_units_index}={owner},{add_type},{health},{add_x},{add_y},0,'
                f'{add_mission},None,0,-1,0,-1,1,1')
        output[units_tail:units_tail] = extra

    if additions_struct:
        if structures_tail is None:
            raise RuntimeError(f'{case}: no [Structures] section to append to')
        extra = []
        for owner, add_type, health, add_x, add_y in additions_struct:
            max_structures_index += 1
            extra.append(
                f'{max_structures_index}={owner},{add_type},{health},{add_x},{add_y},'
                '0,None,0,0,1,0,0,None,None,None,0,0')
        output[structures_tail:structures_tail] = extra

    expected_changes = 0 if case in PASSIVE_CASES else 1
    if changed != expected_changes:
        raise RuntimeError(
            f'{case}: expected {expected_changes} attacker changes, got {changed}')
    if provokers and provoked != len(provokers):
        raise RuntimeError(f'{case}: expected {len(provokers)} provoker changes, got {provoked}')
    if relocations and relocated != len(relocations):
        raise RuntimeError(f'{case}: expected {len(relocations)} relocations, got {relocated}')
    if deletions and deleted != len(deletions):
        raise RuntimeError(f'{case}: expected {len(deletions)} deletions, got {deleted}')
    if structure_deletions and structures_deleted != len(structure_deletions):
        raise RuntimeError(
            f'{case}: expected {len(structure_deletions)} structure deletions, '
            f'got {structures_deleted}')
    if structure_health_edits and structures_edited != len(structure_health_edits):
        raise RuntimeError(
            f'{case}: expected {len(structure_health_edits)} structure health edits, '
            f'got {structures_edited}')

    # The shipped Fanchuan clones the Tesla Tank and does not ship CanPassiveAquire=no, so
    # Hunt alone already acquires targets. The explicit map override is still written for
    # every fc-*/mv-* case so acquisition never depends on what shipped rules happen to say
    # -- the engine never merges a map section into a TechnoType definition, so the case map
    # opts in through the reserved section the A87 extension reads while the scenario loads
    # (ext/a87/A87MapOverrides.cpp). Shipped rules stay untouched.
    mission = CASES_MISSION.get(case, 'Hunt')
    # 0.8.28: the new-unit fixtures ask for the section through EXTRA_OVERRIDES
    # alone (they carry no fc-/mv- attacker edit), so the condition also accepts any
    # case that declares one.
    if (case.startswith(('fc-', 'mv-')) or case in ('yzj06', 'e-disarm', 'min-v03')
            or case in EXTRA_OVERRIDES):
        overrides = ['[A87.TechnoOverrides]']
        if case.startswith(('fc-', 'mv-')):
            overrides.append('A87FC.CanPassiveAquire=yes')
        overrides.extend(EXTRA_OVERRIDES.get(case, []))
        output.extend(('', *overrides))

    debug = DEBUG_SECTIONS.get(case)
    if debug:
        output.extend(('', *debug))

    expectation = TEST_EXPECTATIONS.get(case)
    if expectation:
        section = ['[A87.TestCase]', f'Id={case}', f'Expected={expectation}']
        # 0.8.19: the disarm fixture reads Mode so one map case can run each of
        # the three hypotheses. Mode is written before Expected so the map text
        # stays readable; the C++ side defaults to "attack" when it is absent,
        # which keeps every previously generated map behaving as it did.
        mode = args.disarm_mode or TEST_MODES.get(case)
        if mode:
            section.insert(2, f'Mode={mode}')
        for key, value in TEST_EXTRA_KEYS.get(case, ()):
            section.append(f'{key}={value}')
        output.extend(('', *section))

    os.makedirs(OUT_DIR, exist_ok=True)
    out_path = os.path.join(OUT_DIR, f'A87_STAGEF_{case.upper().replace("-", "_")}.map')
    with open(out_path, 'w', encoding='utf-8', newline='\r\n') as fp:
        fp.write('\n'.join(output) + '\n')
    print(out_path)
    local_override = ' +A87.TechnoOverrides' if (case.startswith(('fc-', 'mv-'))
                                                 or case in ('yzj06', 'min-v03')
                                                 or case in EXTRA_OVERRIDES) else ''
    debug_note = ' +A87.Debug:Fc06Harness' if case in DEBUG_SECTIONS else ''
    if unit_type is None:
        print(f'passive case={case} expectation={expectation or "none"}')
    else:
        print(f'attacker={unit_type} rank={veterancy} mission={mission} logical=({u},{v}) map=({x},{y}){local_override}{debug_note}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
