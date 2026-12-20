# -*- coding: utf-8 -*-
"""把地图文件里的指定 section 段整段删除(回退到干净基线)。"""
import re
import sys

path = sys.argv[1] if len(sys.argv) > 1 else r'maps\testing\A87_STAGEF_LAB.map'
sections = sys.argv[2].split(',') if len(sys.argv) > 2 else [
    'Triggers', 'Events', 'Actions', 'Tags', 'Waypoints']

text = open(path, encoding='utf-8').read()
for sec in sections:
    text = re.sub(r'\[' + sec + r'\][^\[]*', '', text)
text = re.sub(r'\n{3,}', '\n\n', text)
with open(path, 'w', encoding='utf-8', newline='') as fp:
    fp.write(text)
print('stripped:', sections)
