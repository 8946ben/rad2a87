# -*- coding: utf-8 -*-
"""A87 STAGEF LAB 地图文本段生成器。

只生成/替换纯文本 section([Waypoints]/[Triggers]/[Events]/[Actions]/[Tags]/
[Units]/[Infantry]/[Structures]),保留 WAE 写好的 [IsoMapPack5]/[PreviewPack]/
[OverlayPack] 等压缩块与 [Basic]/[Houses] 原样。

对象清单使用便于排版的 100x100 屏幕直角坐标(u,v)，写图时统一转换为
RA2/WAE 的菱形单元坐标(x,y)。建筑锚点为地基左上格。
格式真值:reference/maps/all01umd.map 与 WAE MapWriter 源码。

用法:
  python scripts/build_a87_stagef_lab_ini.py            # 生成并写回
  python scripts/build_a87_stagef_lab_ini.py --check    # 只打印统计
"""
import re
import sys

MAP_PATH = r'maps\testing\A87_STAGEF_LAB.map'

P = 'ZJTRCountry'
R = 'Russians'
N = 'Neutral'

MAP_WIDTH = 100


def to_map_coords(u, v):
    """把屏幕布局坐标转换为 RA2 菱形地图单元坐标。

    对 100x100 地图：u 轴向屏幕右下，v 轴向屏幕左下。转换后的坐标满足
    WAE Map.IsCoordWithinMap，且保持清单中的六区为屏幕上的 2x3 矩形布局。
    """
    return u + v, MAP_WIDTH - u + v

# ---------------------------------------------------------------- 对象清单
# (类型, owner, x, y, hp)  hp=256 表示满血
STRUCTURES = [
    # A 区:玩家全套前置建筑
    ('A87BASE', P, 6, 4, 256),
    ('A87POWER', P, 12, 4, 256),
    ('A87POWER', P, 15, 4, 256),
    ('A87POWER', P, 18, 4, 256),
    ('A87BARR', P, 22, 4, 256),
    ('A87GARA', P, 27, 4, 256),
    ('A87RADAR', P, 34, 4, 256),
    ('A87LIBR', P, 38, 4, 256),
    ('A87REPA', P, 42, 4, 256),
    # B 区:处决位(电力在 C 区由俄 NAPOWR 目标兼供)+ 备用电力
    # 处决塔与待命矩阵最右样本相隔 20+ 格；只有测试者把样本送入射程才开火。
    ('ATESLA', R, 96, 27, 256),
    ('NAPOWR', R, 89, 27, 256),
    # C 区:敌方低血建筑目标(兼电力)
    ('NAPOWR', R, 20, 42, 64),
    ('NAPOWR', R, 24, 42, 64),
    ('NAPOWR', R, 28, 42, 64),
    # C 区:中立建筑
    ('GASAND', N, 24, 47, 64),
    # D 区:繁川建筑目标
    ('NAPOWR', R, 54, 48, 256),
    # E 区:建筑紧邻落点
    ('NAPOWR', R, 16, 88, 256),
]

