"""A8 red-dot silo. All geometry is authored on the indexed building grid."""
import math
from functools import lru_cache
from PIL import Image, ImageDraw, ImageFont
from a87proto_to_shp import load_palette, write_shp
from build_a87_infantry_helmets import load_shp, decode
from build_a87n_cameo import MOD, ROOT, FONT_CN, find_asset, quantize
from build_zjtr_mcv_assets import shadow_frame

SIZE = (238,202)
PAL = load_palette()
INK = 166
X,Y = 119,97

REF = ROOT/'漫画'/'ref'/'41ab2c950a7b0208530d5fe824d9f2d3562cc824.jpg'

@lru_cache(None)
def badge():
    # Import the portrait into the non-remappable part of the unit palette.
    src=Image.open(REF).convert('RGB').crop((205,211,894,822)).resize((50,38),Image.Resampling.LANCZOS)
    usable=[i for i in range(2,256) if not 16<=i<32]
    colors=[PAL[i] for i in usable]
    data=quantize(src.convert('RGBA'),[(0,0,0)]+colors)
    return Image.frombytes('L',src.size,bytes(usable[i-1] for i in data))

@lru_cache(None)
def grub():
    # Single launch sprite shared with the rising frames in the well.
    im=Image.new('L',(68,144))
    g=ImageDraw.Draw(im)
    def oval(x,y,w,h,c,edge=None):
        g.ellipse((x-w,y-h,x+w,y+h),c,edge)
    for i in reversed(range(5)):
        y=67+i*14
        r=23-i*2
        for s in (-1,1):
            oval(34+s*r,y+5,4,6,97,103)
        oval(34,y,r,15,99,103)
        oval(33,y-2,r-2,13,96)
        oval(32,y-5,r-3,11,33)
        oval(31,y-6,r-5,9,32)
    oval(34,44,27,26,98,INK)
    oval(33,43,25,24,96)
    oval(33,41,25,23,32,103)
    for x,h in [(14,15),(53,13)]:
        g.line((x,h,34+(x-34)//2,26),103,5)
        g.line((x,h,34+(x-34)//2,25),33,3)
        oval(x,h,4,4,32,103)
    for x,y in [(22,41),(44,36)]:
        oval(x,y+9,6,3,96)
        oval(x,y,11,10,32,103)
        oval(x+1,y,3,3,203)
        g.point((x,y-1),32)
    g.polygon([(24,54),(46,48),(45,56),(41,61),(35,61),(30,59)],8,103)
    oval(39,58,4,2,6)
    g.polygon([(29,53),(39,51),(38,54),(32,55)],32)
    oval(34,19,7,2,94)
    for x,y,r,c in [(34,10,9,INK),(34,10,8,203),(33,9,7,200),(31,6,3,6),(30,6,2,32)]:
        oval(x,y,r,r,c)
    return im

def frame(damaged=False,opening=0,lift=0):
    im=Image.new('L',SIZE)
    d=ImageDraw.Draw(im)
    def poly(points,color,edge=INK):
        d.polygon(points,color,edge)
    def box(x,y,w,h,c):
        d.rectangle((x,y,x+w,y+h),c,INK)
    def oval(x,y,w,h,c,edge=None):
        d.ellipse((x-w,y-h,x+w,y+h),c,edge)
    def line(c,*pts):
        d.line(pts,c)
    def drum(x,y,r,h,top):
        b=r//2
        for z in range(h,-1,-1):
            oval(x,y+z,r,b,92 if z>2 else 87,INK)
        for dx in range(-r+1,r):
            yy=y+round(b*math.sqrt(1-(dx/r)**2))
            c=[95,91,87,89,91,93,95][(dx+r)*7//(2*r)]
            line(c,(x+dx,yy),(x+dx,yy+h-2))
        oval(x,y,r,b,top,INK)
    def point(r,a):
        a=math.radians(a)
        return X+round(r*math.cos(a)),Y+round(.5*r*math.sin(a))
    def segment(r0,r1,a,b,c):
        poly([point(r1,k) for k in range(a,b+1)]+[point(r0,k) for k in range(b,a-1,-1)],c)
    def stack(x,y,h):
        drum(x,y,15,9,94)
        drum(x,y-h,10,h,90)
        for z in range(7,h,12):
            drum(x,y-z,13-z//11,4,92)
        drum(x,y-h,11,5,88)
        oval(x,y-h,8,4,INK)
        for i in range(-5,6,3):
            line(90,(x+i,y-h-2),(x+i,y-h+2))
        if h>32:
            box(x-2,y-h-15,4,12,89)
            oval(x,y-h-16,4,4,203,INK)
            oval(x-1,y-h-17,2,2,200)
            line(32,(x-2,y-h-18),(x-1,y-h-18))

    # Chamfered 3x3 platform, inset maintenance tracks and access stairs.
    for z,c in [(13,INK),(11,93),(7,88),(4,94),(0,86)]:
        poly([(X+u,130+v+z) for u,v in
              [(-78,-6),(-12,-39),(12,-39),(78,-6),(78,6),(12,39),(-12,39),(-78,6)]],c)
    # Keep all geometry inside the stock foreground edge.
    for s in (-1,1):
        for j in range(5):
            u=X+s*(19+12*j)
            v=175-j*6
            line(94,(u,v),(u,v-9))
            line(35,(u+s,v-2),(u+s,v-8))
            if j%2:
                line(182,(u+s*3,v-6),(u+s*8,v-9))
    for s in (-1,1):
        for k in range(4):
            x=X+s*(60+4*k)
            line(93,(x,121+k*2),(x,137-k*2))
            line(37,(x+s,121+k*2),(x+s,137-k*2))
    # Reinforced circular bunker with twin exhaust stacks.
    for s in (-1,1):
        x=X+s*50
        stack(x,97,22 if damaged and s>0 else 45)
        stack(x+s*18,110,31)
        for i in range(3):
            d.line([(x+s*(14+i*4),111),(x+s*(14+i*4),128),(x,144)],INK,4)
            d.line([(x+s*(14+i*4),110),(x+s*(14+i*4),127),(x,143)],87,2)
    for y,r,h,c in [(128,66,10,94),(119,65,10,87),(113,63,7,93),
                    (108,62,6,201),(101,61,7,90),(97,58,6,85)]:
        drum(X,y,r,h,c)
    for s in (-1,1):
        for n in range(4):
            x=X+s*(17+n*12)
            y=126-n*4
            poly([(x-5,y),(x+5,y),(x+9,y+26),(x-9,y+26)],89,INK)
            box(x-4,y+5,8,15,94)
            for j in range(4):
                line(87,(x-3,y+7+j*3),(x+3,y+7+j*3))
    oval(X,Y,55,27,93,INK)
    for a in range(0,360,15):
        segment(43,55,a,a+14,86 if a%30 else 90)
        segment(39,44,a,a+14,184 if a%30 else 95)
        oval(*point(49,a+7),1,1,36)
    oval(X,Y,39,20,INK)
    oval(X,Y,36,18,12,91)
    for a in range(0,360,20):
        line(89,point(32,a),point(36,a))
        oval(*point(37,a),1,1,200 if a%40 else 182)
    lid=Image.new('L',SIZE)
    p=ImageDraw.Draw(lid)
    for r,c in [(40,INK),(39,84),(37,92),(35,87),(32,201),(30,95),(29,33)]:
        p.ellipse((X-r,Y-round(r*.68),X+r,Y+round(r*.68)),fill=c)
    mask=Image.new('L',(50,38))
    ImageDraw.Draw(mask).ellipse((0,0,49,37),255)
    lid.paste(badge(),(X-25,Y-19),mask)
    for dy in (-27,20):
        p.line((X,Y+dy,X,Y+dy+7),INK)
    for s in (-1,1):
        part=lid.crop((X-41 if s<0 else X,Y-28,X if s<0 else X+41,Y+29))
        shift=round(30*opening)
        im.paste(part,(X+shift*s-(41 if s<0 else 0),Y-28),part.point(lambda c:255 if c else 0))
        if shift:
            x=X+s*shift
            box(x-1,Y-21,2,42,89)
            for k in range(-18,19,6):
                line(185,(x-1,Y+k),(x+1,Y+k+2))
    if lift>0:
        rocket=Image.new('L',SIZE)
        rocket.paste(grub(),(X-34,135-round(130*lift)))
        q=ImageDraw.Draw(rocket)
        for dx in range(-33,34):
            lip=Y+round(17*math.sqrt(1-(dx/34)**2))
            q.line((X+dx,lip,X+dx,SIZE[1]-1),0)
        im.paste(rocket,(0,0),rocket.point(lambda c:255 if c else 0))
    for s in (-1,1):
        x=X+52*s
        drum(x,141,16,13,38 if not damaged else 89)
        drum(x,137,13,5,87)
        for i in range(5):
            line(INK,(x-6+i*3,135),(x-8+i*3,139))
        box(x-8,145,16,5,24)
        line(2 if damaged else 9,(x-6,147),(x+6,147))
        for j in range(3):
            box(x-10+7*j,153,5,4,185 if j%2==0 else 94)
    for n in range(7):
        box(108-n//2,154+4*n,22+n,4,88)
        line(36,(109-n//2,155+4*n),(129+n//2,155+4*n))
        for s in (-1,1):
            box(X+s*(15+n//2)-2,153+4*n,4,4,185 if n%2 else 94)
    if damaged:
        for x,y in [(83,131),(151,137),(61,144),(138,164),(173,146)]:
            poly([(x-6,y-3),(x,y-6),(x+5,y),(x+2,y+4),(x-4,y+2)],94)
            line(INK,(x-8,y-8),(x,y),(x-1,y+4),(x+7,y+9))
            line(186,(x-3,y-2),(x,y+1))
            line(6,(x,y),(x+1,y-2))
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
    flight=Image.new('L',(68,288))
    flight.paste(grub(),(0,12))
    path=MOD/'a8grub.shp'
    write_shp(str(path),68,288,[flight.tobytes(),bytes(68*288)],PAL)
    blob=path.read_bytes()
    w,h,frames=load_shp(blob)
    assert decode(blob,frames[0],w,h)==flight.tobytes()
    idle=[frame(d) for d in (False,True)]
    ready=[frame(d,1,1) for d in (False,True)]
    opening=[frame(d,min(1,i/7),max(0,(i-7)/8)) for d in (False,True) for i in range(16)]
    closing=[frame(d,1-i/15) for d in (False,True) for i in range(16)]
    assert opening[0]==idle[0]==closing[15] and opening[15]==ready[0]
    pack('a8silo',[bytes(SIZE[0]*SIZE[1])]*3)
    for phase,frames in zip('efgh',[idle,opening,ready,closing]):
        pack('a8silo_'+phase,frames)
    build=[]
    for i in range(20):
        offset=round(124*(1-i/19))
        im=Image.frombytes('L',SIZE,idle[0])
        stage=Image.new('L',SIZE)
        stage.paste(im,(0,offset))
        ImageDraw.Draw(stage).rectangle((0,188,237,201),0)
        build.append(stage.tobytes())
    assert build[-1]==idle[0]
    pack('a8silomk',build)
    def view(raw,size=SIZE):
        im=Image.frombytes('P',size,raw)
        colors=PAL.copy()
        colors[16:32]=[(135-i*8,215-i*12,251-i*9) for i in range(16)]
        im.putpalette(bytes(c for rgb in colors for c in rgb))
        im.info['transparency']=0
        return im.convert('RGBA')
    icon=Image.new('RGBA',(60,48))
    sky=ImageDraw.Draw(icon)
    for y in range(48):
        sky.line((0,y,59,y),(88+2*y,140+y,184+y) if y<28 else (181-y,170-y,138-y))
    silo=view(idle[0])
    silo=silo.crop(silo.getbbox())
    silo.thumbnail((58,46),Image.Resampling.LANCZOS)
    icon.alpha_composite(silo,((60-silo.width)//2,47-silo.height))
    raw=find_asset('cameo.pal')
    cp=[tuple(c*4 for c in raw[i:i+3]) for i in range(0,768,3)]
    write_shp(str(MOD/'a8rdicon.shp'),60,48,[quantize(icon,cp)],cp)
    out=ROOT/'assets/generated/red_silo'
    out.mkdir(exist_ok=True)
    sheet=Image.new('RGB',(724,516),'#14292e')
    flight_view=Image.new('RGB',(224,190),'#bdcbb3')
    projectile=view(flight.tobytes(),flight.size).crop((0,0,68,170))
    flight_view.paste(projectile,(78,14),projectile)
    flight_view.resize((448,380),Image.Resampling.NEAREST).save(out/'flight.png')
    dr=ImageDraw.Draw(sheet)
    def label(x,y,t):
        dr.text((x,y),t,font=ImageFont.truetype('C:/Windows/Fonts/msyhbd.ttc',16),anchor='mm',fill='#ffdf96')
    label(362,24,'A87REDBOMB    /    小红点炸弹发射井')
    for j,(f,title) in enumerate(zip([idle[0],opening[10],ready[0],idle[1],closing[0],ready[1]],
                                     ['待命','开井','就绪','受损','发射后','受损就绪'])):
        x=126+j%3*236
        y=47+232*(j//3)
        dr.rounded_rectangle((x-112,y,x+112,y+190),8,fill='#bdcbb3')
        im=view(f)
        sheet.paste(im,(x-119,y),im)
        label(x,y+210,title)
    sheet.save(out/'preview.png')

if __name__=='__main__':
    main()
