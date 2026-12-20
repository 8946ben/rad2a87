"""A87 production center, native indexed sprites."""
import math
from PIL import Image, ImageDraw, ImageFont
from a87proto_to_shp import load_palette, write_shp
from build_a87_infantry_helmets import load_shp, decode
from build_a87n_cameo import MOD, ROOT, FONT_CN, find_asset, quantize
from build_zjtr_mcv_assets import shadow_frame

SIZE = (214,174)
PAL = load_palette()
INK = 166

def frame(hurt,t=0):
    im=Image.new('L',SIZE)
    d=ImageDraw.Draw(im)
    def oval(x,y,w,h,c):
        d.ellipse((x-w,y-h,x+w,y+h),c)
    def ring(x,y,w,h,c):
        for dy,col in [(5,INK),(3,94),(1,89),(0,82)]:
            oval(x,y+dy,w,h,col)
        oval(x,y,w-2,h-1,c)
    def pipe(points):
        for i,c in enumerate([INK,93,89,83]):
            d.line([(x,y-i) for x,y in points],c,[9,7,4,1][i],joint='curve')
    # Armoured plinth
    for y,c in [(111,INK),(108,92),(105,82),(104,90)]:
        d.polygon([(53,y),(107,y-26),(161,y),(107,y+26)],c,INK)
    for side in (-1,1):
        x=107+side*40
        y=35 if not hurt or side<0 else 65
        pipe([(x,93),(x,y),(107+side*20,y-10),(107,y-10)])
        for i,c in enumerate([INK,91,86,83,87,89,92,94,INK]):
            d.rectangle((x-8+i*2,y+5,x-7+i*2,102),c)
        for j in (103,94,88,y+8,y+3):
            ring(x,j,10,4,93)
        for j in range(6):
            d.rectangle((x-5,81-2*j,x+4,81-2*j),INK)
        if y==35:
            d.line((x,y,x,y-18),INK,3)
            oval(x,y-18,4,4,INK)
            oval(x,y-19,3,3,179 if t<6 else 185)
            oval(x-1,y-20,1,1,32)
        else:
            for i in range(3):
                d.line((x-5+i*4,y,x-7+i*6,y-6-i*3),INK,3)
                oval(x-7+i*6,y-6-i*3,1,1,6)
    for y,c in [(108,93),(102,22),(96,91),(91,185)]:
        ring(107,y,34,13,c)
    for x in range(79,137,7):
        y=115-(x-107)**2//100
        d.rectangle((x-1,y,x+1,y+5),INK)
        d.point((x,y+1),82)
    # Convex illuminated vat
    oval(107,89,30,12,184)
    for dx in range(-30,31):
        c=[INK,188,185,181,32,179,182,181,180][30-abs(dx)] if abs(dx)>21 else 176+abs(dx)//7
        if hurt and 176<=c<=182:
            c+=4
        d.line((107+dx,34,107+dx,89+round(10*math.sqrt(1-(dx/30)**2))),c)
    for i in range(10):
        x=86+(i*17)%43
        y=91-(i*13+t*3)%45
        oval(x,y,i%2,i%2,32)
    # A87 profile, ball-tipped feelers and scalloped abdomen
    y=73-round(2*math.sin(t*math.tau/11))
    for i in range(4):
        x=104+i*6
        oval(x,y+11-i,1,3,INK)
        oval(x,y+5-i,6-i//2,8-i,INK)
    oval(96,y,10,11,INK)
    for x,h in [(87,17),(101,20)]:
        d.line((94 if x<96 else 99,y-7,x,y-h),INK,2)
        oval(x,y-h,2,2,INK)
    d.line((82,44,82,73),32)
    d.line((84,81,84,89),32)
    if hurt:
        d.line([(133,43),(124,50),(128,55),(118,63)],INK)
        d.line([(124,50),(116,49),(113,46)],94)
        d.line([(81,86),(93,83),(98,93),(106,96)],94)
    for y,c in [(33,93),(29,23),(24,89),(20,86)]:
        ring(107,y,32,11,c)
    ring(107,17,21,8,93)
    ring(107,14,16,7,24 if not hurt else 94)
    oval(107,13,11,5,INK)
    oval(107,12,9,4,9 if not hurt else 200)
    oval(105,11,5,1,32 if not hurt else 6)
    for x in range(85,132,6):
        y=37-(x-107)**2//90
        d.rectangle((x-1,y,x+1,y+2),INK)
        d.point((x,y+1),179 if not hurt else 6)
    # Stair and hazard rails
    for i in range(10):
        x,y=90-i,108+i*2
        d.line((x-2,y,x+18,y+9),INK,4)
        d.line((x,y-1,x+16,y+7),86)
        for j in (0,16):
            d.rectangle((x+j-1,y+j//2-2,x+j+1,y+j//2),185 if i%2 else 93)
    return im.tobytes()

def pack(key,frames):
    path=MOD/(key+'.shp')
    raw=frames+[shadow_frame(f,*SIZE,dx=11,dy=7) for f in frames]
    write_shp(str(path),*SIZE,raw,PAL)
    blob=path.read_bytes()
    w,h,records=load_shp(blob)
    assert len(records)==len(raw)
    for rec,f in zip(records,raw):
        assert decode(blob,rec,w,h)==f

def main():
    idle=[frame(d) for d in (False,True)]
    pack('a8clon',idle+[idle[1]])
    pack('a8clon_a',[frame(h,t) for h in (False,True) for t in range(11)])
    build=[]
    for i in range(25):
        offset=round(104*(1-i/24))
        im=Image.frombytes('L',SIZE,idle[0])
        stage=Image.new('L',SIZE)
        stage.paste(im,(0,offset))
        ImageDraw.Draw(stage).rectangle((0,138,213,173),0)
        build.append(stage.tobytes())
    assert build[-1]==idle[0]
    pack('a8clonmk',build)
    def view(raw):
        im=Image.frombytes('P',SIZE,raw)
        colors=PAL.copy()
        colors[16:32]=[(135-i*8,215-i*12,251-i*9) for i in range(16)]
        im.putpalette(bytes(c for rgb in colors for c in rgb))
        im.info['transparency']=0
        return im.convert('RGBA')
    icon=Image.new('RGBA',(60,48),(37,48,63,255))
    icon.alpha_composite(view(idle[0]).crop((61,36,153,90)).resize((60,35),Image.Resampling.LANCZOS))
    di=ImageDraw.Draw(icon)
    di.rectangle((0,35,59,47),fill='#151822')
    di.text((30,46),'生产中心',font=ImageFont.truetype(FONT_CN,10),fill='white',anchor='ms')
    raw=find_asset('cameo.pal')
    cp=[tuple(c*4 for c in raw[i:i+3]) for i in range(0,768,3)]
    write_shp(str(MOD/'a8clicon.shp'),60,48,[quantize(icon,cp)],cp)
    out=ROOT/'assets/generated/a8clone'
    out.mkdir(exist_ok=True)
    sheet=Image.new('RGB',(264,144),'#d2dcc5')
    for i,f in enumerate(idle):
        im=view(f).crop((41,0,173,144))
        sheet.paste(im,(132*i,0),im)
    sheet.resize((792,432),Image.Resampling.NEAREST).save(out/'preview.png')

if __name__=='__main__':
    main()
