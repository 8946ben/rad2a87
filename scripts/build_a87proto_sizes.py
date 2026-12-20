"""Compile three isolated one-frame A87PROTO samples and proof from SHP bytes."""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
from a87proto_to_shp import load_palette, write_shp
from build_a87_infantry_helmets import load_shp, decode

root = Path(__file__).resolve().parents[1]
out = root / 'assets/generated/proto_sizes'
out.mkdir(exist_ok=True)
pal = load_palette()
allowed = [i for i in range(2, 256) if not 16 <= i <= 31]
source = Image.open(out.parent/'a87proto_concept.png').convert('RGBA').crop((157,119,497,499))

def read(path, n=0):
    blob = path.read_bytes()
    w,h,frames = load_shp(blob)
    pixels = bytes(decode(blob, frames[n], w,h))
    im = Image.frombytes('P',(w,h),pixels)
    im.putpalette(bytes(c for rgb in pal for c in rgb))
    im.info['transparency'] = 0
    return im.crop(im.getbbox())

def build(w,h):
    im = source.resize((w,h),Image.Resampling.LANCZOS)
    frame = bytearray(134*96)
    for y in range(h):
        for x in range(w):
            r,g,b,a = im.getpixel((x,y))
            if a < 90:
                continue
            rgb = tuple(max(0,min(252, round((c-135)*1.18+135))) for c in (r,g,b))
            i = min(allowed,key=lambda i:sum((v-c)**2 for v,c in zip(pal[i],rgb)))
            frame[(56-h+y)*134+(134-w)//2+x] = i
    path = out/f'proto_{w}x{h}.shp'
    write_shp(str(path),134,96,[frame],pal)
    blob = path.read_bytes()
    W,H,frames = load_shp(blob)
    assert len(frames)==1 and decode(blob,frames[0],W,H)==frame
    indexed = read(path)
    print(path.name,indexed.size,len(set(frame))-1)
    indexed.save(path.with_suffix('.png'),transparency=0)
    return indexed

sprites = [read(root/'rad2/a87proto.shp',4)] + [build(*size) for size in [(28,36),(40,44),(48,52)]]
sheet = Image.new('RGB',(624,484),'#122829')
draw = ImageDraw.Draw(sheet)
def label(x,y,t,size=14,color='#ebf3ec',anchor='lm'):
    draw.text((x,y),t,font=ImageFont.truetype('C:/Windows/Fonts/msyhbd.ttc',size),fill=color,anchor=anchor)

label(14,21,'A87PROTO    /    待命姿态',17)
label(610,21,'1×    实机背景合成',13,'#a3d7c5','rm')
field = Image.open(next((root/'docs/evidence/stagef').glob('a87_spy_coldload*105026_blue.png')))
sheet.paste(field.crop((20,123,620,293)),(12,42))
for j,s in enumerate(sprites):
    x = 87+150*j
    w,h = s.size
    s = s.convert('RGBA')
    sheet.paste(s,(x-w//2,186-h),s)
    label(x,231,['现役','A','B','C'][j]+f'   {w} × {h}',15,'#ffda91' if j else '#b9cdca','mm')
    draw.rounded_rectangle((x-73,251,x+72,435),radius=6,fill='#b6c7ac')
    big = s.resize((w*3,h*3),Image.Resampling.NEAREST)
    sheet.paste(big,(x-w*3//2,420-h*3),big)
label(14,459,'3×    像素细节',14)
label(610,459,'unittem.pal    /    单帧 SHP 回读',13,'#a3d7c5','rm')
sheet.save(out/'preview.png')
