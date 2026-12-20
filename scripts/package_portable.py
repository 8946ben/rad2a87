"""Build a clean Windows player folder. Never archive a previously played folder."""
import hashlib
import shutil
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GAME = ROOT / 'rad2'
MOD = ROOT / 'mod'
DIST = ROOT / 'dist'
NAME = 'A87-0.8.57-Portable'
RELEASE = ROOT / 'third_party/Phobos/Release/Phobos.dll'
PIN = '810c8bfe0bee6acb81365aa0c3e6f377556f7af975cde0a91d81e1958cc1886f'
BASE = """
gamemd.exe BINKW32.DLL Blowfish.dll Blowfish.tlb Cbnacw32.dll ddraw.dll
game.fnt YR1.dsk ra2.mix ra2md.mix expand10.mix expandmd01.mix
language.mix langmd.mix Maps01.mix Maps02.MIX mapsmd03.mix MULTI.MIX
multimd.mix movies01.mix movies02.mix movmd03.mix THEME.MIX thememd.mix
WDT.MIX Ra2.csf subtitlemd.txt Shaders/interpolation/catmull-rom-bilinear.glsl
amazon.mmx Arena.mmx BayOPigs.mmx Bermuda.mmx Break.mmx Deadman.mmx
Death.mmx Disaster.mmx Dustbowl.mmx EB1.mmx EB2.mmx EB3.mmx EB4.mmx EB5.mmx
EB6.mmx Grinder.mmx HailMary.mmx Hills.mmx invasion.mmx Kaliforn.mmx
Killer.mmx Lostlake.mmx NewHghts.mmx Oceansid.mmx Pacific.mmx PowdrKeg.mmx
Rockets.mmx Roulette.mmx Shrapnel.mmx Tanyas.mmx Tower.mmx Valley.mmx xmas.mmx
""".split()
ADDONS = """
Syringe.exe Ares.dll Ares.dll.inj ares.mix license_ares.txt license_phobos.txt
license_syringeex.txt expandmd98.mix expandmd99.mix rulesmd.ini artmd.ini
evamd.ini soundmd.ini mplszjtr.pal zjtri.pcx a8bbq.hva a8bbq.vxl zjtrmcv.hva zjtrmcv.vxl
""".split()
TEXT = {
    'Start.cmd': r'''@echo off
setlocal
pushd "%~dp0Game" || exit /b 1
start "A87 mouse" /min powershell.exe -NoProfile -ExecutionPolicy Bypass -File ".\ymfix.ps1" -GameDir "%CD%" -Action watch
timeout /t 2 /nobreak >nul
start "" "Syringe.exe" "gamemd.exe"
popd
''',
    'Game/RA2MD.INI': '''[Intro]
Play=no
[Video]
ScreenWidth=1024
ScreenHeight=768
StretchMovies=no
[MultiPlayer]
Handle=Player
Side=ZJTRCountry
[Skirmish]
GameSpeed=1
ShortGame=yes
SuperWeaponsAllowed=yes
BuildOffAlly=yes
Slot01=1,-2,-2
[Options]
GameSpeed=1
Difficulty=1
''',
    'Game/ddraw.ini': r'''[ddraw]
width=0
height=0
windowed=true
fullscreen=true
border=false
maintas=false
boxing=false
posX=0
posY=0
resizable=false
renderer=auto
shader=Shaders\interpolation\catmull-rom-bilinear.glsl
adjmouse=true
savesettings=0
singlecpu=true
hook=4
; Keep scaling the game surface when Win32 menu controls appear.
fixchilds=0
[gamemd]
nonexclusive=false
noactivateapp=true
tshack=true
maxfps=60
minfps=-1
''',
    'Readme.txt': '''A87 0.8.57 | Windows
请完整解压到可写的英文路径，例如 D:\\Games\\A87，双击 Start.cmd。
进入单人游戏 → 遭遇战，选择 A87 阵营，添加电脑对手后开始。
请保留 Game 文件夹及其中的所有文件。直接运行 gamemd.exe 会缺少模组功能。
默认无边框全屏，自动适配主显示器。请保留最小化的鼠标校正窗口，它会随游戏退出。
游戏会在本目录写入设置、存档和日志。分享时请使用原始压缩包。
本包包含原版游戏资源，请仅在授权范围内使用。
''',
}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def build(folder):
    sources = {n: GAME/n for n in BASE}
    sources['ymfix.ps1'] = ROOT/'tools/ymfix.ps1'
    sources.update({n: MOD/n for n in ADDONS})
    for pattern in ('a8*.shp', 'zjtrcy*.shp', 'ls800zjtr.shp'):
        sources.update({p.name: p for p in MOD.glob(pattern)})
    if sum(n.endswith('.shp') for n in sources) != 55:
        raise ValueError('Review changed sprite inventory')
    if digest(RELEASE.read_bytes()) != PIN:
        raise ValueError('Unexpected Release DLL')
    sources['Phobos.dll'] = RELEASE
    for name, src in sources.items():
        dst = folder/'Game'/name
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
    for name, body in TEXT.items():
        (folder/name).write_text(body, encoding='utf-8-sig' if name=='Readme.txt' else 'ascii',
                                 newline='\r\n')
    return sorted([*TEXT, *('Game/'+n for n in sources)])


def main():
    DIST.mkdir(exist_ok=True)
    target = DIST/NAME
    archive = DIST/(NAME+'.zip')
    if target.exists() or archive.exists():
        raise FileExistsError('Move the previous output before rebuilding')
    with tempfile.TemporaryDirectory(dir=DIST) as tmp:
        folder = Path(tmp)/NAME
        names = build(folder)
        packed = Path(tmp)/archive.name
        with zipfile.ZipFile(packed, 'x', zipfile.ZIP_DEFLATED, compresslevel=2) as z:
            for n in names:
                z.writestr(NAME+'/'+n, (folder/n).read_bytes())
        with zipfile.ZipFile(packed) as z:
            if z.namelist() != [NAME+'/'+n for n in names] or z.testzip():
                raise ValueError('ZIP verification failed')
        folder.rename(target)
        packed.rename(archive)
    print(archive, len(names), archive.stat().st_size)


if __name__ == '__main__':
    main()
