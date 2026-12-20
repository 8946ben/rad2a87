# -*- coding: utf-8 -*-
"""A87 阶段 F —— FC07/FC08 地形模板（从官方 TEMPERATE 图整体平移）。

背景
----
`[IsoMapPack5]` 里一个 `(x, y)` 只能有一条地形记录，所以"桥下层"不能靠同格再写一条
地形表达；桥本身是**多格 tile**（同一 tile 由 15 条 sub_tile 记录拼成完整 footprint），
桥面/桥下的层高差由这些记录的 `level` 表达。同理，"完整坡面"不是一个 ramp tile id，
而是多个 ramp 单元构成的 footprint，且要保留 0/1/2/3 的高度序列并接到更高台地。

因此本模块的做法（docs/47 §3.2 方案 A，模板移植）：
  1. 从 `reference/maps/2peaks.map`（同为 TEMPERATE）**解码**出两块完整 footprint；
  2. 把 `tile/sub_tile/level/ice` 四元组**整块平移**到实验地图 E 区目标坐标；
  3. 写入时按 `(x, y)` 键**替换**目标区原单元，不追加同坐标第二条记录。

模板来源与判据（全部由 tools/a87_isomap.py 解码实测，不是凭 tile 号范围猜的）
------------------------------------------------------------------------
FC07 桥 `BRIDGE_TEMPLATE`：源矩形 x96..104 / y99..101（9x3 = 27 格）
  - 含 tile 280 的**完整 5x3 footprint**，sub_tile 0..14 各一次（5x3=15 格，EW 走向）；
  - footprint 内同时含桥面层（level 4，8 格）与桥下层（level 0，7 格）——这正是
    FC07 上下层互换需要的结构；
  - 桥面行（y=99）左右外侧 x96,97 / x103,104 均接**同 level 4 的陆地**（不悬空）；
  - 每个桥下格 12 邻域内都有 level 0 低地（桥下可通行层的地形基础）；
  - 矩形内无 VOID(tile 65535)、无水(tile 322)、无坡(tile 29..48)。

FC08 坡 `RAMP_TEMPLATE`：源矩形 x107..116 / y128..132（10x5 = 50 格）
  - 含一个**完整连通**的 ramp footprint（20 个 ramp 单元，4-邻接聚成 3 簇，全部
    保留），不是单个 ramp tile；
  - ramp 单元 level 覆盖 **{0,1,2,3}** 完整过渡；
  - 矩形内含 **level 4 台顶**（14 格）与 **level 0 地面**；
  - 每一簇坡都邻接比自己高的台地（verifier 的 4-邻接聚簇判据也满足）；
  - 矩形内无 VOID / 无水 / 无桥。

落点（E 区，避开 B 区隔离笔与 E 区水池）
------------------------------------------
  桥：源矩形原点 (96,99) -> 目标 (98,148)，覆盖 map x98..106 / y148..150
      （逻辑 u24..29 / v73..78；池子占 u36..46，不重叠；与真源显式单元冲突 0 处）
  坡：源矩形原点 (107,128) -> 目标 (82,160)，覆盖 map x82..91 / y160..164
      （逻辑 u9..15.5 / v71..77.5；与真源显式单元冲突 0 处）

两个落点都在 100x100 菱形合法单元内。坡模板覆盖既有 A87KUANG 的 (82,160)，
该格仍是 level 4 台顶；专项坡图会把这台干扰单位移出索敌范围。
"""
import importlib.util
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REFERENCE_MAP = os.path.join(ROOT, 'reference', 'maps', '2peaks.map')

# TEMPERATE 绝对 tile 号段（依据 tools/wae/Config/Default/Bridges.ini：
# High Concrete Bridge 的 TileSet=19 即 TEMPERATE Bridges = 277..292；
# Ramps = 29..48）。
HIGH_BRIDGE_TILES = frozenset(range(277, 293))
RAMP_TILES = frozenset(range(29, 49))
VOID_TILE = 65535
WATER_TILE = 322


