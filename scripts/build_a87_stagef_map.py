# -*- coding: utf-8 -*-
"""阶段 F 实验地图 A87_STAGEF_LAB.map 的 MCP 建图驱动。

前置:WAE 已打开 maps/testing/A87_STAGEF_LAB.map,MCP 服务器 127.0.0.1:7743 在线。

用法:
  python scripts/build_a87_stagef_map.py terrain   # 水道/岛屿/桥面占位前的水域
  python scripts/build_a87_stagef_map.py fc-terrain # FC07/FC08 桥+坡地形(离线,可重复)
  python scripts/build_a87_stagef_map.py probe     # 桥/坡候选块探测(临时,验证后删)
  python scripts/build_a87_stagef_map.py objects   # A~F 全部对象
  python scripts/build_a87_stagef_map.py triggers  # 触发器/标签(环境死亡+初始化)
  python scripts/build_a87_stagef_map.py verify    # validate_map + 对象清单
"""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import wae_mcp as m  # noqa: E402

# 真源实验地图（fc-terrain 阶段直接改写它的 [IsoMapPack5] 段）
SOURCE_MAP = os.path.join(ROOT, 'maps', 'testing', 'A87_STAGEF_LAB.map')

IDA = 100  # 自增请求 id


def call(tool, args=None, retry=2):
    global IDA
    IDA += 1
    payload = {'jsonrpc': '2.0', 'id': IDA, 'method': 'tools/call',
               'params': {'name': tool, 'arguments': args or {}}}
    last = None
    for i in range(retry + 1):
        status, headers, body = m.post(payload, None)
        if status != 200:
            last = RuntimeError(f'{tool}: HTTP {status} {body[:400]}')
            time.sleep(1.0)
            continue
        resp = m.parse_sse(body) if 'event-stream' in str(headers) else json.loads(body)
        result = m.extract_result(resp)
        if isinstance(result, dict) and 'ERROR' in result:
            last = RuntimeError(f'{tool}: {json.dumps(result["ERROR"], ensure_ascii=False)[:400]}')
            time.sleep(1.0)
            continue
        return result
    raise last


# ---------------------------------------------------------------- 布局常量
# 全图 100x100,可用区 1..98。三条 3 格宽水道把地图切成六区。
V_X = (49, 51)       # 垂直水道 x 范围
H1_Y = (32, 34)      # 上水平水道 y 范围
H2_Y = (65, 67)      # 下水平水道 y 范围
WATER_TILE = 314 + 8  # 1x1 无岩石水块(tileset Water, start=314)

# 桥面通道(5 格宽):deck 为水道内的桥面格
PASSAGES = {
    'AB': {'deck': ('x', 49, 51, 15, 19)},   # 跨垂直水道(东西向)
    'AC': {'deck': ('y', 32, 34, 21, 25)},   # 跨上水道(南北向)
    'BD': {'deck': ('y', 32, 34, 74, 78)},
    'CE': {'deck': ('y', 65, 67, 21, 25)},
    'DF': {'deck': ('y', 65, 67, 74, 78)},
    'EF': {'deck': ('x', 49, 51, 79, 83)},
}

ZONES = {
    'A': (1, 1, 48, 31),     # 生产与素材
    'B': (52, 1, 98, 31),    # 死亡生成
    'C': (1, 35, 48, 64),    # 击杀生成
    'D': (52, 35, 98, 64),   # 平地互换
    'E': (1, 68, 48, 98),    # 地形互换
    'F': (52, 68, 98, 98),   # 连锁/压力
}

E_POND = (36, 72, 46, 82)   # E 区内部水池(岸边/水陆用)
E_PLATEAU = (8, 74, 14, 80)  # E 区高台(斜坡边缘用),高度 2
ISLAND = (50, 2)             # 垂直水道顶部哨兵岛(1x1 草地)
# B 区环境死亡样本隔离水带：上方左右两个封闭陆地笔分别放 KU/TY；
# v=10..26 把 Hunt 中立牌与 v=28 的等级矩阵永久隔开。
B_ENV_H_WATER = (52, 10, 98, 26)
B_ENV_V_WATER = (73, 1, 80, 9)
B_ENV_CLIFF_PENS = ((53, 1, 67, 10), (83, 1, 97, 10))


