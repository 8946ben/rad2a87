"""Compile three isolated one-frame A87PROTO samples and proof from SHP bytes."""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
from a87proto_to_shp import load_palette, write_shp
from build_a87_infantry_helmets import load_shp, decode

root = Path(__file__).resolve().parents[1]
out = root / 'assets/generated/proto_ref'
out.mkdir(exist_ok=True)
pal = load_palette()
allowed = [i for i in range(2, 256) if not 16 <= i <= 31]


def read(path, n=0):
    blob = path.read_bytes()
    w,h,frames = load_shp(blob)
    pixels = bytes(decode(blob, frames[n], w,h))
    im = Image.frombytes('P',(w,h),pixels)
    im.putpalette(bytes(c for rgb in pal for c in rgb))
    im.info['transparency'] = 0
    return im.crop(im.getbbox())

def build(w,h):
    # Hand-place palette indices directly on the sprite grid. Coordinates
    # use the 48x52 master pose, with pixel-width contour and eye details.
    from math import hypot
    frame = bytearray(134*96)
    scale = w/48
    for row in range(h):
        for col in range(w):
            x,y = (col+.5)/scale,(row+.5)*52/h
            ink = 0
            for cx,cy,rx,ry in [(42,32,6,9),(37,32,8,12),(31,33,10,14),
                                (24,35,12,15),(16,37,12,13)]:
                u,v = (x-cx)/rx,(y-cy)/ry
                d = hypot(u,v)
                if d <= 1:
                    light = v+.27*u+.26*d
                    ink = (104 if (1-d)*rx*scale<.8 else
                           101 if light>1 else 96 if light>.68 else
                           35 if light>.45 else 33 if light>.1 else 32)
            for cx,cy in [(9,47),(16,49),(24,49),(32,46),(39,42)]:
                d = hypot((x-cx)/2.7,(y-cy)/3)
                if d<1:
                    ink = 105 if d>.73 else 98 if x>cx else 96
            d = hypot((x-18)/17,(y-26)/18)
            if d<=1:
                ink = 103 if d>.94 else 35 if d>.87 and y>26 else 33 if y>33 else 32
            for ax,ay,bx,by in [(3,12,7,16),(17,2.5,17.6,10)]:
                t = max(0,min(1,((x-ax)*(bx-ax)+(y-ay)*(by-ay))/((bx-ax)**2+(by-ay)**2)))
                r = hypot(x-ax-t*(bx-ax),y-ay-t*(by-ay))
                if r < 1.5:
                    ink = 105 if r>.6 else 34
                if hypot(x-ax,y-ay)<(3 if w==28 else 2.6):
                    ink = 33 if hypot(x-ax,y-ay)<1.6 else 105
            # Tilt the face, keeping the eye whites and tooth separate.
            a,b = x-18,y-26
            u,v = .866*a-.5*b,.5*a+.866*b
            for sign in [-1,1]:
                if hypot((u-sign*10)/3,(v-2)/1.9)<1:
                    ink = 97
                r = hypot((u-sign*7)/6.4,(v+4)/6.1)
                if r<1:
                    ink = 103 if r>1-.95/(6*scale) else 32
                if hypot(u-sign*6.5,v+3.6)<1.8:
                    ink = 110
            if v>=3 and hypot(u/7.4,(v-3)/10)<1:
                ink = 203 if v<5 else 202
                if hypot(u/5,(v-12)/3)<1:
                    ink = 6
                if 3.9<=v<7.5 and abs(u)<2.65:
                    ink = 32
            frame[(56-h+row)*134+(134-w)//2+col] = ink
    raw = frame.copy()
    for n,i in enumerate(raw):
        if i and any(not raw[n+k] for k in (-1,1,-134,134)):
            frame[n] = 162
    assert set(frame) <= set(allowed) | {0}
    path = out/f'proto_{w}x{h}.shp'
    write_shp(str(path),134,96,[frame],pal)
    blob = path.read_bytes()
    W,H,frames = load_shp(blob)
    assert len(frames)==1 and decode(blob,frames[0],W,H)==frame
    indexed = read(path)
    assert indexed.size == (w,h)
    print(path.name,indexed.size,len(set(frame))-1)
    indexed.save(path.with_suffix('.png'),transparency=0)
    return indexed

sprites = [read(root/'rad2/a87proto.shp',4)] + [build(*size) for size in [(28,36),(40,44),(48,52)]]
sheet = Image.new('RGB',(624,484),'#122829')
draw = ImageDraw.Draw(sheet)
def label(x,y,t,size=14,color='#ebf3ec',anchor='lm'):
    draw.text((x,y),t,font=ImageFont.truetype('C:/Windows/Fonts/msyhbd.ttc',size),fill=color,anchor=anchor)

label(14,21,'A87PROTO    /    基础版 · 待命',17)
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
