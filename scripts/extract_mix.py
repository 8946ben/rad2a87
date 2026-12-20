# -*- coding: utf-8 -*-
"""从 rad2\\ 的 mix 树递归解包原版 INI 到 reference\\。

YR 的数据结构：ra2md.mix 内嵌 localmd.mix（rulesmd.ini 等）、genermd.mix 等；
RA2 基座 ra2mix 内嵌 local.mix（rules.ini 等）。本脚本递归下钻所有嵌套 mix，
把全部 .ini 收集到 reference\\，mix 文件本身不落盘。

用法: python scripts/extract_mix.py
依赖: tools/py/pkg 下的 ra2mix + pycryptodome + blowfish shim（PYTHONPATH 自动注入）
"""
import io
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'py', 'pkg'))

import ra2mix  # noqa: E402

GAME = os.path.join(ROOT, 'rad2')
OUT = os.path.join(ROOT, 'reference')

TOP_MIXES = ['ra2md.mix', 'ra2.mix', 'language.mix']
visited_names = set()
collected = {}


def walk(mix_name, mix_data):
    if mix_name.lower() in visited_names:
        return
    visited_names.add(mix_name.lower())
    try:
        filemap = ra2mix.read(mix_data=mix_data)
    except Exception as exc:  # noqa: BLE001
        print(f'  [跳过] {mix_name}: {exc}')
        return
    for name, data in filemap.items():
        low = name.lower()
        if low.endswith('.mix'):
            walk(name, data)
        elif low.endswith('.ini'):
            collected[low] = (name, data)
        elif low.endswith('.csf'):
            collected.setdefault(low, (name, data))


def main():
    os.makedirs(OUT, exist_ok=True)
    for top in TOP_MIXES:
        path = os.path.join(GAME, top)
        if not os.path.exists(path):
            print(f'[缺失] {path}')
            continue
        print(f'下钻 {top} ...')
        with open(path, 'rb') as fp:
            walk(top, fp.read())
    print(f'\n共发现 {len(collected)} 个 INI/CSF：')
    for low in sorted(collected):
        name, data = collected[low]
        dst = os.path.join(OUT, name)
        with open(dst, 'wb') as fp:
            fp.write(data)
        print(f'  {name:24s} {len(data):>9,} bytes')
    print(f'\n完成：写入 reference\\')


if __name__ == '__main__':
    main()