def to_map_coords(u, v):
    """屏幕直角布局坐标 -> RA2/WAE 菱形单元坐标。"""
    return u + v, 100 - u + v


def map_cells(logical_cells):
    return [to_map_coords(u, v) for (u, v) in logical_cells]


def iter_valid_map_cells(width=100):
    """遍历 WAE 100x100 菱形地图的全部 20,000 个合法单元。"""
    for y in range(1, width * 2):
        if y <= width:
            min_x, max_x = width + 1 - y, width - 1 + y
        else:
            min_x, max_x = y - width + 1, width * 3 - y
        for x in range(min_x, max_x + 1):
            yield x, y


def to_logical_coords(x, y, width=100):
    """RA2/WAE 菱形单元坐标 -> 屏幕布局坐标；结果可含 .5 半格。"""
    return (x - y + width) / 2.0, (x + y - width) / 2.0


def logical_rect_cells(x0, y0, x1, y1):
    return [
        (x, y)
        for (x, y) in iter_valid_map_cells()
        for (u, v) in (to_logical_coords(x, y),)
        if x0 <= u <= x1 and y0 <= v <= y1
    ]


def set_terrain_batched(cells, tile_index, sub_tile_index=0, batch_size=1000):
    """分批写地形，避免 MCP 对超大 affectedCells 响应的截断/漏写。"""
    for offset in range(0, len(cells), batch_size):
        batch = cells[offset:offset + batch_size]
        call('set_cells_terrain', {
            'cells': [{'x': x, 'y': y} for (x, y) in batch],
            'tileIndex': tile_index,
            'subTileIndex': sub_tile_index,
        })


def cells_of_rect(x0, y0, x1, y1):
    return [(x, y) for y in range(y0, y1 + 1) for x in range(x0, x1 + 1)]


# ---------------------------------------------------------------- 地形
def phase_terrain():
    # 先把完整 98x98 可用布局恢复为平地，清掉早期错误地把直角坐标
    # 直接传给 WAE 后留在菱形地图上半部的斜向水带。
    ground = list(iter_valid_map_cells())
    set_terrain_batched(ground, 0)
    print(f'ground cells reset: {len(ground)}')

    water = []
    island_map = to_map_coords(*ISLAND)
    for x, y in iter_valid_map_cells():
        u, v = to_logical_coords(x, y)
        is_water = (
            (V_X[0] <= u <= V_X[1] and 1 <= v <= 98)
            or (H1_Y[0] <= v <= H1_Y[1] and 1 <= u <= 98)
            or (H2_Y[0] <= v <= H2_Y[1] and 1 <= u <= 98)
            or (E_POND[0] <= u <= E_POND[2] and E_POND[1] <= v <= E_POND[3])
            or (B_ENV_H_WATER[0] <= u <= B_ENV_H_WATER[2]
                and B_ENV_H_WATER[1] <= v <= B_ENV_H_WATER[3])
            or (B_ENV_V_WATER[0] <= u <= B_ENV_V_WATER[2]
                and B_ENV_V_WATER[1] <= v <= B_ENV_V_WATER[3])
        )
        if is_water and (x, y) != island_map:
            water.append((x, y))
    set_terrain_batched(water, WATER_TILE)
    print(f'water cells: {len(water)}')

    # 哨兵岛:1x1 草地(Lat Grass start=0)
    island_x, island_y = island_map
    set_terrain_batched([(island_x, island_y)], 0)

    # E 区高台:草地(高度方案推迟到 polish 阶段用 CliffSet 处理)
    plat = logical_rect_cells(*E_PLATEAU)
    set_terrain_batched(plat, 0)
    print(f'plateau cells (flat grass for now): {len(plat)}')

    # Water/322 在当前 theater 的实际属性是 land+naval 均可通行，视觉水面不能
    # 隔离 Hunt 单位。用封闭 CliffSet 圈住两个环境死亡样本，靠 4 级高差形成
    # 引擎级不可通行边界。路径顶点故意比样本活动区外扩 1 格。
    for seed, (u0, v0, u1, v1) in enumerate(B_ENV_CLIFF_PENS, start=87):
        vertices = [(u0, v0), (u1, v0), (u1, v1), (u0, v1)]
        call('draw_connected_tiles', {
            'connectedTileTypeName': 'CliffSet',
            'path': [{'x': x, 'y': y} for x, y in map_cells(vertices)],
            'side': 'Front',
            'randomSeed': seed,
            'extraHeight': 0,
            'closed': True,
        })
    print(f'closed cliff pens: {len(B_ENV_CLIFF_PENS)}')


