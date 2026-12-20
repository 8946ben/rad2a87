"""B pose, eight indexed facings in BruteSequence order. Preview only."""
from pathlib import Path
from math import hypot
from PIL import Image, ImageDraw, ImageFont
from a87proto_to_shp import load_palette, write_shp
from build_a87_infantry_helmets import load_shp, decode

root = Path(__file__).resolve().parents[1]
out = root/'assets/generated/proto_views'
out.mkdir(exist_ok=True)
pal = load_palette()
names = ['N','NW','W','SW','S','SE','E','NE']
base = Image.open(out.parent/'proto_ref/proto_40x44.png')
assert base.mode == 'P' and base.size == (40,44)

def pixel(view,x,y):
    ink = 0
    def oval(cx,cy,w,h,head=False):
        nonlocal ink
        a,b = (x-cx)/w,(y-cy)/h
        d = hypot(a,b)
        if d>1:
            return
        l = b+.23*a+.25*d
        if head:
            ink = 103 if d>.94 else 35 if d>.86 and b>0 else 33 if b>.37 else 32
        else:
            ink = (104 if (1-d)*w<.9 else 101 if l>1 else 96 if l>.67 else
                   35 if l>.45 else 33 if l>.1 else 32)

    def body(segments,feet):
        nonlocal ink
        for p in segments:
            oval(*p)
        for a,b in feet:
            d = hypot((x-a)/2.5,(y-b)/2.6)
            if d<1:
                ink = 105 if d>.72 else 98 if x>a else 96

    def antenna(ax,ay,bx,by):
        nonlocal ink
        t = max(0,min(1,((x-ax)*(bx-ax)+(y-ay)*(by-ay))/((bx-ax)**2+(by-ay)**2)))
        if hypot(x-ax-t*(bx-ax),y-ay-t*(by-ay))<1.3:
            ink = 105 if abs(x-ax-t*(bx-ax))>.6 else 34
        d = hypot(x-ax,y-ay)
        if d<2.35:
            ink = 33 if d<1.5 else 105

    def face(u,v,side=False):
        nonlocal ink
        for sign in ([1] if side else [-1,1]):
            if hypot((u-sign*8.5)/2.6,(v-2)/1.6)<1:
                ink = 97
            r = hypot((u-sign*5.9)/5.3,(v+3.4)/5.1)
            if r<1:
                ink = 103 if r>.81 else 32
            if hypot(u-sign*(4.4 if side else 5.4),v+3)<1.54:
                ink = 110
        if v>=2.5 and hypot(u/6.2,(v-2.5)/8.4)<1:
            ink = 203 if v<4.2 else 202
            if hypot(u/4.2,(v-10)/2.5)<1:
                ink = 6
            if 3.3<=v<6.4 and abs(u)<2.25:
                ink = 32

    if view=='S':
        body([(20,27,11,11),(20,31,13,11)],[(12,41.5),(21,41.5),(29,41)])
        oval(20,23,14.5,15,True)
        antenna(7,7,11,12)
        antenna(22,2.3,22,10)
        face(.953*(x-20)-.303*(y-24),.303*(x-20)+.953*(y-24))
    elif view=='W':
        body([(34,31,6,7),(30,30,7,10),(25,30,8,11),(19,30,9,12)],
             [(13,41),(20,41.5),(27,41),(34,38)])
        antenna(2.4,9,6,14)
        oval(13,22,13,14.5,True)
        antenna(12,2.3,13,10)
        if ink and x<13 and 12<y<33:
            face((x-2.5)*1.22,y-22,True)
    elif view=='NW':
        oval(14.5,18,14.5,14,True)
        antenna(5,2.4,8,8)
        antenna(22,5,20,10)
        body([(17,25,12,11),(23,29,11,11),(29,32,10,10),(33,35,7,7)],
             [(10,34),(16,39),(23,41.5),(30,41.5),(37,39)])
    elif view=='N':
        oval(20,18,14.5,14,True)
        antenna(12,2.4,14,8)
        antenna(29,5,26,10)
        body([(20,24,13,11),(20,29,12,10),(20,34,10,8),(20,37,7,7)],
             [(8,30),(32,30),(10,36),(30,36),(14,41),(26,41)])
    return ink

def make(view):
    buf = bytearray(134*96)
    mirror = view in ('NE','E','SE')
    v = view.replace('E','W')
    for row in range(44):
        for col in range(40):
            x = 39-col if mirror else col
            buf[(12+row)*134+47+col] = (base.getpixel((x,row)) if v=='SW'
                                       else pixel(v,x+.5,row+.5))
    if v!='SW':
        raw = buf.copy()
        for n,i in enumerate(raw):
            if i and any(not raw[n+k] for k in (-1,1,-134,134)):
                buf[n] = 162
    return buf

frames = [make(v) for v in names]
path = out/'proto_b_views.shp'
write_shp(str(path),134,96,frames,pal)
blob = path.read_bytes()
w,h,headers = load_shp(blob)
assert len(headers)==8
sprites = []
for i,header in enumerate(headers):
    buf = decode(blob,header,w,h)
    assert buf == frames[i] and not set(buf).intersection([1,*range(16,32)])
    im = Image.frombytes('P',(w,h),bytes(buf))
    im.putpalette(bytes(c for rgb in pal for c in rgb))
    im.info['transparency']=0
    print(names[i],im.getbbox())
    assert im.getbbox()[3]==56
    im = im.crop((47,12,87,56))
    im.save(out/(names[i]+'.png'),transparency=0)
    sprites.append(im.convert('RGBA'))

sheet = Image.new('RGB',(632,628),'#102829')
draw = ImageDraw.Draw(sheet)
def label(x,y,t,size=14,color='#ecf5ef',anchor='mm'):
    draw.text((x,y),t,font=ImageFont.truetype('C:/Windows/Fonts/msyhbd.ttc',size),fill=color,anchor=anchor)
label(16,23,'A87PROTO   /   B 档 · 八向待命',18,anchor='lm')
label(616,23,'40 × 44   /   unittem.pal',14,'#a9d6c4','rm')
field = Image.open(next((root/'docs/evidence/stagef').glob('a87_spy_coldload*105026_blue.png')))
sheet.paste(field.crop((16,226,616,308)),(16,46))
order = [4,3,2,1,0,7,6,5]
for j,i in enumerate(order):
    x = 54+75*j
    s = sprites[i]
    sheet.paste(s,(x-20,65),s)
    label(x,144,names[i],13,'#ffda91')
    cx,cy = 91+150*(j%4),251+214*(j//4)
    draw.rounded_rectangle((cx-72,cy-86,cx+72,cy+86),radius=8,fill='#bdceb5')
    big = s.resize((120,132),Image.Resampling.NEAREST)
    sheet.paste(big,(cx-60,cy-66),big)
    label(cx,cy+105,['正后','左后','左侧','左前','正面','右前','右侧','右后'][i]+'   '+names[i],14)
label(16,606,'上排  1× 实机背景合成',13,'#a9d6c4','lm')
label(616,606,'下排  3× SHP 回读',13,'#a9d6c4','rm')
sheet.save(out/'preview.png')
