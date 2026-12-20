# -*- coding: utf-8 -*-
"""解码 .map 的 [IsoMapPack5],弄清 WAE 1.9.5 的打包编码。"""
import base64
import sys

path = sys.argv[1] if len(sys.argv) > 1 else r'maps\testing\A87_STAGEF_LAB.map'
lines = []
in_sec = False
with open(path, 'r', encoding='utf-8', errors='replace') as fp:
    for line in fp:
        line = line.rstrip('\n')
        if line.startswith('[IsoMapPack5]'):
            in_sec = True
            continue
        if in_sec:
            if line.startswith('['):
                break
            if '=' in line:
                lines.append(line.split('=', 1)[1])

b64 = ''.join(lines)
raw = base64.b64decode(b64)
print(f'lines={len(lines)} b64_len={len(b64)} raw_len={len(raw)}')
print('first 64 bytes:', raw[:64].hex(' '))

# 尝试解释为块流: [u16 uncompressed][u16 compressed][data...]
off = 0
chunk_i = 0
while off + 4 <= len(raw):
    un = int.from_bytes(raw[off:off + 2], 'little')
    comp = int.from_bytes(raw[off + 2:off + 4], 'little')
    print(f'chunk {chunk_i}: header_un={un} header_comp={comp}')
    off += 4
    if comp == 0:
        break
    data = raw[off:off + comp]
    print('  data head:', data[:24].hex(' '))
    off += comp
    chunk_i += 1
    if chunk_i > 8:
        break
