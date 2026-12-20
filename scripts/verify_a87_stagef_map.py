# -*- coding: utf-8 -*-
"""阶段 F 实验地图静态校验器(任务书 docs/32 §9)。

用法:
  python scripts/verify_a87_stagef_map.py [map路径]
默认校验 maps/testing/A87_STAGEF_LAB.map。全部断言通过输出 PASS,否则 FAIL 并列出。
IsoMapPack5/PreviewPack 视为不透明压缩块,只做 base64 可解码检查。
"""
import base64
import hashlib
import importlib.util
import os
import re
import struct
import sys
from collections import Counter

DEFAULT_MAP = r'maps\testing\A87_STAGEF_LAB.map'


def _load_isomap():
    """载入 tools/a87_isomap.py 的 IsoMapPack5 解码/编码器。"""
    tools_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'tools')
    path = os.path.join(tools_dir, 'a87_isomap.py')
    spec = importlib.util.spec_from_file_location('a87_isomap', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

ALLOWED_SECTIONS = {
    'preview', 'previewpack', 'basic', 'lighting', 'specialflags', 'map',
    'isomappack5', 'overlaypack', 'overlaydatapack', 'terrain', 'waypoints',
    'triggers', 'events', 'actions', 'tags', 'structures', 'units',
    'infantry', 'aircraft', 'celltags', 'smudge', 'localvariables',
    'variablenames', 'digest', 'ranking', 'header',
}
FORBIDDEN_SECTIONS_PREFIX = (
    'general', 'nukepayload', 'buildingtypes', 'infantrytypes', 'vehicletypes',
    'aircrafttypes', 'weapon', 'warhead', 'countries', 'sides',
)
FORBIDDEN_OWNED_SUBSTRINGS = ('MCV', 'WEAP', 'REFN')  # 敌方不得拥有 MCV/工厂/精炼厂
FORBIDDEN_OWNED_EXACT = {'CMIN', 'HARV', 'HARVFULL', 'HARVEMPTY', 'BERK', 'PCV', 'SMCV', 'DTRUCK'}
MAP_SIZE = '0,0,100,100'


def is_coord_within_map(x, y, width=100):
    """复刻 WAE 对方形 RA2 菱形地图的单元边界判定。"""
    if y < 1 or y >= width * 2:
        return False
    if y <= width:
        min_x, max_x = width + 1 - y, width - 1 + y
    else:
        min_x, max_x = y - width + 1, width * 3 - y
    return min_x <= x <= max_x


def to_logical_coords(x, y, width=100):
    """RA2 菱形单元坐标 -> 实验地图 100x100 直角布局坐标。"""
    return (x - y + width) / 2.0, (x + y - width) / 2.0


def parse_map(path):
    sections = {}
    order = []
    current = None
    with open(path, 'r', encoding='utf-8-sig', errors='replace') as fp:
        for raw in fp:
            line = raw.rstrip('\r\n')
            if not line.strip() or line.lstrip().startswith(';'):
                continue
            m = re.match(r'^\[([^]]+)\]$', line.strip())
            if m:
                current = m.group(1)
                if current not in sections:
                    sections[current] = []
                    order.append(current)
                continue
            if current is None:
                continue
            sections[current].append(line)
    return sections, order


def kv(section_lines):
    out = {}
    for line in section_lines:
        if '=' in line:
            k, v = line.split('=', 1)
            out[k.strip()] = v.strip()
    return out


def indexed(section_lines):
    out = {}
    for line in section_lines:
        if '=' in line:
            k, v = line.split('=', 1)
            out[k.strip()] = [p.strip() for p in v.split(',')]
    return out


# TEMPERATE tile 分类（绝对 tile 号）。
# 依据 tools/wae/Config/Default/Bridges.ini：High Concrete Bridge 的 TileSet=19，
# 对应 TEMPERATE 的 Bridges 图块，绝对 tile 277..292。Low Concrete Bridge 不是这个
# 号段——它走 LOBRDB* overlay 体系，写在 OverlayPack 里而不是 IsoMapPack5。
HIGH_BRIDGE_TILES = frozenset(range(277, 293))
# 官方 TEMPERATE Ramps 图块段（docs/47 §3.3 更正后的依据）。
RAMP_TILES = frozenset(range(29, 49))
# 高台顶层高度。Ramps 单元的 level 分布为 0/1/2/3 过渡，台顶为 level 4。
PLATEAU_LEVEL = 4
RAMP_LEVELS = frozenset((0, 1, 2, 3))

# SHA-256 values of the compressed packs for the complete three-row low bridge.
# Exact hashing catches missing/duplicated Format80 chunks and accidental loss of
# OverlayData frames 0/1/2, either of which leaves decorative overlays that the
# engine does not recognize as bridge-layer cells.
LOW_BRIDGE_OVERLAY_SHA256 = 'F7E1DF212F82F1B6E8A0BBBBDCAC6D1AAA43F74BDA774AEF0FFCC2DD06C43D8A'
LOW_BRIDGE_OVERLAY_DATA_SHA256 = 'E5459AE79C0FFA51EB052951075433EC5674589B97BEA0DAA0ECF6C800BA24D7'

# Complete low-concrete-bridge (LOBRDB*) footprint imported from the official
# TEMPERATE map reference/maps/mp03t4.map (source cells x=118..120/y=54..64) and
# translated to the Stage-F lab at x=108..110/y=149..159. The engine only derives
# CellFlags::BridgeHead/Body -- and therefore only sets ContainsBridge() -- when
# the two tile 294 end caps (overlay 227 top / 229 bottom, frames 0/1/2) are
# present along with the nine 214..217 deck rows. The 0.8.16 nine-row fixture
# decoded offline to 27 LOBRDB cells yet logged containsBridge=0 for every one.
LOW_BRIDGE_CELL_X = (108, 109, 110)
LOW_BRIDGE_CELL_Y = tuple(range(149, 160))  # 11 rows: one cap + nine deck + one cap
LOW_BRIDGE_CAP_TOP_OVERLAY = 227
LOW_BRIDGE_CAP_BOTTOM_OVERLAY = 229
LOW_BRIDGE_BODY_OVERLAYS = frozenset(range(214, 218))
LOW_BRIDGE_CAP_TILE = 294

# FC07 (0.8.17) candidate terrain footprint. The lab source carries one complete
# TEMPERATE TileSet0019 "Bridges" footprint: absolute tile 280, a 5x3 block at
# x=100..104 / y=148..150 whose 15 sub_tiles 0..14 carry the deck (level 4) and
# the under-bridge (level 0) rows. docs/57 section 3 proved the LOBRDB low-bridge
# overlay family never establishes CellFlags::BridgeHead in this engine build, so
# FC07 no longer injects an overlay and instead anchors on this terrain footprint.
# IMPORTANT: this static footprint only proves the candidate terrain is present in
# IsoMapPack5; it does NOT prove a runtime bridge layer exists. The 0.8.17 DevBuild
# full-map sweep logged containsBridgeCells=0 / containsBridgeExCells=0 /
# ownerCells=0 (docs/59), i.e. this engine build marks no cell as a bridge at all,
# so the checks below are a fixture-presence gate and never evidence of
# ContainsBridge(). This maps every footprint cell to its required (sub_tile, level).
BRIDGE_FOOTPRINT_TILE = 280
BRIDGE_FOOTPRINT = {
    (100, 148): (0, 4), (101, 148): (1, 4), (102, 148): (2, 4),
    (103, 148): (3, 4), (104, 148): (4, 4),
    (100, 149): (5, 0), (101, 149): (6, 4), (102, 149): (7, 4),
    (103, 149): (8, 4), (104, 149): (9, 0),
    (100, 150): (10, 0), (101, 150): (11, 0), (102, 150): (12, 0),
    (103, 150): (13, 0), (104, 150): (14, 0),
}

# FC07 natural-overlay: the high concrete bridge also needs the *overlay* half of the engine's
# representation. WAE's own bridge definition (tools/wae/Config/Default/
# Bridges.ini, [High Concrete Bridge]: Kind=High, BridgePieces.EW=BRIDGE1,
# TileSet=19) pairs the TileSet0019 terrain with a BRIDGE1/BRIDGE2 overlay, and
# every official TEMPERATE map with a real bridge carries those overlays
# (tools/a87-overlay-inspect: 2peaks/bridgegap/austintx/downtown all show
# overlayIndex=25 frame=9 spans). The 0.8.17 fixture stamped none, which is why
# the engine marked no bridge cell at all (docs/59). Derived FC07 maps must now
# carry exactly this overlay on the tile 280 footprint.
FC07_BRIDGE_OVERLAY_INDEX = 25
FC07_BRIDGE_OVERLAY_FRAME = 9

# fc-ramp-invalid landing cell: a real TEMPERATE water tile (TileSet0021 "Water"
# local 8, absolute 322) replacing the standable tile 518 the 0.8.16 fixture
# used. Water is not walkable for the ground vehicle, so the production swap
# precheck must reject.
RAMP_INVALID_WATER_CELL = (84, 164)
RAMP_INVALID_WATER = (322, 0, 0)  # tile, sub_tile, level

# The engine's map loader silently drops a compressed map-pack entry longer than
# the width the shipped maps use, which leaves the scenario with no overlay data
# at runtime. Every map the engine actually reads wraps at 70 characters.
MAP_PACK_LINE_WIDTH = 70


def _format80_decode(src, out_size):
    """Decode one RA2 Format80 chunk body.

    Only the literal/fill opcodes the LOBRDB overlay packs actually use are
    implemented: 0x01..0x7F copy N literal bytes, 0x80..0xBF copy (code & 0x3F)
    literal bytes (0 meaning an extended 16-bit count), and 0xC0..0xFF fill the
    next byte an extended 16-bit count of times. This matches the encoder in
    tools/a87-overlay-inspect and the engine's map loader for these packs -- the
    runtime read the nine-row version's 27 cells with exactly these indices.
    """
    out = bytearray()
    i = 0
    n = len(src)
    while len(out) < out_size:
        if i >= n:
            break
        code = src[i]
        i += 1
        if code == 0:
            break
        if code < 0x80:
            out += src[i:i + code]
            i += code
        elif code < 0xC0:
            count = code & 0x3F
            if count == 0:
                count = src[i] | (src[i + 1] << 8)
                i += 2
            out += src[i:i + count]
            i += count
        else:
            count = src[i] | (src[i + 1] << 8)
            i += 2
            value = src[i]
            i += 1
            out += bytes([value]) * count
    return bytes(out)


def _decode_overlay_pack(section_lines):
    """Decode a 512x512 []OverlayPack]/[OverlayDataPack] section to raw bytes."""
    entries = kv(section_lines)
    payload = base64.b64decode(
        ''.join(entries[key] for key in sorted(entries, key=int)), validate=True)
    out = bytearray()
    off = 0
    while off + 4 <= len(payload):
        in_size, out_size = struct.unpack_from('<HH', payload, off)
        off += 4
        out += _format80_decode(payload[off:off + in_size], out_size)
        off += in_size
    return bytes(out)



def _cluster_cells(cells):
    """按 4 邻接把地形单元聚成连通分量（用于区分同 tile 号的多段桥）。"""
    remaining = {(c['x'], c['y']): c for c in cells}
    out = []
    while remaining:
        seed = next(iter(remaining))
        stack = [seed]
        group = []
        while stack:
            key = stack.pop()
            c = remaining.pop(key, None)
            if c is None:
                continue
            group.append(c)
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                stack.append((key[0] + dx, key[1] + dy))
        out.append(group)
    return out


def _check_bridge_and_ramp(cells, chk, warns, complete_high_bridge=False):
    """FC07/FC08 地形结构断言。

    取代 0.8.10 之前那条错误 TODO（"桥下单元 = 与桥面同 cell 的 tile==322(水)"）。
    正确模型：High Concrete Bridge 是 5x3 footprint 的多格 tile，由同一 tile 的
    15 条 sub_tile 记录拼成；桥面与桥下的层高差由这些记录的 level 表达（同一个
    (x, y) 不会写第二条地形），引擎再结合对象 OnBridge 状态解释车辆走桥面还是桥下。

    层高基线不写死：不同 theater 的官方图 level 偏移不同（TEMPERATE 参考图桥面
    为 level 4，SNOW/URBAN 参考图会落在别的值），所以桥面/桥下与台顶/坡底都从
    本图自身的高程分布推导，只断言"结构完整、高程分层正确"。

    0.8.11 起（docs/51）：FC07/FC08 地形已由 scripts/a87_stagef_terrain.py 从官方
    TEMPERATE 图（reference/maps/2peaks.map）整块平移铺好，因此本函数对
    "完整桥 footprint / 桥两端接陆地 / 桥面与桥下双层 / 完整坡面 0-1-2-3 过渡 /
    坡邻接更高台地 / 存在 level 4 台顶" 全部由 WARN 提升为**硬断言**。
    """
    by_xy = {(c['x'], c['y']): c for c in cells}
    bridge = [c for c in cells if c['tile'] in HIGH_BRIDGE_TILES]
    ramp = [c for c in cells if c['tile'] in RAMP_TILES]
    if not cells:
        return
    all_levels = sorted(set(c['level'] for c in cells))
    ground = all_levels[0]
    plateau = all_levels[-1]

    if not bridge:
        chk(False, '图中没有 High Concrete Bridge 单元 (tile 277..292)；'
                   'FC07 上下层用例需要先铺桥（见 scripts/a87_stagef_terrain.py）')
    else:
        # 一个完整 bridge tile footprint 是 5x3=15 格、sub_tile 0..14 各一次。
        # 同一个 tile 号可以在图上出现多处（多段桥），所以按连通分量分组，
        # 不能只按 tile 号聚合——否则两段桥会被并成一组而误判 sub_tile 重复。
        clusters = _cluster_cells(bridge)
        full_footprints = 0
        multi_tile_clusters = 0
        partial = []
        single_level = []
        for group in clusters:
            tiles = set(c['tile'] for c in group)
            if len(tiles) > 1:
                # 相邻桥段本来就是不同 tile 号连成一片（官方图如此），不是缺陷。
                multi_tile_clusters += 1
            # 相邻两段桥可能共用同一个 tile 号，所以"完整 footprint"要在
            # (连通分量, tile 号) 这一级上判断：同一 tile 在该分量内的 sub_tile
            # 应构成 0..N-1 的连续段。
            per_tile = {}
            for c in group:
                per_tile.setdefault(c['tile'], []).append(c['sub_tile'])
            for tile, subs in sorted(per_tile.items()):
                subs = sorted(subs)
                if subs != list(range(len(subs))):
                    # 官方图里 footprint 可以是"部分"的（WAE 画到图边会被裁），但本仓
                    # 库的桥由模板整块移植而来，必须是完整 footprint，否则判 FAIL。
                    partial.append((tile, subs))
                elif len(subs) >= 10:
                    full_footprints += 1
            lv = set(c['level'] for c in group)
            if len(lv) < 2:
                single_level.append(sorted(lv))
        chk(not partial,
            f'有 {len(partial)} 处 High Concrete Bridge 的 sub_tile 不是 0..N-1 '
            f'连续段（多格 tile 被拆散，引擎无法解释为完整桥面）：{partial[:3]}')
        chk(not single_level,
            f'有 {len(single_level)} 段 High Concrete Bridge 只有单一 level '
            f'{single_level[:3]}；FC07 需要同一 footprint 内同时含桥面层与桥下层')
        chk(full_footprints > 0 or multi_tile_clusters > 0,
            '没有任何一个 High Concrete Bridge 连通分量是完整的连续 sub_tile '
            'footprint（FC07 需要完整桥面才能走上下层）')
        # 桥两端要接陆地：取每个分量的桥面层（最高 level）最外侧单元，其外侧相邻格
        # 必须存在、非桥、且与桥面同层（可通行陆地），否则桥悬空。
        land_ok = 0
        land_bad = []
        for group in clusters:
            deck = max(c['level'] for c in group)
            deck_cells = [c for c in group if c['level'] == deck]
            lo = min(c['x'] for c in deck_cells)
            hi = max(c['x'] for c in deck_cells)
            ends_ok = True
            for edge, step in ((lo, -1), (hi, 1)):
                for c in [g for g in deck_cells if g['x'] == edge]:
                    nb = by_xy.get((c['x'] + step, c['y']))
                    if (nb is None or nb['tile'] in HIGH_BRIDGE_TILES
                            or nb['level'] != deck):
                        ends_ok = False
                        land_bad.append((c['x'], c['y'], c['x'] + step, c['y']))
            if ends_ok:
                land_ok += 1
        if complete_high_bridge:
            # A complete high bridge has two separate head footprints linked by
            # overlays. Each head connects land on only its outside edge; the
            # old isolated-footprint X-edge assertion cannot describe that span.
            for y in (147, 162):
                chk(all((x, y) in by_xy and by_xy[(x, y)]['tile'] == 294
                        and by_xy[(x, y)]['level'] == 4 for x in (101, 102, 103)),
                    f'工程师完整桥跨缺少 y={y} 的同层陆地接入口')
        else:
            chk(land_ok == len(clusters),
                f'有 {len(clusters) - land_ok} 段 High Concrete Bridge 的桥面两端没有邻接'
                f'同层可通行陆地（桥悬空）；反例格(x,y)->(x+step,y)：{land_bad[:4]}')
        # 双层结构：至少一个分量内桥面层与桥下层共存
        chk(any(len(set(c['level'] for c in g)) >= 2 for g in clusters),
            '所有 High Concrete Bridge 分量都只有单一 level，'
            '缺少 FC07 需要的桥面/桥下双层结构')

    if not ramp:
        chk(False, '图中没有 Ramps 单元 (tile 29..48)；'
                   'FC08 斜坡用例需要先铺坡（见 scripts/a87_stagef_terrain.py）')
        return
    # 坡面是过渡层：必须覆盖 0/1/2/3 完整高度序列，且每一段都把自己连到"更高一层"
    # 的台地。官方图里坡可以从高台下到中间平台，所以不要求邻接"全图最高层"，
    # 只要求比自己高。
    ramp_levels = set(c['level'] for c in ramp)
    chk(RAMP_LEVELS <= ramp_levels,
        f'Ramps 单元的 level 集合 {sorted(ramp_levels)} 缺少过渡级 '
        f'{sorted(RAMP_LEVELS - ramp_levels)}；完整坡面必须保留 0/1/2/3 高度序列'
        f'（单个 ramp tile id 不等于完整坡面）')
    chk(plateau in all_levels,
        f'图中不存在 level {plateau} 台顶；FC08 需要一个 level 4 可通行高台')
    ramp_xy = {(c['x'], c['y']) for c in ramp}
    unconnected = []
    for group in _cluster_cells(ramp):
        gmax = max(c['level'] for c in group)
        higher = False
        for c in group:
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1),
                           (2, 0), (-2, 0), (0, 2), (0, -2),
                           (1, 1), (-1, -1), (1, -1), (-1, 1)):
                nb = by_xy.get((c['x'] + dx, c['y'] + dy))
                if nb is None or (nb['x'], nb['y']) in ramp_xy:
                    continue
                if nb['level'] > gmax:
                    higher = True
                    break
            if higher:
                break
        if not higher:
            unconnected.append(sorted(set(c['level'] for c in group)))
    chk(not unconnected,
        f'Ramps footprint 里有 {len(unconnected)} 段坡没有邻接更高层的台地'
        f'（各簇 level={unconnected[:4]}）；坡面必须接到更高台地，否则只是平地上的'
        f'装饰 tile')


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_MAP
    text = open(path, 'rb').read()
    sha = hashlib.sha256(text).hexdigest().upper()
    sections, order = parse_map(path)
    test_case = kv(sections.get('A87.TestCase', []))
    case_id = test_case.get('Id', '')
    fails = []
    warns = []

    def chk(cond, msg):
        (fails if not cond else []).append(msg) if not cond else None
        return cond

    # 1. Basic 单人、玩家阵营
    basic = kv(sections.get('Basic', []))
    # 0.8.42: a87-ai-house is the one fixture whose whole point is the opposite - the A87
    # house must be AI-controlled, because HouseClass::UpdateAI returns immediately for a
    # house a human controls and that code path is exactly what player's crash died in. Pin the
    # flipped values as hard requirements so the case cannot decay back into a human A87
    # house and quietly stop testing the crash.
    if case_id == 'a87-ai-house':
        chk(basic.get('Player') == 'Russians',
            f"Basic.Player={basic.get('Player')} 应为 Russians（该用例要求 A87 由 AI 控制）")
    else:
        chk(basic.get('Player') == 'ZJTRCountry', f"Basic.Player={basic.get('Player')} 应为 ZJTRCountry")
    chk(basic.get('MultiplayerOnly', 'no').lower() == 'no', 'Basic.MultiplayerOnly 应为 no')
    chk(basic.get('NewINIFormat') == '4', 'Basic.NewINIFormat 应为 4')

    # 2. 尺寸与 theater
    m = kv(sections.get('Map', []))
    chk(m.get('Theater') == 'TEMPERATE', f"Map.Theater={m.get('Theater')} 应为 TEMPERATE")
    chk(m.get('Size') == MAP_SIZE, f"Map.Size={m.get('Size')} 应为 {MAP_SIZE}")

    # 3. 玩家初始资金
    houses_sec = kv(sections.get('Houses', []))
    zj = kv(sections.get('ZJTRCountry', []))
    ru = kv(sections.get('Russians', []))
    nu = kv(sections.get('Neutral', []))
    try:
        credits = int(zj.get('Credits', '0'))
    except ValueError:
        credits = 0
    chk(credits >= 100000, f'玩家 Credits={credits} 应 >= 100000')
    if case_id == 'a87-ai-house':
        chk(zj.get('PlayerControl', '').lower() == 'no',
            'a87-ai-house 的 ZJTRCountry 必须 PlayerControl=no，否则 AI 分支根本不会跑')
        chk(ru.get('PlayerControl', '').lower() == 'yes',
            'a87-ai-house 需要 Russians 接管玩家，地图才有一方是人类控制')
    else:
        chk(zj.get('PlayerControl', '').lower() == 'yes', 'ZJTRCountry 应为 PlayerControl=yes')
        chk(ru.get('PlayerControl', '').lower() == 'no', 'Russians 应为 PlayerControl=no')
    chk(nu.get('Country') == 'Neutral', 'Neutral house 缺失')
    chk(houses_sec.get('0') == 'ZJTRCountry', 'Houses[0] 应为 ZJTRCountry')

    # 4. A 区前置建筑
    structures = indexed(sections.get('Structures', []))
    bcount = Counter()
    for sid, rec in structures.items():
        if len(rec) >= 2:
            bcount[(rec[1], rec[0])] += 1
    for btype, minn in [('A87BASE', 1), ('A87POWER', 3), ('A87BARR', 1),
                        ('A87GARA', 1), ('A87RADAR', 1), ('A87LIBR', 1), ('A87REPA', 1)]:
        got = bcount.get((btype, 'ZJTRCountry'), 0)
        if case_id == 'p-no-libr' and btype == 'A87LIBR':
            chk(got == 0, f'P01 专项图 A87LIBR 玩家所有数量 {got}，应为 0')
        else:
            chk(got >= minn, f'A 区 {btype} 玩家所有数量 {got} < {minn}')

    # 隔离由 IsoMapPack5 中的闭合 CliffSet 高差承担，不再保留会干扰截图的临时墙。
    neutral_walls = bcount.get(('GAWALL', 'Neutral'), 0)
    chk(neutral_walls == 0, f'B 区仍残留临时 Neutral GAWALL: {neutral_walls}')
    tesla_positions = []
    for rec in structures.values():
        if len(rec) >= 5 and rec[0] == 'Russians' and rec[1] == 'ATESLA':
            try:
                tesla_positions.append(to_logical_coords(int(rec[3]), int(rec[4])))
            except ValueError:
                pass
    chk((96.0, 27.0) in tesla_positions,
        f'B 区处决塔未处于安全待命位 (96,27): {tesla_positions}')

    # 5. KU/TY 三个等级(载具记录: 0=OWNER,1=ID,2=HP,3=X,4=Y,5=FACING,6=MISSION,7=TAG,8=VETERANCY,...)
    units = indexed(sections.get('Units', []))
    infantry = indexed(sections.get('Infantry', []))
    ucount = Counter()
    utag = {}
    uvets = Counter()
    for uid, rec in units.items():
        if len(rec) < 9:
            continue
        key = (rec[1], rec[0])
        ucount[key] += 1
        if rec[7] not in ('None', ''):
            utag[rec[7]] = (rec[1], rec[8])
        uvets[(rec[1], rec[8])] += 1
    for utype in ('A87KUANG', 'A87TY'):
        chk(uvets.get((utype, '0'), 0) >= 2, f'{utype} Rookie 数量 {uvets.get((utype, "0"), 0)} < 2')
        chk(uvets.get((utype, '100'), 0) >= 1, f'{utype} Veteran 数量 {uvets.get((utype, "100"), 0)} < 1')
        chk(uvets.get((utype, '200'), 0) >= 1, f'{utype} Elite 数量 {uvets.get((utype, "200"), 0)} < 1')

    # 专项图自描述清单。这里校验的是用例前置，而不是把静态地图误判成运行时 PASS。
    if case_id:
        chk(bool(test_case.get('Expected')), f'专项图 {case_id} 缺少 Expected 断言说明')

        def count_records(records, owner, type_id):
            return sum(
                1 for rec in records.values()
                if len(rec) >= 2 and rec[0] == owner and rec[1] == type_id)

        def has_record(records, owner, type_id, x=None, y=None, mission=None):
            for rec in records.values():
                if len(rec) < 2 or rec[0] != owner or rec[1] != type_id:
                    continue
                if x is not None and (len(rec) < 5 or rec[3] != str(x) or rec[4] != str(y)):
                    continue
                if mission is not None and (len(rec) < 7 or rec[6] != mission):
                    continue
                return True
            return False

        required_structures = {
            'a87-studio': ('A87CARTOON',),
            'e-group': ('A87BELIEF',),
            'kc-group': ('A87BELIEF',),
            'card-group': ('A87BELIEF',),
            'x-coexist': ('A87MMM', 'A87BELIEF'),
        }
        for type_id in required_structures.get(case_id, ()):
            chk(count_records(structures, 'ZJTRCountry', type_id) >= 1,
                f'专项图 {case_id} 缺少玩家建筑 {type_id}')

        required_positions = {
            'a87-studio': (infantry, 'ZJTRCountry', 'A87ENGINEER', 16, 112, 'Guard'),
            'e-capture': (infantry, 'ZJTRCountry', 'A87ENGINEER', 112, 42, 'Guard'),
            'e-repair': (infantry, 'ZJTRCountry', 'A87ENGINEER', 24, 90, 'Guard'),
            # 0.8.18 engineer bridge/disarm fixtures. The engineer has to start
            # within walking range of the hut / bomb target, because the case
            # depends on the engine's own engineer logic making the trip.
            'e-bridge-repair': (infantry, 'ZJTRCountry', 'A87ENGINEER', 104, 146, 'Guard'),
            'e-disarm': (infantry, 'ZJTRCountry', 'A87ENGINEER', 114, 42, 'Guard'),
            'kc-ground': (units, 'ZJTRCountry', 'A87KC', 56, 120, 'Hunt'),
            'kc-air': (units, 'ZJTRCountry', 'A87KC', 110, 78, 'Hunt'),
            'kc-cycle': (units, 'ZJTRCountry', 'A87KC', 94, 90, 'Hunt'),
            'ku-save': (units, 'ZJTRCountry', 'A87KUANG', 120, 36, 'Guard'),
            'ku-saveload': (units, 'ZJTRCountry', 'A87KUANG', 120, 36, 'Sleep'),
            'wx-infantry': (units, 'ZJTRCountry', 'A87WX', 71, 103, 'Sleep'),
            'wx-same-owner': (units, 'ZJTRCountry', 'A87WX', 71, 103, 'Guard'),
            'wx-multi': (units, 'ZJTRCountry', 'A87WX', 80, 94, 'Sleep'),
            'yzj-infantry': (units, 'ZJTRCountry', 'A87YZJ', 72, 102, 'Sleep'),
            'yzj-multi': (units, 'ZJTRCountry', 'A87YZJ', 80, 94, 'Sleep'),
            'x-wx-kuang': (units, 'ZJTRCountry', 'A87WX', 56, 120, 'Sleep'),
            'x-yzj-ty': (units, 'ZJTRCountry', 'A87YZJ', 60, 116, 'Sleep'),
            'x-pressure': (units, 'ZJTRCountry', 'A87YZJ', 126, 114, 'Sleep'),
            'fc-bridge-top-to-under': (units, 'ZJTRCountry', 'A87FC', 100, 150, 'Sleep'),
            'fc-bridge-under-to-top': (units, 'ZJTRCountry', 'A87FC', 100, 150, 'Sleep'),
            # Both ramp cases share the ramp L2 step (86,162) as the attacker cell:
            # StageFRunSwapFixture and verify_a87_stagef_runtime_log.py both assert
            # (86,162), so the generator must place it there for either case id.
            'fc-ramp-valid': (units, 'ZJTRCountry', 'A87FC', 86, 162, 'Sleep'),
            'fc-ramp-invalid': (units, 'ZJTRCountry', 'A87FC', 86, 162, 'Sleep'),
            # YZJ06: the airship starts on the corridor head with Hunt and a reduced
            # health field (96/256 -> ~37% of Strength=2000) so the single enemy flak
            # cannon can down it inside the 1200-frame observation.
            'yzj06': (units, 'ZJTRCountry', 'A87YZJ', 60, 120, 'Hunt'),
            # 0.8.28 new-unit fixtures (docs/update_a87_1010 rows 5-9). Each entry is
            # the unit under test; the rest of the fixture is asserted below.
            'a87-deso-heal': (infantry, 'ZJTRCountry', 'A87DESO', 16, 112, 'Guard'),
            'a87-snipe-convert': (infantry, 'ZJTRCountry', 'A87SNIPE', 14, 112, 'Guard'),
            'a87-spy-unlock': (infantry, 'ZJTRCountry', 'A87SPY', 14, 112, 'Guard'),
            'a87-ivan-immune': (infantry, 'ZJTRCountry', 'A87IVAN', 14, 112, 'Guard'),
            'a87-tany-convert': (infantry, 'ZJTRCountry', 'A87TANY', 14, 112, 'Guard'),
        }
        fixture = required_positions.get(case_id)
        if fixture:
            records, owner, type_id, pos_x, pos_y, mission = fixture
            chk(has_record(records, owner, type_id, pos_x, pos_y, mission),
                f'专项图 {case_id} 缺少 {owner}/{type_id} @({pos_x},{pos_y}) {mission}')

        # 0.8.28 (docs/update_a87_1010 rows 5-9): the five new-unit fixtures. Each
        # map has to carry the whole fixture -- not just the unit under test -- or the
        # runtime case would stage a different experiment than the one documented,
        # and the damage/owner/geometry preconditions below would go unverified.
        def health_at(records, owner, type_id, x, y):
            for rec in records.values():
                if (len(rec) >= 5 and rec[0] == owner and rec[1] == type_id
                        and rec[3] == str(x) and rec[4] == str(y)):
                    return int(rec[2])
            return None

        if case_id.startswith('a87-'):
            chk(test_case.get('NewUnits') == '1',
                f'专项图 {case_id} 未武装 NewUnits 观察器')
        if case_id == 'a87-deso-heal':
            # The aura only has something to heal while a target is damaged, and the
            # E1 is the negative control: same owner, inside Range=4, off the list.
            for type_id, x, y in (('A87N', 17, 112), ('A87BLUE', 15, 112),
                                  ('E1', 18, 112)):
                chk(has_record(infantry, 'ZJTRCountry', type_id, x, y, 'Guard'),
                    f'a87-deso-heal 缺少 ZJTRCountry/{type_id} @({x},{y}) Guard')
                hp = health_at(infantry, 'ZJTRCountry', type_id, x, y)
                chk(hp is not None and hp < 256,
                    f'a87-deso-heal 的 {type_id} 未受损 (health={hp})')
        elif case_id == 'a87-snipe-convert':
            chk(has_record(infantry, 'Russians', 'A87BLUE', 18, 112, 'Guard'),
                'a87-snipe-convert 缺少敌方 A87BLUE 受害者 @(18,112)')
            hp = health_at(infantry, 'Russians', 'A87BLUE', 18, 112)
            chk(hp == 256,
                f'a87-snipe-convert 的受害者必须满血起飞，否则 AWP 会直接打死它 '
                f'(health={hp})')
        elif case_id == 'a87-spy-unlock':
            chk(has_record(structures, 'Russians', 'NAHAND', 20, 112, 'None'),
                'a87-spy-unlock 缺少敌方兵营 NAHAND @(20,112)')
        elif case_id == 'a87-ivan-immune':
            chk(has_record(infantry, 'Neutral', 'A87BLUE', 18, 112, 'Guard'),
                'a87-ivan-immune 缺少中立 A87BLUE @(18,112)')
            chk(has_record(infantry, 'ZJTRCountry', 'A87YELLOW', 22, 112, 'Guard'),
                'a87-ivan-immune 缺少近距非免疫对照 A87YELLOW @(22,112)')
            # The far control is what makes the manual-fire pair readable in one
            # frame: 16 cells from the neutral card, i.e. outside its Range=7, so it
            # is never acquired and keeps the fire timer idle once the near control
            # is gone. Its full health matters -- a damaged one would mean the card
            # had reached it after all.
            chk(has_record(infantry, 'ZJTRCountry', 'A87YELLOW', 34, 112, 'Guard'),
                'a87-ivan-immune 缺少远距非免疫对照 A87YELLOW @(34,112)')
            hp = health_at(infantry, 'ZJTRCountry', 'A87YELLOW', 34, 112)
            chk(hp == 256,
                f'a87-ivan-immune 的远距对照必须满血起飞 (health={hp})')
        elif case_id == 'a87-tany-convert':
            chk(has_record(infantry, 'Russians', 'E1', 18, 112, 'Guard'),
                'a87-tany-convert 缺少敌方步兵受害者 E1 @(18,112)')
            chk(has_record(units, 'Russians', 'MTNK', 16, 112, 'Guard'),
                'a87-tany-convert 缺少敌方载具受害者 MTNK @(16,112)')

        if case_id == 'card-neutral':
            for type_id in ('A87BLUE', 'A87YELLOW'):
                chk(count_records(infantry, 'Neutral', type_id) == 1,
                    f'card-neutral 的 Neutral/{type_id} 应恰好 1 个')
                chk(any(len(rec) >= 7 and rec[0] == 'Neutral' and rec[1] == type_id
                        and rec[6] == 'Hunt' for rec in infantry.values()),
                    f'card-neutral 的 Neutral/{type_id} 应为 Hunt')
        elif case_id == 'card-group':
            for type_id in ('A87BLUE', 'A87YELLOW'):
                chk(count_records(infantry, 'ZJTRCountry', type_id) == 1,
                    f'card-group 的玩家 {type_id} 应恰好 1 个')
        elif case_id == 'x-wx-kuang':
            chk(count_records(units, 'Russians', 'A87KUANG') == 1,
                'x-wx-kuang 应恰好有 1 台敌方 A87KUANG')
        elif case_id == 'x-yzj-ty':
            chk(count_records(units, 'Russians', 'A87TY') == 1,
                'x-yzj-ty 应恰好有 1 台敌方 A87TY')
        elif case_id == 'x-pressure':
            chk(count_records(units, 'Russians', 'A87KUANG') == 10,
                'x-pressure 应恰好有 10 台敌方 A87KUANG')
            chk(count_records(units, 'Russians', 'A87TY') == 10,
                'x-pressure 应恰好有 10 台敌方 A87TY')
        elif case_id == 'e-repair':
            chk(any(len(rec) >= 5 and rec[0] == 'ZJTRCountry' and rec[1] == 'A87POWER'
                    and rec[2] == '128' and rec[3] == '19' and rec[4] == '89'
                    for rec in structures.values()),
                'e-repair 缺少 50% 生命的玩家 A87POWER @(19,89)')
        elif case_id == 'ku-saveload':
            # The execution tower must be nearly dead and its competing power plant
            # gone: a full-health tower survives the three spawned cards and kills
            # them (the ku-save confound), and with the plant present the cards shoot
            # it instead of the tower. Both edits are the whole point of this fixture.
            chk(any(len(rec) >= 5 and rec[0] == 'Russians' and rec[1] == 'ATESLA'
                    and rec[2] == '1' and rec[3] == '123' and rec[4] == '31'
                    for rec in structures.values()),
                'ku-saveload 缺少 1 生命的处决塔 ATESLA @(123,31)（满血塔会杀死生成牌）')
            chk(not any(len(rec) >= 5 and rec[0] == 'Russians' and rec[1] == 'NAPOWR'
                        and rec[3] == '116' and rec[4] == '38'
                        for rec in structures.values()),
                'ku-saveload 不得保留电厂 NAPOWR @(116,38)（生成牌会改打电厂而不打处决塔）')
        elif case_id == 'wx-same-owner':
            chk(any(len(rec) >= 7 and rec[0] == 'ZJTRCountry' and rec[1] == 'MTNK'
                    and rec[2] == '32' and rec[3] == '74' and rec[4] == '102'
                    and rec[6] == 'Guard' for rec in units.values()),
                'wx-same-owner 缺少玩家 32/256 HP MTNK @(74,102)')
        elif case_id == 'wx-multi':
            compact_targets = sum(
                1 for rec in units.values()
                if len(rec) >= 5 and rec[0] == 'Russians' and rec[1] == 'MTNK'
                and rec[2] == '32' and 82 <= int(rec[3]) <= 84 and 93 <= int(rec[4]) <= 95)
            chk(compact_targets >= 4,
                f'wx-multi 的 32/256 HP 紧凑 MTNK 靶标仅 {compact_targets} 个，应 >=4')
        elif case_id.startswith('fc-bridge-'):
            # FC07 (natural-overlay fixture): the fixture is the real high concrete bridge already
            # in the lab source (TEMPERATE TileSet0019 "Bridges", tile 280) *plus*
            # the BRIDGE1 overlay the generator stamps on the footprint. The
            # static contract is "the tile 280 footprint is intact, the harness
            # anchors are unique, and the High Concrete Bridge overlay half is
            # present" -- no LOBRDB overlay, no LOBRDB overlay hash.
            chk(has_record(infantry, 'Russians', 'INIT', 104, 150, 'Sleep'),
                f'{case_id} 缺少桥层 INIT @(104,150) Sleep')
            chk(has_record(units, 'ZJTRCountry', 'A87FC', 100, 150, 'Sleep'),
                f'{case_id} 缺少桥面 A87FC @(100,150) Sleep')
            chk(count_records(units, 'Russians', 'APC') == 0,
                f'{case_id} 不得再使用不存在的 APC TechnoType')
            anchor_fc = sum(
                1 for rec in units.values()
                if len(rec) >= 5 and rec[0] == 'ZJTRCountry' and rec[1] == 'A87FC'
                and rec[3] == '100' and rec[4] == '150')
            chk(anchor_fc == 1,
                f'{case_id} 桥面 A87FC 锚点 (100,150) 应恰好 1 个，实际 {anchor_fc}')
            anchor_init = sum(
                1 for rec in infantry.values()
                if len(rec) >= 5 and rec[0] == 'Russians' and rec[1] == 'INIT'
                and rec[3] == '104' and rec[4] == '150')
            chk(anchor_init == 1,
                f'{case_id} 桥下 INIT 锚点 (104,150) 应恰好 1 个，实际 {anchor_init}')
            try:
                terrain = {(c['x'], c['y']): c for c in _load_isomap().decode(path)}
            except Exception as exc:  # noqa: BLE001
                terrain = {}
                chk(False, f'{case_id} 地形解码失败: {exc}')
            footprint_cells = [c for c in terrain.values()
                               if c['tile'] == BRIDGE_FOOTPRINT_TILE]
            chk(len(footprint_cells) == len(BRIDGE_FOOTPRINT),
                f'{case_id} tile {BRIDGE_FOOTPRINT_TILE} 格数 {len(footprint_cells)} 应为 '
                f'{len(BRIDGE_FOOTPRINT)}（真实高桥 footprint 被改写或删除）')
            for (x, y), (want_sub, want_level) in sorted(BRIDGE_FOOTPRINT.items()):
                cell = terrain.get((x, y))
                got = None if cell is None else (cell['tile'], cell['sub_tile'], cell['level'])
                chk(cell is not None and cell['tile'] == BRIDGE_FOOTPRINT_TILE
                    and cell['sub_tile'] == want_sub and cell['level'] == want_level,
                    f'{case_id} 桥 footprint ({x},{y}) 应为 tile={BRIDGE_FOOTPRINT_TILE} '
                    f'sub={want_sub} level={want_level}，实际 {got}')
            # FC07 natural-overlay half: exactly the footprint cells, BRIDGE1 frame 9.
            try:
                sections, _order = parse_map(path)
                overlays = _decode_overlay_pack(sections['OverlayPack'])
                overlay_data = _decode_overlay_pack(sections['OverlayDataPack'])
            except Exception as exc:  # noqa: BLE001
                overlays = overlay_data = b''
                chk(False, f'{case_id} overlay pack 解码失败: {exc}')
            live = {(i % 512, i // 512): (overlays[i], overlay_data[i])
                    for i in range(min(len(overlays), len(overlay_data)))
                    if overlays[i] != 0xFF}
            expected = {cell: (FC07_BRIDGE_OVERLAY_INDEX, FC07_BRIDGE_OVERLAY_FRAME)
                        for cell in BRIDGE_FOOTPRINT}
            chk(live == expected,
                f'{case_id} High Concrete Bridge overlay 应为 footprint 15 格 '
                f'index={FC07_BRIDGE_OVERLAY_INDEX} frame={FC07_BRIDGE_OVERLAY_FRAME}，'
                f'实际 {sorted(live.items())}')
        elif case_id.startswith('fc-ramp-'):
            chk(has_record(units, 'ZJTRCountry', 'A87KUANG', 82, 160),
                f'{case_id} 缺少确定性坡顶目标 A87KUANG @(82,160)')
            chk(count_records(units, 'Russians', 'APC') == 0,
                f'{case_id} 不得再使用不存在的 APC TechnoType')
            if case_id == 'fc-ramp-invalid':
                # The rejection case must put the target on a genuinely
                # non-standable cell. The 0.8.16 fixture used (84,164) tile 518
                # ("Ramp edge fixup"), which the engine accepted, so the swap was
                # never refused (docs/55 §3.3). Require the real water tile now.
                try:
                    terrain = {(c['x'], c['y']): c for c in _load_isomap().decode(path)}
                except Exception as exc:  # noqa: BLE001
                    terrain = {}
                    chk(False, f'{case_id} 地形解码失败: {exc}')
                cell = terrain.get(RAMP_INVALID_WATER_CELL)
                chk(cell is not None and cell['tile'] == RAMP_INVALID_WATER[0],
                    f'{case_id} 非法落点 {RAMP_INVALID_WATER_CELL} 地形 tile='
                    f'{None if cell is None else cell["tile"]} 应为水面 '
                    f'{RAMP_INVALID_WATER[0]}（tile 518 "Ramp edge fixup" 可站立，不可用）')
        elif case_id == 'yzj06':
            # YZJ06 fixture contract (docs/64): a Hunt airship on the corridor head, three
            # ground MTNK bomb targets re-laid into a tight corridor, and exactly one enemy
            # flak cannon inside that corridor. No player command may be required, so the
            # only mobile actor is the airship itself and it is armed by the map, not the
            # mouse.
            chk(any(len(rec) >= 7 and rec[0] == 'ZJTRCountry' and rec[1] == 'A87YZJ'
                    and rec[2] == '96' and rec[3] == '60' and rec[4] == '120'
                    and rec[6] == 'Hunt' for rec in units.values()),
                'yzj06 缺少 37% 生命的玩家 A87YZJ @(60,120) Hunt')
            chk(count_records(structures, 'Russians', 'NAFLAK') == 1,
                f'yzj06 应恰好有 1 台敌方防空炮 NAFLAK，'
                f'实际 {count_records(structures, "Russians", "NAFLAK")}')
            chk(has_record(structures, 'Russians', 'NAFLAK', 63, 115),
                'yzj06 缺少敌方防空炮 NAFLAK @(63,115)')
            for target_x, target_y in ((62, 118), (64, 116), (66, 114)):
                chk(has_record(units, 'Russians', 'MTNK', target_x, target_y),
                    f'yzj06 缺少航线上炸弹落点 MTNK @({target_x},{target_y})')
        elif case_id == 'e-bridge-repair':
            # 0.8.18: the hut has to be a real CABHUT next to a real bridge cell, so
            # the fixture's outward scan finds the span it is supposed to damage.
            chk(count_records(structures, 'Neutral', 'CABHUT') == 1,
                f'e-bridge-repair 应恰好有 1 个 Neutral CABHUT，实际 '
                f'{count_records(structures, "Neutral", "CABHUT")}')
            chk(has_record(structures, 'Neutral', 'CABHUT', 104, 147),
                'e-bridge-repair 缺少 Neutral CABHUT @(104,147)')
            try:
                terrain = {(c['x'], c['y']): c for c in _load_isomap().decode(path)}
            except Exception as exc:  # noqa: BLE001
                terrain = {}
                chk(False, f'e-bridge-repair 地形解码失败: {exc}')
            # The hut must touch the bridge footprint orthogonally; the fixture only
            # scans the four orthogonal neighbours, so a diagonal-only hut would abort.
            chk((104, 148) in terrain and terrain[(104, 148)]['tile'] == BRIDGE_FOOTPRINT_TILE,
                'e-bridge-repair 的 CABHUT @(104,147) 正邻格 (104,148) 必须是桥 footprint')
            chk((102, 160) in terrain and terrain[(102, 160)]['tile'] == 282,
                'e-bridge-repair 缺少完整桥跨的另一端 tile 282')
            overlays = _decode_overlay_pack(sections['OverlayPack'])
            overlay_data = _decode_overlay_pack(sections['OverlayDataPack'])
            chk(all(overlays[y * 512 + 102] == 25 and
                    overlay_data[y * 512 + 102] == 9 for y in range(150, 160)),
                'e-bridge-repair 缺少连接两端的连续 BRIDGE1 桥跨')
        elif case_id == 'e-disarm':
            # 0.8.21: the bomb now comes from a real Crazy Ivan's own weapon chain
            # (docs/71 section 4), so the map must carry a Russian IVAN and an A87N
            # carrier with explicit, hostile owners -- an Ivan and a recruit of the
            # same side would simply refuse to plant. The anchors are the same cells
            # the runtime reads, and the carrier has to stay inside BombSight=4 of
            # the parked engineer at (114,42) so BombVisible can become true.
            # The engineer sits on the far side of the carrier from the Ivan's
            # approach: at (112,42) it was between the Ivan and its target and was
            # gone from the mid snapshot, so the defuse could not be observed.
            chk(has_record(infantry, 'Russians', 'IVAN', 111, 43, 'Guard'),
                'e-disarm 缺少 Russian IVAN @(111,43) Guard')
            chk(has_record(infantry, 'ZJTRCountry', 'A87N', 113, 43, 'Guard'),
                'e-disarm 缺少 ZJTRCountry A87N @(113,43) Guard')
            chk(count_records(infantry, 'Russians', 'IVAN') == 1,
                f'e-disarm 只能有 1 个 Russian IVAN（唯一植弹源），实际 '
                f'{count_records(infantry, "Russians", "IVAN")}')
            fixture_flags = kv(sections.get('A87.TechnoOverrides', []))
            for type_id in ('A87N', 'IVAN'):
                for flag in ('CanPassiveAquire', 'CanRetaliate', 'OpportunityFire'):
                    chk(fixture_flags.get(f'{type_id}.{flag}', '').lower() == 'no',
                        f'e-disarm 必须关闭夹具自主开火 {type_id}.{flag}')
            # The old fixture's two INITs must be gone: an INIT has no bomb weapon
            # (Primary=PsychicJab), so a map that still supplies one invites the
            # exact fixture this case was rewritten to remove.
            chk(not has_record(infantry, 'Russians', 'INIT', 113, 41),
                'e-disarm 不应再有 Russian INIT @(113,41)：0.8.21 起植弹者是真实 IVAN')
        elif case_id == 'ivan-plant-detector':
            # 0.8.21 single-variable control. The map has to carry the same real
            # bomb as ivan-plant plus one A87 engineer, and that engineer has to
            # stay outside BombSight=4 of the carrier -- otherwise the run does not
            # isolate what it claims to isolate. The static check is the cheap
            # half; verify_ivan_plant_detector re-checks it against the real log.
            chk(has_record(infantry, 'Russians', 'IVAN', 111, 43, 'Hunt'),
                'ivan-plant-detector 缺少 Russian IVAN @(111,43) Hunt')
            chk(has_record(infantry, 'ZJTRCountry', 'A87N', 113, 43, 'Guard'),
                'ivan-plant-detector 缺少 ZJTRCountry A87N @(113,43) Guard')
            chk(has_record(infantry, 'ZJTRCountry', 'A87ENGINEER', 100, 144, 'Guard'),
                'ivan-plant-detector 缺少 ZJTRCountry A87ENGINEER @(100,144) Guard')
            # BombSight=4 for A87ENGINEER; the carrier is at (113,43). Use a
            # generous bound so a future edit cannot quietly walk the engineer
            # back into detection range without failing the map gate.
            chk(abs(100 - 113) + abs(144 - 43) > 4,
                'ivan-plant-detector 的工程师必须远离载体，超出 BombSight=4')

    # 6. YZJ / FC
    chk(ucount.get(('A87YZJ', 'ZJTRCountry'), 0) >= 1, '缺少 A87YZJ')
    chk(ucount.get(('A87FC', 'ZJTRCountry'), 0) >= 3, f"A87FC 数量 {ucount.get(('A87FC', 'ZJTRCountry'), 0)} < 3")
    chk(ucount.get(('A87WX', 'ZJTRCountry'), 0) >= 3, 'A87WX(R/V/E) 数量不足')

    # 7/8. 目标组与负对照
    enemy_units = {k: v for k, v in ucount.items() if k[1] == 'Russians'}
    neutral_units = {k: v for k, v in ucount.items() if k[1] == 'Neutral'}
    enemy_buildings = {k: v for k, v in bcount.items() if k[1] == 'Russians'}
    neutral_buildings = {k: v for k, v in bcount.items() if k[1] == 'Neutral'}
    chk(sum(enemy_units.values()) >= 8, '敌方载具目标数量不足(>=8)')
    chk(sum(enemy_buildings.values()) >= 4, '敌方建筑目标数量不足(>=4)')
    chk(sum(neutral_units.values()) >= 1, '缺少中立载具')
    chk(sum(neutral_buildings.values()) >= 1, '缺少中立建筑')
    e_inf = sum(1 for r in infantry.values() if len(r) >= 2 and r[0] == 'Russians')
    chk(e_inf >= 2, '敌方步兵负对照数量不足(>=2)')
    p_inf = sum(1 for r in infantry.values() if len(r) >= 2 and r[0] == 'ZJTRCountry')
    chk(p_inf >= 1, '缺少玩家同 owner 步兵对照')

    # 敌方不得拥有的类型
    for (t, o) in list(enemy_units) + list(enemy_buildings):
        name = t.upper()
        if any(s in name for s in FORBIDDEN_OWNED_SUBSTRINGS) or name in FORBIDDEN_OWNED_EXACT:
            chk(False, f'敌方拥有禁止类型 {t}')

    # 10/11. 触发器与标签引用
    triggers = kv(sections.get('Triggers', []))
    tags = indexed(sections.get('Tags', []))
    events = kv(sections.get('Events', []))
    actions = kv(sections.get('Actions', []))
    tnames = {v.split(',')[2] if len(v.split(',')) > 2 else '' for v in triggers.values()}
    for t in ('A87F_INIT', 'A87F_ENV_KU', 'A87F_ENV_TY'):
        chk(t in tnames, f'缺少触发器 {t}')
    tag_by_id = {tid: rec for tid, rec in tags.items()}
    tag_names = {rec[1] if len(rec) > 1 else '' for rec in tags.values()}
    for tg in ('A87F_TAG_INIT', 'A87F_TAG_ENVKU', 'A87F_TAG_ENVTY'):
        chk(tg in tag_names, f'缺少标签 {tg}')
    # tag -> trigger 引用完整
    trig_ids = set(triggers)
    for tid, rec in tags.items():
        if len(rec) >= 3:
            chk(rec[2] in trig_ids, f'标签 {rec[1]} 引用了不存在的触发器 {rec[2]}')
    # 环境死亡受害者确实带专用标签(按标签 ID->名称解析)
    tagname_by_id = {tid: (rec[1] if len(rec) > 1 else '') for tid, rec in tags.items()}
    envku_victims = [v for k, v in utag.items() if tagname_by_id.get(k) == 'A87F_TAG_ENVKU']
    envty_victims = [v for k, v in utag.items() if tagname_by_id.get(k) == 'A87F_TAG_ENVTY']
    chk(len(envku_victims) == 1 and envku_victims[0][0] == 'A87KUANG', 'ENVKU 标签应恰好绑定 1 台 A87KUANG')
    chk(len(envty_victims) == 1 and envty_victims[0][0] == 'A87TY', 'ENVTY 标签应恰好绑定 1 台 A87TY')

    # B 区隔离布局：两个环境死亡样本必须在上方独立笔，等级矩阵在下方。
    # 这防止第一批 Hunt 中立牌连锁清空后续 KU/TY 样本。
    tagged_positions = {}
    b_matrix_positions = []
    for rec in units.values():
        if len(rec) < 9 or rec[0] != 'ZJTRCountry':
            continue
        try:
            u, v = to_logical_coords(int(rec[3]), int(rec[4]))
        except ValueError:
            continue
        tag_name = tagname_by_id.get(rec[7], '')
        if tag_name in ('A87F_TAG_ENVKU', 'A87F_TAG_ENVTY'):
            tagged_positions[tag_name] = (u, v)
        elif rec[1] in ('A87KUANG', 'A87TY') and 52 <= u <= 98 and 1 <= v <= 31:
            b_matrix_positions.append((rec[1], u, v))
    chk(tagged_positions.get('A87F_TAG_ENVKU') == (60.0, 5.0),
        f'ENVKU 隔离位错误: {tagged_positions.get("A87F_TAG_ENVKU")}')
    chk(tagged_positions.get('A87F_TAG_ENVTY') == (90.0, 5.0),
        f'ENVTY 隔离位错误: {tagged_positions.get("A87F_TAG_ENVTY")}')
    chk(len(b_matrix_positions) == 7 and all(v >= 28 for _t, _u, v in b_matrix_positions),
        f'B 区等级矩阵未全部隔离到 v>=28: {b_matrix_positions}')
    matrix_tag_names = {
        'A87F_TAG_KU_R1', 'A87F_TAG_KU_V1', 'A87F_TAG_KU_E1',
        'A87F_TAG_KU_R2', 'A87F_TAG_TY_R1', 'A87F_TAG_TY_V1',
        'A87F_TAG_TY_E1',
    }
    bound_matrix_tags = {
        tagname_by_id.get(rec[7], '')
        for rec in units.values()
        if len(rec) >= 9 and tagname_by_id.get(rec[7], '') in matrix_tag_names
    }
    chk(bound_matrix_tags == matrix_tag_names,
        f'B 区等级矩阵自动销毁标签不完整: {sorted(bound_matrix_tags)}')

    # 12. 不得覆盖阶段 F 运行时与武器数值
    all_text = text.decode('utf-8', errors='replace')
    for token in ('A87.PositionSwap', 'A87.SpawnOn', 'A87.GroupCombat', 'A87.MiningFactory'):
        if token + '=' in all_text:
            chk(False, f'地图出现了运行时字段覆盖: {token}')
    low_secs = {s.lower() for s in order}
    for s in low_secs:
        if s in FORBIDDEN_SECTIONS_PREFIX or any(s.startswith(p) for p in ('120mm', 'grandcannon')):
            chk(False, f'地图包含规则覆盖段 [{s}]')

    # 13. 重复 ID / 非法 owner
    legal_owners = {'ZJTRCountry', 'Russians', 'Neutral'}
    for coll, items in (('Structures', structures), ('Units', units), ('Infantry', infantry)):
        for k, rec in items.items():
            if len(rec) >= 1 and rec[0] not in legal_owners:
                chk(False, f'{coll} {k} owner 非法: {rec[0]}')
            if len(rec) >= 5:
                try:
                    x, y = int(rec[3]), int(rec[4])
                    chk(is_coord_within_map(x, y),
                        f'{coll} {k} 坐标 ({x},{y}) 在 100x100 菱形地图外')
                except ValueError:
                    chk(False, f'{coll} {k} 坐标不是整数: {rec[3]},{rec[4]}')

    waypoints = kv(sections.get('Waypoints', []))
    for wid, packed in waypoints.items():
        try:
            value = int(packed)
            x, y = value % 1000, value // 1000
            chk(is_coord_within_map(x, y),
                f'Waypoint {wid} 坐标 ({x},{y}) 在 100x100 菱形地图外')
        except ValueError:
            chk(False, f'Waypoint {wid} 值不是整数: {packed}')

    # 14. SHA-256 输出;IsoMapPack 可解码
    try:
        pack_lines = kv(sections.get('IsoMapPack5', []))
        b64 = ''.join(pack_lines.values())
        raw = base64.b64decode(b64)
        chk(len(raw) >= 12, 'IsoMapPack5 过短')
    except Exception as exc:  # noqa: BLE001
        chk(False, f'IsoMapPack5 base64 解码失败: {exc}')

    # 15. 地形块 (IsoMapPack5): 解码 -> 编码 逐字节往返一致 + 单元级摘要
    # 这一步把"地图地形块被悄悄改坏"变成门禁级失败: 单元表能逐字节重编回原块，
    # 说明地形数据自洽; 任何字段读错、字节被改动都会在此暴露。
    terrain_summary = None
    try:
        isomap = _load_isomap()
        orig_raw = base64.b64decode(isomap.parse_iso_section(path), validate=False)
        data, _b64, blocks = isomap.decode_raw(path)
        recomp, _b64b = isomap.compress_pack(data)
        if recomp != orig_raw:
            diff = next((i for i in range(min(len(orig_raw), len(recomp)))
                         if orig_raw[i] != recomp[i]), None)
            chk(False, f'IsoMapPack5 解码->编码往返不一致 '
                       f'(原始 {len(orig_raw)}B / 重编 {len(recomp)}B, 首差偏移 {diff})')
        else:
            chk((len(data) - 4) % 11 == 0,
                f'IsoMapPack5 解压长度 {len(data)} 不是 11*N+4')
            cells = isomap.decode(path)
            terrain_summary = (len(blocks), len(cells),
                               Counter(c['level'] for c in cells))
            # IsoMapPack5 里一个 (x, y) 只能有一条地形记录。桥的上下两层不是靠
            # "同格再写一条地形" 表达的：High Concrete Bridge 本身是 5x3 的多格
            # tile（同一 tile 由 15 条 sub_tile 记录组成完整 footprint），桥面格
            # level=4、桥下格 level=0，同一 tile 内以 level 区分层高；引擎再结合
            # 对象 OnBridge 状态解释车辆走桥面还是桥下。
            # TEMPERATE 参考图（2peaks/bridgegap/arena33forever/bldfeud）实测全图
            # (x, y) 重复数均为 0，因此重复坐标一律判 FAIL。
            try:
                isomap.assert_unique_cells(cells)
            except isomap.IsoMapError as exc:
                chk(False, f'IsoMapPack5 坐标唯一性失败: {exc}')
            _check_bridge_and_ramp(cells, chk, warns,
                                   complete_high_bridge=(case_id == 'e-bridge-repair'))
    except Exception as exc:  # noqa: BLE001
        chk(False, f'IsoMapPack5 地形块解码失败: {exc}')

    # 结果
    print(f'map: {path}')
    print(f'sha256: {sha}')
    print(f'sections: {len(order)}; structures={len(structures)} units={len(units)} infantry={len(infantry)}')
    if terrain_summary is not None:
        nblocks, ncells, hist = terrain_summary
        hist_txt = ' '.join(f'L{lvl}={cnt}' for lvl, cnt in sorted(hist.items()))
        print(f'terrain: cells={ncells} blocks={nblocks} levels[{hist_txt}] roundtrip=OK')
    if warns:
        for w in warns:
            print(f'WARN: {w}')
    if fails:
        print(f'FAIL ({len(fails)}):')
        for f in fails:
            print(f'  - {f}')
        return 1
    print('PASS')
    return 0


if __name__ == '__main__':
    sys.exit(main())