# (类型, owner, x, y, hp, mission, veterancy, high, tag)
V = 'Guard'
S = 'Sleep'
UNITS = [
    # ---- A 区:素材校准用预置。先于环境触发样本写入，便于用 N 热键逐项巡检。
    ('A87WX', P, 10, 12, 256, V, 0, 0, ''),
    ('A87KUANG', P, 14, 12, 256, V, 0, 0, ''),
    ('A87KC', P, 18, 12, 256, V, 0, 0, ''),
    ('A87FC', P, 22, 12, 256, V, 0, 0, ''),
    ('A87TY', P, 26, 12, 256, V, 0, 0, ''),
    ('A87YZJ', P, 30, 12, 256, V, 0, 0, ''),
    # ---- B 区:环境死亡受害者(绑定专用标签)。各自位于水隔离笔内，
    # 生成的 Hunt 中立牌不会清空下方的等级矩阵。
    ('A87KUANG', P, 60, 5, 256, V, 0, 0, 'A87F1002'),
    ('A87TY', P, 90, 5, 256, V, 0, 0, 'A87F1003'),
    # ---- B 区:KU/TY 等级矩阵(0=Rookie 100=Veteran 200=Elite)
    # 每台绑定一次性“选中即环境销毁”标签，用 N 热键可在约 0.35 秒内
    # 连续触发 7 个样本，避免依赖鼠标拖动到特斯拉塔射程。特斯拉处决位仍保留，
    # 用于需要真实 enemy killer 的手工复验。
    ('A87KUANG', P, 54, 28, 256, V, 0, 0, 'A87F1101'),
    ('A87KUANG', P, 57, 28, 256, V, 100, 0, 'A87F1102'),
    ('A87KUANG', P, 60, 28, 256, V, 200, 0, 'A87F1103'),
    ('A87KUANG', P, 63, 28, 256, V, 0, 0, 'A87F1104'),
    ('A87TY', P, 66, 28, 256, V, 0, 0, 'A87F1105'),
    ('A87TY', P, 69, 28, 256, V, 100, 0, 'A87F1106'),
    ('A87TY', P, 72, 28, 256, V, 200, 0, 'A87F1107'),
    # ---- C 区:攻击者
    ('A87WX', P, 4, 38, 256, V, 0, 0, ''),
    ('A87WX', P, 4, 41, 256, V, 100, 0, ''),
    ('A87WX', P, 4, 44, 256, V, 200, 0, ''),
    ('A87WX', P, 7, 38, 256, V, 0, 0, ''),
    ('A87YZJ', P, 4, 48, 256, V, 0, 0, ''),
    # ---- C 区:敌方低血载具目标 R/V/E
    ('MTNK', R, 20, 38, 64, S, 0, 0, ''),
    ('MTNK', R, 24, 38, 64, S, 100, 0, ''),
    ('MTNK', R, 28, 38, 64, S, 200, 0, ''),
    # ---- C 区:中立载具
    ('MTNK', N, 20, 47, 64, S, 0, 0, ''),
    # ---- C 区:多 victim 密集组(5 台 12.5% 血)
    ('MTNK', R, 44, 38, 32, S, 0, 0, ''),
    ('MTNK', R, 45, 38, 32, S, 0, 0, ''),
    ('MTNK', R, 46, 38, 32, S, 0, 0, ''),
    ('MTNK', R, 44, 39, 32, S, 0, 0, ''),
    ('MTNK', R, 45, 39, 32, S, 0, 0, ''),
    # ---- D 区:繁川平地互换
    ('A87FC', P, 54, 38, 256, V, 0, 0, ''),
    ('A87FC', P, 57, 38, 256, V, 0, 0, ''),
    ('A87FC', P, 60, 38, 256, V, 0, 0, ''),
    ('MTNK', R, 54, 44, 256, S, 0, 0, ''),
    ('ZEP', R, 62, 44, 256, S, 0, 0, ''),
    ('A87KC', P, 66, 44, 256, V, 0, 0, ''),
    ('MTNK', R, 70, 44, 256, S, 0, 0, ''),
    # ---- E 区:地形互换
    ('A87FC', P, 4, 72, 256, V, 0, 0, ''),
    ('A87FC', P, 4, 76, 256, V, 0, 0, ''),
    ('A87KUANG', P, 11, 71, 256, V, 0, 0, ''),
    ('MTNK', R, 17, 74, 256, S, 0, 0, ''),
    ('HORV', R, 40, 77, 256, S, 0, 0, ''),
    ('MTNK', R, 33, 77, 256, S, 0, 0, ''),
    ('MTNK', R, 20, 89, 256, S, 0, 0, ''),
    # ---- F 区:连锁/压力
    ('A87KUANG', P, 54, 72, 256, V, 0, 0, ''),
    ('A87TY', P, 58, 72, 256, V, 0, 0, ''),
]
# 批量 20 台(Rookie,Sleep):5 列 x 4 行
for _i in range(20):
    _gx = 54 + (_i % 5)
    _gy = 76 + (_i // 5)
    _t = 'A87KUANG' if _i % 2 == 0 else 'A87TY'
    UNITS.append((_t, P, _gx, _gy, 256, S, 0, 0, ''))
# 哨兵:水道顶部岛上,Sleep,防敌方全灭自动结算
UNITS.append(('MTNK', R, 50, 2, 256, S, 0, 0, ''))

# (类型, owner, x, y, hp, mission, subcell)
INFANTRY = [
    ('A87ENGINEER', P, 34, 12, 256, V, 2), # A 区工程师素材/热键巡检
    ('A87N', P, 38, 12, 256, V, 2),       # A 区素材对照
    ('INIT', R, 36, 38, 64, S, 2),       # 负对照
    ('INIT', R, 39, 38, 64, S, 2),
    ('A87N', P, 36, 44, 64, V, 2),       # 同 owner 对照
]

# ---------------------------------------------------------------- 触发器
# 环境死亡:玩家选中受害者 -> Destroy Attached Object(无 killer)
TRIGGERS = [
    ('A87F0001', 'ZJTRCountry', 'A87F_INIT', 13, ['0', '1'], 16, ['0'] * 6 + ['A']),
    ('A87F0002', 'ZJTRCountry', 'A87F_ENV_KU', 33, ['0', '0'], 32, ['0'] * 6 + ['A']),
    ('A87F0003', 'ZJTRCountry', 'A87F_ENV_TY', 33, ['0', '0'], 32, ['0'] * 6 + ['A']),
    ('A87F0011', 'ZJTRCountry', 'A87F_KU_R1', 33, ['0', '0'], 32, ['0'] * 6 + ['A']),
    ('A87F0012', 'ZJTRCountry', 'A87F_KU_V1', 33, ['0', '0'], 32, ['0'] * 6 + ['A']),
    ('A87F0013', 'ZJTRCountry', 'A87F_KU_E1', 33, ['0', '0'], 32, ['0'] * 6 + ['A']),
    ('A87F0014', 'ZJTRCountry', 'A87F_KU_R2', 33, ['0', '0'], 32, ['0'] * 6 + ['A']),
    ('A87F0015', 'ZJTRCountry', 'A87F_TY_R1', 33, ['0', '0'], 32, ['0'] * 6 + ['A']),
    ('A87F0016', 'ZJTRCountry', 'A87F_TY_V1', 33, ['0', '0'], 32, ['0'] * 6 + ['A']),
    ('A87F0017', 'ZJTRCountry', 'A87F_TY_E1', 33, ['0', '0'], 32, ['0'] * 6 + ['A']),
]
TAGS = [
    ('A87F1001', 0, 'A87F_TAG_INIT', 'A87F0001'),
    ('A87F1002', 0, 'A87F_TAG_ENVKU', 'A87F0002'),
    ('A87F1003', 0, 'A87F_TAG_ENVTY', 'A87F0003'),
    ('A87F1101', 0, 'A87F_TAG_KU_R1', 'A87F0011'),
    ('A87F1102', 0, 'A87F_TAG_KU_V1', 'A87F0012'),
    ('A87F1103', 0, 'A87F_TAG_KU_E1', 'A87F0013'),
    ('A87F1104', 0, 'A87F_TAG_KU_R2', 'A87F0014'),
    ('A87F1105', 0, 'A87F_TAG_TY_R1', 'A87F0015'),
    ('A87F1106', 0, 'A87F_TAG_TY_V1', 'A87F0016'),
    ('A87F1107', 0, 'A87F_TAG_TY_E1', 'A87F0017'),
]
WAYPOINTS = {98: (24, 16), 99: (75, 16)}


def build_sections():
    lines = []

    lines.append('[Waypoints]')
    for wid, logical in sorted(WAYPOINTS.items()):
        x, y = to_map_coords(*logical)
        lines.append(f'{wid}={y * 1000 + x}')
    lines.append('')

    lines.append('[Triggers]')
    for tid, house, name, _ev, _ep, _act, _ap in TRIGGERS:
        lines.append(f'{tid}={house},<none>,{name},0,1,1,1,0')
    lines.append('')

    lines.append('[Events]')
    for tid, _house, _name, ev, params, _act, _ap in TRIGGERS:
        lines.append(f'{tid}=1,{ev},{params[0]},{params[1]}')
    lines.append('')

    lines.append('[Actions]')
    for tid, _house, _name, _ev, _ep, act, params in TRIGGERS:
        lines.append(f'{tid}=1,{act},' + ','.join(params))
    lines.append('')

    lines.append('[Tags]')
    for tgid, rep, name, trig in TAGS:
        lines.append(f'{tgid}={rep},{name},{trig}')
    lines.append('')

    lines.append('[Structures]')
    for i, (btype, owner, u, v, hp) in enumerate(STRUCTURES):
        x, y = to_map_coords(u, v)
        # OWNER,TYPE,HP,X,Y,FACING,TAG,SELL,REBUILD,POWERED,REPAIRABLE,NOMINAL,SPOT,UP1,UP2,UP3,?!
        lines.append(f'{i}={owner},{btype},{hp},{x},{y},0,None,0,0,1,0,0,None,None,None,0,0')
    lines.append('')

    lines.append('[Units]')
    for i, (utype, owner, u, v, hp, mission, vet, high, tag) in enumerate(UNITS):
        x, y = to_map_coords(u, v)
        lines.append(f'{i}={owner},{utype},{hp},{x},{y},0,{mission},{tag or "None"},{vet},-1,{high},-1,1,1')
    lines.append('')

    lines.append('[Infantry]')
    for i, (itype, owner, u, v, hp, mission, subcell) in enumerate(INFANTRY):
        x, y = to_map_coords(u, v)
        lines.append(f'{i}={owner},{itype},{hp},{x},{y},{subcell},{mission},0,None,0,-1,0,1,1')
    lines.append('')

    return '\n'.join(lines)


SECTIONS_TO_REPLACE = ['Waypoints', 'Triggers', 'Events', 'Actions', 'Tags',
                       'Structures', 'Units', 'Infantry']


def main():
    check_only = '--check' in sys.argv
    with open(MAP_PATH, 'r', encoding='utf-8-sig', errors='replace') as fp:
        text = fp.read()

    head = text
    for sec in SECTIONS_TO_REPLACE:
        head = re.sub(r'\[' + sec + r'\][^\[]*', '', head)
    head = re.sub(r'\n{3,}', '\n\n', head).rstrip() + '\n\n'

    body = build_sections()
    out = head + body

    stats = re.findall(r'^\[(\w+)\]$', body, flags=re.M)
    print('sections written:', ', '.join(stats))
    print('units:', len(UNITS), 'infantry:', len(INFANTRY),
          'structures:', len(STRUCTURES), 'triggers:', len(TRIGGERS))
    if not check_only:
        with open(MAP_PATH, 'w', encoding='utf-8', newline='\r\n') as fp:
            fp.write(out)
        print('written:', MAP_PATH)


if __name__ == '__main__':
    main()