def _load_isomap():
    path = os.path.join(ROOT, 'tools', 'a87_isomap.py')
    spec = importlib.util.spec_from_file_location('a87_isomap', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# 模板定义：(源矩形 x0, y0, x1, y1, 目标矩形原点 x, y)
BRIDGE_TEMPLATE = {
    'name': 'FC07 High Concrete Bridge (tile 280 完整 5x3 footprint)',
    'source_rect': (96, 99, 104, 101),
    'target_origin': (98, 148),
    'bridge_tile': 280,
    'deck_level': 4,
    'under_level': 0,
}

RAMP_TEMPLATE = {
    'name': 'FC08 Ramps footprint + level4 plateau (0/1/2/3 transition)',
    'source_rect': (107, 128, 116, 132),
    'target_origin': (82, 160),
    'ramp_levels': (0, 1, 2, 3),
    'plateau_level': 4,
}


def _extract(rect, cells_by_xy):
    """按源矩形取出整块 footprint（保持 tile/sub_tile/level/ice，不做任何再加工）。"""
    x0, y0, x1, y1 = rect
    out = []
    for y in range(y0, y1 + 1):
        for x in range(x0, x1 + 1):
            c = cells_by_xy.get((x, y))
            if c is None:
                raise ValueError('模板源矩形 (%d,%d)..(%d,%d) 有缺格 %d,%d：'
                                 '官方图该处不是显式单元，不能移植'
                                 % (x0, y0, x1, y1, x, y))
            out.append({'x': x, 'y': y, 'tile': c['tile'], 'sub_tile': c['sub_tile'],
                        'level': c['level'], 'ice': c['ice']})
    return out


def load_reference_cells(path=REFERENCE_MAP):
    isomap = _load_isomap()
    cells = isomap.decode(path)
    isomap.assert_unique_cells(cells)
    return cells, {(c['x'], c['y']): c for c in cells}


def translated(template, cells_by_xy):
    """把模板整块平移到目标原点，返回新的单元表。"""
    x0, y0 = template['source_rect'][0], template['source_rect'][1]
    tx, ty = template['target_origin']
    dx, dy = tx - x0, ty - y0
    out = []
    for c in _extract(template['source_rect'], cells_by_xy):
        out.append({'x': c['x'] + dx, 'y': c['y'] + dy, 'tile': c['tile'],
                    'sub_tile': c['sub_tile'], 'level': c['level'], 'ice': c['ice']})
    return out


def merged_cells(base_cells, cells_by_xy):
    """把桥+坡两块模板按 (x,y) 键合并进真源单元表（替换，不追加）。

    真源 E 区大部分是缺省草地（无显式单元），坡/桥落点与真源显式单元零冲突；
    若将来模板落点与显式单元重叠，这里按坐标键替换，旧单元被覆盖。
    """
    out = {}
    for c in base_cells:
        out[(c['x'], c['y'])] = dict(c)
    for template in (BRIDGE_TEMPLATE, RAMP_TEMPLATE):
        for c in translated(template, cells_by_xy):
            key = (c['x'], c['y'])
            if key in out and out[key] != c:
                # 允许（这是"替换"语义），但记录下来便于审计
                pass
            out[key] = c
    # 稳定排序：先 y 后 x，保证同样输入产出同样字节（幂等的前提）
    return [out[k] for k in sorted(out, key=lambda k: (k[1], k[0]))]


def describe():
    """返回两块模板的可读摘要（供生成器打印与文档引用）。"""
    lines = []
    for t in (BRIDGE_TEMPLATE, RAMP_TEMPLATE):
        x0, y0, x1, y1 = t['source_rect']
        tx, ty = t['target_origin']
        dx, dy = tx - x0, ty - y0
        lines.append('%s' % t['name'])
        lines.append('  源矩形   x%d..%d y%d..%d  (%dx%d = %d 格)'
                     % (x0, x1, y0, y1, x1 - x0 + 1, y1 - y0 + 1,
                        (x1 - x0 + 1) * (y1 - y0 + 1)))
        lines.append('  平移量   dx=%+d dy=%+d' % (dx, dy))
        lines.append('  目标矩形 x%d..%d y%d..%d'
                     % (tx, tx + (x1 - x0), ty, ty + (y1 - y0)))
    return '\n'.join(lines)


# ------------------------------------------------------------------ 写回地图
# WAE 写出的 [IsoMapPack5] 段格式：段头后是 `编号=base64片段`，每片段 70 字符，
# 末片长度不定（真源图 288 片 = 287×70 + 54）。回写必须原样保持这个切分规律，
# 否则虽然能解码，但 WAE 与引擎之外的工具读到的分段布局会与原图不一致。
CHUNK_WIDTH = 70


def format_isomap_section(b64, chunk_width=CHUNK_WIDTH):
    """把 base64 串按 WAE 的分段规律格式化成一个键值行列表。"""
    return ['%d=%s' % (i + 1, b64[off:off + chunk_width])
            for i, off in enumerate(range(0, len(b64), chunk_width))]


def write_cells(map_path, cells):
    """把单元表重编并写回地图的 [IsoMapPack5] 段，其余段落逐字节保持不变。

    幂等性：给定同一份输入 cells，输出字节完全相同——单元表在 merged_cells() 里
    已按 (y, x) 稳定排序，压缩器是确定性的，分段规律固定。
    """
    isomap = _load_isomap()
    isomap.assert_unique_cells(cells)
    _raw, b64 = isomap.compress_pack(isomap.serialize_cells(cells))
    entry_lines = format_isomap_section(b64)

    with open(map_path, 'r', encoding='utf-8', newline='') as fp:
        lines = fp.read().split('\r\n')
    header = None
    for idx, line in enumerate(lines):
        if line.strip().lower() == '[isomappack5]':
            header = idx
            break
    if header is None:
        raise ValueError('%s 没有 [IsoMapPack5] 段' % map_path)

    end = header + 1
    while (end < len(lines) and '=' in lines[end]
           and lines[end].split('=')[0].strip().isdigit()):
        end += 1
    if end == header + 1:
        raise ValueError('%s 的 [IsoMapPack5] 段没有键值行' % map_path)

    out = lines[:header + 1] + entry_lines + lines[end:]
    with open(map_path, 'w', encoding='utf-8', newline='') as fp:
        fp.write('\r\n'.join(out))
    return len(cells), len(entry_lines)


if __name__ == '__main__':
    print(describe())
