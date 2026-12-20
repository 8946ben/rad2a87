# -*- coding: utf-8 -*-
"""Build expandmd99.mix containing the A87 faction Traditional-Chinese CSF labels.

The game installation used by this project fails to start when ra2md.csf is
placed loose beside gamemd.exe.  This script therefore extracts the original
CSF from langmd.mix, appends our labels, and packs only the patched CSF into a
normal expansion MIX.
"""
from __future__ import annotations

import hashlib
import os
import struct
import sys


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools", "py", "pkg"))

import ra2mix  # noqa: E402
from ra2mix import writer  # noqa: E402


LANG_MIX = os.path.join(ROOT, "rad2", "langmd.mix")
OUTPUT_MIX = os.path.join(ROOT, "mod", "expandmd99.mix")

STRINGS = {
    "NAME:ZJTRCountry": "A87阵营",
    "LOADBRIEF:ZJTRCOUNTRY": "只有我知道，Only I know",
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
    "NAME:A87MINERB": "蓝矿工A87",
    "NAME:A87MINERY": "黄矿工A87",
    "NAME:A87ENGINEER": "A87工程師",
    "NAME:A87KC": "空川坦克",
    "NAME:A87KUANG": "狂川坦克",
    "NAME:A87BLUE": "蓝牌A87",
    "NAME:A87YELLOW": "黄牌A87",
    "NAME:A87FC": "繁川坦克",
    "NAME:A87TY": "天引坦克",
    "NAME:A87WX": "万象坦克",
    "NAME:A87YZJ": "鱼子酱空艇",
    # docs/update_a87_1010 rows 1-9. The broadcaster keeps the A87 prefix even though
    # its object ID has to stay A87DESO (a bare DESO would overwrite the Soviet Desolator).
    "NAME:A87YUN": "A87裝甲運兵船",
    "NAME:A87SUB": "A87攻擊潛艦",
    "NAME:A87DOG": "警犬",
    "NAME:A87DESO": "A8明星",
    "NAME:A87SNIPE": "A87狙擊手",
    "NAME:A87SPY": "A87間諜",
    "NAME:A87IVAN": "A87伊文",
    "NAME:A87TANY": "A87譚雅",
    "NAME:A87PROTO": "A87原型",
    "NAME:A87CLON": "A87生产中心",
    "NAME:A87WALL": "A87围墙",
    "NAME:A87FLAK": "A87防空炮",
    "NAME:A87ADMIN": "A8管理员",
    "NAME:A87DOT": "小红点信号仪",
    "NAME:A87COIL": "A87共振线圈",
    "NAME:A87REDBOMB": "小红点炸弹发射井",
    "NAME:A87REDDOT": "小红点炸弹",
    # docs/sync-update 7.5 item 32 (0.8.46): the cartoonist keeps the "A8" display
    # name family, exactly like the statue and the admin.
    "NAME:A87CARTOON": "A8漫画家",
    "NAME:ZJTR_MCV": "白蟲移動巢穴",
    "NAME:ZJTR_CYARD": "白蟲建造巢",
    "NAME:ZJTR_HIVE": "白蟲孵化場",
    "NAME:ZJTR_GRUB": "白蟲兵",
}


def labels_in(csf: bytes) -> set[str]:
    labels: set[str] = set()
    pos = 24
    while True:
        pos = csf.find(b" LBL", pos)
        if pos < 0 or pos + 12 > len(csf):
            break
        _, length = struct.unpack_from("<ii", csf, pos + 4)
        pos += 12
        label = csf[pos : pos + length].decode("ascii", "strict")
        labels.add(label.upper())
        pos += length
    return labels


def encoded_entry(label: str, value: str) -> bytes:
    label_data = label.encode("ascii")
    value_data = value.encode("utf-16-le")
    # Westwood CSF strings store each UTF-16 byte inverted.
    value_data = bytes(byte ^ 0xFF for byte in value_data)
    return (
        b" LBL"
        + struct.pack("<ii", 1, len(label_data))
        + label_data
        + b" RTS"
        + struct.pack("<i", len(value))
        + value_data
    )


def patch_csf(csf: bytes) -> bytes:
    if csf[:4] != b" FSC" or len(csf) < 24:
        raise SystemExit("langmd.mix contains an invalid ra2md.csf")

    present = labels_in(csf)
    additions = [
        encoded_entry(label, value)
        for label, value in STRINGS.items()
        if label.upper() not in present
    ]
    if not additions:
        return csf

    labels, strings = struct.unpack_from("<ii", csf, 8)
    patched = bytearray(csf)
    struct.pack_into("<ii", patched, 8, labels + len(additions), strings + len(additions))
    patched.extend(b"".join(additions))
    return bytes(patched)


def main() -> None:
    if not os.path.exists(LANG_MIX):
        raise SystemExit(f"missing source language mix: {LANG_MIX}")

    with open(LANG_MIX, "rb") as stream:
        language_files = ra2mix.read(mix_data=stream.read())
    original = language_files["ra2md.csf"]
    patched = patch_csf(original)

    os.makedirs(os.path.dirname(OUTPUT_MIX), exist_ok=True)
    writer.write(OUTPUT_MIX, file_map={"ra2md.csf": patched})

    with open(OUTPUT_MIX, "rb") as stream:
        digest = hashlib.sha256(stream.read()).hexdigest().upper()
    print(
        f"OK: {OUTPUT_MIX} labels={len(STRINGS)} "
        f"csf_bytes={len(patched)} sha256={digest}"
    )


if __name__ == "__main__":
    main()