def phase_fc_terrain():
    """FC07/FC08 地形：把官方 TEMPERATE 图的完整桥/坡 footprint 整块平移到 E 区。

    这一阶段是**离线**的（不需要 WAE / MCP 在线）：它直接重写实验地图的
    [IsoMapPack5] 段，其余段落逐字节保持不变，因此可重复运行且幂等。

    为什么必须移植整块而不是摆单个 tile（docs/47 §3.2/§4.2）：
      - High Concrete Bridge 是 5x3 的**多格 tile**，由同一 tile 的 15 条 sub_tile
        记录拼成完整 footprint，桥面(level 4)与桥下(level 0)由这些记录的 level
        表达；只写一个 tile 号或拆散 sub_tile 都不是合法桥。
      - 完整坡面是多格 ramp footprint 且必须保留 0/1/2/3 高度序列并接到更高台地。

    写入按 (x, y) 键替换目标区原单元，不追加同坐标第二条记录——IsoMapPack5 里
    一个 (x, y) 只能有一条地形记录（assert_unique_cells 会在写前拦下重复）。
    """
    import a87_stagef_terrain as T

    print(T.describe())
    isomap = T._load_isomap()
    cells = isomap.decode(SOURCE_MAP)
    before = len(cells)
    ref_cells, ref_by_xy = T.load_reference_cells()

    merged = T.merged_cells(cells, ref_by_xy)
    isomap.assert_unique_cells(merged)

    # 落点审计：不得越出菱形；对象重叠由专项图生成器显式处理。
    valid = set(isomap.iter_valid_map_cells())
    base = {(c['x'], c['y']): c for c in cells}
    for template in (T.BRIDGE_TEMPLATE, T.RAMP_TEMPLATE):
        block = T.translated(template, ref_by_xy)
        bad = [(c['x'], c['y']) for c in block if (c['x'], c['y']) not in valid]
        if bad:
            raise RuntimeError('%s 落点越出 100x100 菱形: %s' % (template['name'], bad[:5]))
        replaced = [c for c in block if (c['x'], c['y']) in base]
        print('  落点 %s: %d 格，覆盖既有显式单元 %d 处'
              % (template['name'], len(block), len(replaced)))

    n_cells, n_chunks = T.write_cells(SOURCE_MAP, merged)
    print('cells: %d -> %d；[IsoMapPack5] 片段 %d' % (before, n_cells, n_chunks))
    print('写入完成: %s' % SOURCE_MAP)

    # 立刻自证：往返一致 + 坐标唯一 + 桥/坡结构仍在
    data, _b64, blocks = isomap.decode_raw(SOURCE_MAP)
    recomp, _b2 = isomap.compress_pack(data)
    import base64 as _b64mod
    orig = _b64mod.b64decode(isomap.parse_iso_section(SOURCE_MAP), validate=False)
    if recomp != orig:
        raise RuntimeError('写回后 IsoMapPack5 解码->编码往返不一致')
    check = isomap.decode(SOURCE_MAP)
    isomap.assert_unique_cells(check)
    print('自证 OK: blocks=%d 往返逐字节一致 坐标唯一' % len(blocks))


def phase_probe():
    jobs = []
    # Bridges tileset start=277,16 块:每块隔 4 格横排
    for i in range(16):
        jobs.append({'x': 2 + i * 3, 'y': 26, 'tileSetName': 'Bridges',
                     'tileIndexInTileSet': i, 'brushSize': 1, 'autoLAT': False})
    # Wood Bridges start=821,16 块
    for i in range(16):
        jobs.append({'x': 2 + i * 3, 'y': 29, 'tileSetName': 'Wood Bridges',
                     'tileIndexInTileSet': i, 'brushSize': 1, 'autoLAT': False})
    # Ramps start=29,20 块(铺在高台边)
    for i in range(10):
        jobs.append({'x': 2 + i * 3, 'y': 23, 'tileSetName': 'Ramps',
                     'tileIndexInTileSet': i, 'brushSize': 1, 'autoLAT': False})
    for j in jobs:
        try:
            call('place_terrain_tile', j)
        except RuntimeError as exc:
            print('skip', j['tileSetName'], j['tileIndexInTileSet'], exc)
    print('probe tiles placed (A 区 y=23/26/29 探测带)')


