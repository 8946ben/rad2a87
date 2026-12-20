"""Compile A8 Star directly on the unittem indexed grid using DesoSequence."""
from math import sin, pi
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageFilter
from a87deso_anim import ACTIONS, TOTAL_FRAMES
from a87proto_to_shp import load_palette, write_shp
from build_a87_infantry_helmets import load_shp, decode

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT/'assets/generated/a8star'
MOD = ROOT/'mod'
PAL = load_palette()
DARK = 164

# 区 on the 13 x 11 deployment placard.
SIGN = (
    ".............",
    ".xxxxxxxxxxx.",
    ".xx..........",
    ".xx.xx...xx..",
    ".xx..xx.xx...",
    ".xx...xxx....",
    ".xx..xx.xx...",
    ".xx.xx...xx..",
    ".xx..........",
    ".xxxxxxxxxxx.",
    ".............",
)

def pose(action, facing, i, count):
    t = i/max(1,count-1)
    step = sin(2*pi*i/count) if action in ('walk','crawl') else 0
    down = int(action in ('crawl','fireprone'))
    if action in ('up','down'):
        down = t if action=='down' else 1-t
    deploy = t if action=='deploy' else int(action=='deployedfire')
    fall = t if action.startswith('die') else 0
    wave = sin(t*pi) if action.startswith('idle') or 'fire' in action else 0
    side = [0,-1,-2,-1,0,1,2,1][facing]
    back = facing in (0,1,7)
    im = Image.new('L',(64,60))
    d = ImageDraw.Draw(im)
    x = 32+round(step*side*.55)
    y = 23+round(5*down+3*deploy+7*fall+abs(step)-wave)
    def box(l,u,r,b,c):
        d.rectangle((x+l,y+u,x+r,y+b),fill=c)
    def oval(l,u,r,b,c):
        d.ellipse((x+l,y+u,x+r,y+b),fill=c)
    def line(points,c,width=1):
        d.line([(x+a,y+b) for a,b in points],fill=c,width=width)
    def poly(points,c):
        d.polygon([(x+a,y+b) for a,b in points],fill=c)

    # Boots and a cocoon coat with overlapping horizontal down chambers.
    for sign in (-1,1):
        leg = sign*2+round(step*sign*(1+abs(side)))
        foot = 43-round(max(0,step*sign)*2)
        d.line((x+sign*2,y+7,x+leg,foot),fill=98,width=2)
        d.rectangle((x+leg-1+min(side,0)//2,foot-2,x+leg+1+max(side,0)//2,foot),fill=108)
        d.point((x+leg,foot-2),fill=96)
    hem = min(17,42-y)
    for n,radius in enumerate((6,8,8,6)):
        k = round(5+(hem-7)*n/3)
        oval(-radius,k-2,radius,k+2,98)
        oval(-radius,k-1,radius-1,k+1,96)
        oval(-radius+1,k-1,radius-2,k,32)
        if not back and n:
            button = side*2
            box(button,k-1,button+1,k,102)
            box(button,k-1,button,k-1,97)
    for sign in (-1,1):
        reach = round(6*wave) if sign==1 else 0
        if action.startswith('fire') and side:
            reach = round(4*wave)
        a = sign*(7+round(wave))+round(sign*step)
        if sign==1 and action=='idle2':
            a += round(5*wave)
            reach += round(4*wave)
        b = 8-reach-round(3*deploy)
        line([(3*sign,4),(a,b)],37,4)
        line([(3*sign,4),(a,b)],32,2)
        oval(a-1,b,a+1,b+2,97)

    # Silver bob, bangs and expression.
    oval(-10,-10,10,4,39)
    oval(-9,-9,9,3,32)
    for sign in (-1,1):
        poly([(sign*6,-5),(sign*9,-5),(sign*9,1),(sign*11,2),
              (sign*9,4),(sign*6,5),(sign*7,2)],32)
        line([(sign*9,-3),(sign*9,1),(sign*10,2)],36)
    if not back:
        f = side*2 if abs(side)<2 else side*3
        oval(max(-9,f-7),-7,min(9,f+7),4,96)
        poly([(f-6,-6),(f+5,-6),(f+4,-3),(f+2,-4),(f+2,-2),
              (f-2,-5),(f-1,-3),(f-4,-4),(f-6,-2)],32)
        for j in (-3,3):
            if abs(side)==2 and side*j>0:
                continue
            k = f+j
            if deploy or wave>.6:
                line([(k-1,0),(k,-1),(k+1,0)],110)
            else:
                box(k-1,-1,k+1,-1,165)
                box(k-1,0,k,0,108)
                box(k,1,k,1,106)
                box(k,0,k,0,32)
            box(k,2,k+1,2,100)
        box(f,2,f+1,2,108)
        box(f,3,f,3,6)
        if side<=0:
            oval(6,-6,10,-2,40)
            oval(6,-6,10,-3,32)
            box(7,-4,7,-4,DARK)
            box(9,-4,9,-4,DARK)
    else:
        for j in (-4,0,4):
            line([(j,-2),(j+1-side,3)],36)
        if side:
            oval(7*side-1,-4,7*side+1,0,97)
    # Gold hard hat with a dark band and white blue-marked badge.
    oval(-9,-15,9,-5,186)
    oval(-8,-15,8,-6,247)
    line([(-5,-11),(-3,-13),(0,-13)],5)
    line([(0,-14),(1,-10),(1,-8)],185)
    box(-8,-10,8,-9,161)
    oval(-9+side,-9,9+side,-6,186)
    box(-8,-9,8,-9,185)
    box(-8+side,-8,8+side,-7,182)
    if not back or side:
        m = side*2-1 if not back else -side*6
        box(m-3,-12,m+3,-8,162)
        box(m-3,-12,m+2,-9,32)
        for j in (-2,0,2):
            box(m+j,-11,m+j,-10,10)
    for sign in (-1,1):
        p = sign*(7 if abs(side)<2 else 4)+round(step)
        line([(sign*4,-13),(p,-19)],33)
        oval(p-2,-21,p+1,-18,32)
    if not back:
        for sign in (-1,1):
            poly([(side,6),(side+4*sign,4),(side+4*sign,8),(side+2*sign,8),
                  (side+3*sign,10),(side+sign,9)],102)
            line([(side,6),(side+3*sign,5),(side+3*sign,7)],6)
        box(side,6,side,7,32)
    if action=='idle1':
        elbow = 9+round(4*wave)
        hand = 8-round(15*wave)
        for c,width in [(104,6),(33,4)]:
            line([(-5,5),(-elbow,5-round(5*wave)),(-10,hand)],c,width)
            line([(5,5),(10,7),(6,10)],c,width)
        oval(-11,hand-1,-8,hand+1,96)
        oval(5,9,7,11,96)
    if deploy>.28:
        top = round(5-6*deploy-wave)
        box(-7,top,7,top+12,104)
        box(-6,top+1,6,top+11,32)
        for row,pixels in enumerate(SIGN,1):
            for col,key in enumerate(pixels,-6):
                if key != '.':
                    d.point((x+col,y+top+row),DARK)
        for a in (-7,7):
            oval(a-1,top+5,a+1,top+7,97)
    if fall:
        im = im.rotate(round(fall*(86 if action=='die1' else -87)),center=(x,y))
    im = im.crop(im.getbbox())
    if fall>.55:
        im = im.resize((im.width,round(im.height*(1-.45*(fall-.55)))),Image.Resampling.NEAREST)
    canvas = Image.new('L',(126,88))
    canvas.paste(im,((126-im.width)//2,49-im.height))
    mask = canvas.point(lambda c:255 if c else 0)
    border = mask.filter(ImageFilter.MaxFilter(3))
    return Image.composite(canvas,border.point(lambda c:DARK if c else 0),mask).tobytes()

def main():
    frames = []
    for action,start,count,stride,single in ACTIONS:
        assert start==len(frames)
        for face in (range(8) if single is None else [single]):
            frames.extend(pose(action,face,i,count) for i in range(count))
    assert len(frames)==TOTAL_FRAMES
    path = MOD/'a87deso.shp'
    write_shp(str(path),126,88,frames+[None]*TOTAL_FRAMES,PAL)
    data = path.read_bytes()
    w,h,headers = load_shp(data)
    sprites = []
    for i,raw in enumerate(frames):
        buf = decode(data,headers[i],w,h)
        assert buf==raw and not set(buf).intersection([1,*range(16,32)])
        p = Image.frombytes('P',(w,h),bytes(buf))
        p.putpalette(bytes(c for rgb in PAL for c in rgb))
        p.info['transparency']=0
        sprites.append(p.crop(p.getbbox()).convert('RGBA'))
    OUT.mkdir(exist_ok=True)
    sheet = Image.new('RGB',(632,500),'#172b32')
    draw = ImageDraw.Draw(sheet)
    def text(x,y,t,size=14,color='#ffe0a2',anchor='mm'):
        draw.text((x,y),t,font=ImageFont.truetype('C:/Windows/Fonts/msyhbd.ttc',size),fill=color,anchor=anchor)
    text(16,25,'A8明星    /    A87DESO',20,anchor='lm')
    text(616,25,'1×   实机背景合成',14,'#d8eae1','rm')
    field = Image.open(next((ROOT/'docs/evidence/stagef').glob('a87_spy_coldload*105026_blue.png')))
    sheet.paste(field.crop((16,226,616,308)),(16,50))
    for j,i in enumerate([4,3,2,1,0,7,6,5]):
        s = sprites[i]
        sheet.paste(s,(54+j*75-s.width//2,110-s.height),s)
    for j,(i,label) in enumerate([(4,'正面'),(3,'左前'),(2,'左侧'),(1,'左后'),(0,'背面'),(27,'行进'),(63,'扶帽'),(298,'部署治疗')]):
        x,y = 91+150*(j%4),213+172*(j//4)
        draw.rounded_rectangle((x-71,y-73,x+71,y+70),radius=7,fill='#b6c9bb')
        s = sprites[i]
        big = s.resize((s.width*3,s.height*3),Image.Resampling.NEAREST)
        sheet.paste(big,(x-big.width//2,y-big.height//2),big)
        text(x,y+85,label)
    text(316,485,'3× 像素细节    /    unittem.pal    /    322 帧动作',13,'#d8eae1')
    sheet.save(OUT/'preview.png')
    previous = ROOT/'rad2/a87deso.shp'
    if previous.exists() and previous.read_bytes()!=data:
        old = previous.read_bytes()
        ow,oh,seq = load_shp(old)
        sheet = Image.new('RGB',(632,290),'#172b32')
        draw = ImageDraw.Draw(sheet)
        for col,title in enumerate(['上一版','新版']):
            cx = 158+316*col
            text(cx,21,title,16)
            sheet.paste(field.crop((16,226,316,296)),(cx-150,40))
            draw.rounded_rectangle((cx-150,116,cx+149,278),radius=6,fill='#b6c9bb')
            for j,i in enumerate([4,3,63]):
                s = sprites[i]
                if not col:
                    p = Image.frombytes('P',(ow,oh),bytes(decode(old,seq[i],ow,oh)))
                    p.putpalette(bytes(c for rgb in PAL for c in rgb))
                    p.info['transparency']=0
                    s = p.crop(p.getbbox()).convert('RGBA')
                xx = cx+96*(j-1)
                sheet.paste(s,(xx-s.width//2,97-s.height),s)
                big = s.resize((s.width*3,s.height*3),Image.Resampling.NEAREST)
                sheet.paste(big,(xx-big.width//2,265-big.height),big)
        sheet.save(OUT/'compare.png')

if __name__=='__main__':
    main()