# ---------------------------------------------------------------- 对象
def V(name, owner, x, y, **kw):
    d = {'vehicleTypeName': name, 'ownerName': owner, 'x': x, 'y': y}
    d.update(kw)
    return ('place_vehicle', d)


def I(name, owner, x, y, **kw):
    d = {'infantryTypeName': name, 'ownerName': owner, 'x': x, 'y': y}
    d.update(kw)
    return ('place_infantry', d)


def B(name, owner, x, y, **kw):
    d = {'buildingTypeName': name, 'ownerName': owner, 'x': x, 'y': y}
    d.update(kw)
    return ('place_building', d)


def object_jobs():
    jobs = []
    P, R, N = 'ZJTRCountry', 'Russians', 'Neutral'

    # ---- A 区:玩家全套前置建筑 + 出厂观察区 + 校准单位
    jobs += [
        B('A87BASE', P, 6, 4),
        B('A87POWER', P, 12, 4), B('A87POWER', P, 15, 4), B('A87POWER', P, 18, 4),
        B('A87BARR', P, 22, 4),
        B('A87GARA', P, 27, 4),
        B('A87RADAR', P, 34, 4),
        B('A87LIBR', P, 38, 4),
        B('A87REPA', P, 42, 4),
        V('A87WX', P, 12, 12),          # 视觉校准用预置万象
        I('A87N', P, 15, 12),           # 预置新兵(素材对照)
    ]

    # ---- B 区:处决位 + 环境死亡受害者 + KU/TY 等级矩阵
    jobs += [
        B('ATESLA', R, 54, 3),                     # 处决塔(电力来自 C 区俄 APOW)
        B('APOW', R, 58, 2),                       # 处决位专用电(隔离)
        V('A87KUANG', P, 60, 14, properties={'mission': 'Guard', 'attachedTag': 'A87F_TAG_ENVKU'}),   # 环境死亡 KU(Rookie)
        V('A87TY', P, 66, 14, properties={'mission': 'Guard', 'attachedTag': 'A87F_TAG_ENVTY'}),      # 环境死亡 TY(Rookie)
        V('A87KUANG', P, 60, 18, properties={'mission': 'Guard'}),
        V('A87KUANG', P, 63, 18, properties={'mission': 'Guard', 'veterancy': 50}),
        V('A87KUANG', P, 66, 18, properties={'mission': 'Guard', 'veterancy': 100}),
        V('A87KUANG', P, 69, 18, properties={'mission': 'Guard'}),   # 备用新兵
        V('A87TY', P, 60, 22, properties={'mission': 'Guard'}),
        V('A87TY', P, 63, 22, properties={'mission': 'Guard', 'veterancy': 50}),
        V('A87TY', P, 66, 22, properties={'mission': 'Guard', 'veterancy': 100}),
    ]

    # ---- C 区:攻击者 + 目标组
    jobs += [
        V('A87WX', P, 4, 38, properties={'mission': 'Guard'}),
        V('A87WX', P, 4, 41, properties={'mission': 'Guard', 'veterancy': 50}),
        V('A87WX', P, 4, 44, properties={'mission': 'Guard', 'veterancy': 100}),
        V('A87WX', P, 7, 38, properties={'mission': 'Guard'}),       # 多 victim 备用
        V('A87YZJ', P, 4, 48, properties={'mission': 'Guard'}),
        # 敌方低血载具 R/V/E
        V('MTNK', R, 20, 38, properties={'mission': 'Sleep', 'health': 64}),
        V('MTNK', R, 24, 38, properties={'mission': 'Sleep', 'health': 64, 'veterancy': 50}),
        V('MTNK', R, 28, 38, properties={'mission': 'Sleep', 'health': 64, 'veterancy': 100}),
        # 敌方低血建筑 R/V/E(兼处决塔电力)
        B('APOW', R, 20, 42, properties={'health': 64}),
        B('APOW', R, 24, 42, properties={'health': 64}),
        B('APOW', R, 28, 42, properties={'health': 64}),
        # 中立载具/建筑
        V('MTNK', N, 20, 47, properties={'mission': 'Sleep', 'health': 64}),
        B('GASAND', N, 24, 47, properties={'health': 64}),
        # 敌方步兵负对照
        I('INIT', R, 36, 38, properties={'mission': 'Sleep', 'health': 64}),
        I('INIT', R, 39, 38, properties={'mission': 'Sleep', 'health': 64}),
        # 玩家同 owner 对照
        I('A87N', P, 36, 44, properties={'health': 64}),
        # 多 victim 密集组(5 台,一格一台)
        V('MTNK', R, 44, 38, properties={'mission': 'Sleep', 'health': 32}),
        V('MTNK', R, 45, 38, properties={'mission': 'Sleep', 'health': 32}),
        V('MTNK', R, 46, 38, properties={'mission': 'Sleep', 'health': 32}),
        V('MTNK', R, 44, 39, properties={'mission': 'Sleep', 'health': 32}),
        V('MTNK', R, 45, 39, properties={'mission': 'Sleep', 'health': 32}),
    ]

    # ---- D 区:繁川平地互换
    jobs += [
        V('A87FC', P, 54, 38), V('A87FC', P, 57, 38), V('A87FC', P, 60, 38),
        V('MTNK', R, 54, 44, properties={'mission': 'Sleep'}),
        I('INIT', R, 58, 44, properties={'mission': 'Sleep'}),
        B('APOW', R, 54, 48),
        V('ZEP', R, 62, 44, properties={'mission': 'Sleep'}),
        V('A87KC', P, 66, 44, properties={'mission': 'Guard'}),
        V('APC', R, 70, 44, properties={'mission': 'Sleep'}),
    ]

    # ---- E 区:地形互换
    jobs += [
        V('A87FC', P, 4, 72), V('A87FC', P, 4, 76),
        V('A87KUANG', P, 11, 71, properties={'mission': 'Guard'}),    # 高台上
        V('MTNK', R, 17, 74, properties={'mission': 'Sleep'}),        # 高台下
        V('HORV', R, 40, 77, properties={'mission': 'Sleep'}),        # 池中水生
        V('MTNK', R, 33, 77, properties={'mission': 'Sleep'}),        # 池边陆地
        B('APOW', R, 16, 88),                                          # 建筑紧邻落点
        V('MTNK', R, 20, 89, properties={'mission': 'Sleep'}),
    ]

    # ---- F 区:连锁/压力
    f_jobs = [
        V('A87KUANG', P, 54, 72, properties={'mission': 'Guard'}),    # 万象目标
        V('A87TY', P, 58, 72, properties={'mission': 'Guard'}),       # 鱼子酱目标
    ]
    # 批量 20 台(Rookie):网格 5x4
    n = 0
    for gy in range(76, 80):
        for gx in range(54, 74, 1):
            if n >= 20:
                break
            t = 'A87KUANG' if n % 2 == 0 else 'A87TY'
            f_jobs.append(V(t, P, gx, gy, properties={'mission': 'Sleep'}))
            n += 1
    jobs += f_jobs

    # ---- 哨兵(防敌方全灭自动结算):水道顶部岛上,Sleep,不可达
    jobs.append(V('MTNK', R, ISLAND[0], ISLAND[1], properties={'mission': 'Sleep'}))

    return jobs


def phase_objects():
    jobs = object_jobs()
    fail = 0
    for i, (tool, args) in enumerate(jobs):
        try:
            call(tool, args)
        except RuntimeError as exc:
            fail += 1
            print(f'[{i + 1}/{len(jobs)}] FAIL {exc}')
        if (i + 1) % 20 == 0:
            print(f'... {i + 1}/{len(jobs)}')
    print(f'objects done: {len(jobs)} jobs, {fail} failures')


# ---------------------------------------------------------------- 触发器
def phase_triggers():
    defs = call('get_scripting_definitions')

    def find_def(coll, name):
        for d in defs[coll]:
            if d.get('name', '').lower() == name.lower():
                return d
        raise KeyError(f'{coll}:{name}')

    ev_elapsed = find_def('triggerEvents', 'Elapsed Time')
    ev_selected = find_def('triggerEvents', 'Selected by Player')
    ac_reveal = find_def('triggerActions', 'Reveal All Map')
    ac_destroy = find_def('triggerActions', 'Destroy Attached Object')

    def used_params(d):
        """返回事件/动作的已启用参数索引列表。"""
        out = {}
        for p in d.get('parameters', []):
            if p.get('isUsed') and not p.get('isHardcoded'):
                out[p.get('index')] = p
        return out

    print('Elapsed Time params:', {k: v.get('type') for k, v in used_params(ev_elapsed).items()})
    print('Selected params:', {k: v.get('type') for k, v in used_params(ev_selected).items()})
    print('Reveal params:', {k: v.get('type') for k, v in used_params(ac_reveal).items()})
    print('DestroyAttached params:', {k: v.get('type') for k, v in used_params(ac_destroy).items()})

    def ev(d, params):
        return {'eventId': d['id'],
                'parameters': [{'index': k, 'value': str(v)} for k, v in params.items()]}

    def ac(d, params):
        return {'actionId': d['id'],
                'parameters': [{'index': k, 'value': str(v)} for k, v in params.items()]}

    # 参数取值:已启用参数里挑第一个可用索引,按类型给默认值
    def first_param_index(d):
        up = used_params(d)
        return min(up) if up else None

    request = {'creates': {'triggers': [], 'tags': []}}

    # A87F_INIT: Elapsed Time 1 -> Reveal All Map
    request['creates']['triggers'].append({
        'temporaryKey': 't-init',
        'value': {
            'name': 'A87F_INIT',
            'houseType': 'ZJTRCountry',
            'disabled': False, 'easy': True, 'normal': True, 'hard': True,
            'events': [ev(ev_elapsed, {first_param_index(ev_elapsed): 1})],
            'actions': [ac(ac_reveal, {first_param_index(ac_reveal): 0})],
        }})
    request['creates']['tags'].append({
        'temporaryKey': 'tag-init',
        'value': {'name': 'A87F_TAG_INIT', 'repeating': 0,
                  'trigger': {'kind': 'Trigger', 'temporaryKey': 't-init'}}})

    for key, tname, tgname in (('ku', 'A87F_ENV_KU', 'A87F_TAG_ENVKU'),
                               ('ty', 'A87F_ENV_TY', 'A87F_TAG_ENVTY')):
        request['creates']['triggers'].append({
            'temporaryKey': f't-env-{key}',
            'value': {
                'name': tname,
                'houseType': 'ZJTRCountry',
                'disabled': False, 'easy': True, 'normal': True, 'hard': True,
                'events': [ev(ev_selected, {first_param_index(ev_selected): 0})],
                'actions': [ac(ac_destroy, {first_param_index(ac_destroy): 0})],
            }})
        request['creates']['tags'].append({
            'temporaryKey': f'tag-env-{key}',
            'value': {'name': tgname, 'repeating': 0,
                      'trigger': {'kind': 'Trigger', 'temporaryKey': f't-env-{key}'}}})

    vres = call('validate_scripting_changes', {'request': request})
    print('validate:', json.dumps(vres, ensure_ascii=False)[:800])
    ares = call('apply_scripting_changes', {'request': request})
    print('apply:', json.dumps(ares, ensure_ascii=False)[:1200])


def phase_verify():
    vres = call('validate_map')
    print('validate_map:', json.dumps(vres, ensure_ascii=False)[:2000])
    tech = call('get_technos')
    items = tech.get('technos', tech) if isinstance(tech, dict) else tech
    print('technos:', len(items))
    by_owner = {}
    for t in items:
        key = (t.get('houseName') or t.get('ownerName'), t.get('kind'))
        by_owner[key] = by_owner.get(key, 0) + 1
    for k in sorted(by_owner, key=str):
        print(' ', k, by_owner[k])
    json.dump(items, open(os.path.join(ROOT, 'reference', 'maps', '_mcp_technos.json'),
                          'w', encoding='utf-8'), ensure_ascii=False, indent=1)


def main():
    phases = {
        'terrain': phase_terrain,
        'fc-terrain': phase_fc_terrain,
        'probe': phase_probe,
        'objects': phase_objects,
        'triggers': phase_triggers,
        'verify': phase_verify,
    }
    what = sys.argv[1] if len(sys.argv) > 1 else 'verify'
    if what == 'all':
        for name, fn in phases.items():
            print(f'==== phase {name}')
            fn()
    else:
        phases[what]()


if __name__ == '__main__':
    main()
