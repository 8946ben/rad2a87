"""A8 BBQ: indexed truck voxels, roadside stall, and 284-pose cooks."""
import math
import struct
from PIL import Image, ImageDraw, ImageFont
from build_a87n_cameo import MOD, ROOT, FONT_CN, find_asset, quantize
from build_a87_infantry_helmets import load_shp, decode
from a87proto_to_shp import load_palette, write_shp
from build_zjtr_mcv_assets import shadow_frame, write_identity_hva

PAL=load_palette()
INK=166
FLAG=ROOT/'漫画/ref/146aae3df8dcd100d0ea792b348b4710b8122ff7.jpg'
OUT=ROOT/'assets/generated/a8bbq'
GRADES=[('',4,'g'),('b',193,'b'),('y',179,'y')]

def indexed(photo):
    slots=[i for i in range(2,256) if not 16<=i<=31]
    data=quantize(photo.convert('RGBA'),[(0,0,0)]+[PAL[i] for i in slots])
    return Image.frombytes('L',photo.size,bytes(slots[i-1] for i in data))

def view(im):
    p=Image.frombytes('P',im.size,im.tobytes())
    colors=PAL.copy()
    colors[16:32]=[(135-i*8,215-i*12,251-i*9) for i in range(16)]
    p.putpalette(bytes(v for rgb in colors for v in rgb))
    p.info['transparency']=0
    return p.convert('RGBA')

def pack(key,images,shadow=True):
    w,h=images[0].size
    frames=[im.tobytes() for im in images]
    frames.extend([shadow_frame(f,w,h,dx=8,dy=5) if shadow else bytes(w*h) for f in frames])
    path=MOD/(key+'.shp')
    write_shp(str(path),w,h,frames,PAL)
    b=path.read_bytes()
    ww,hh,records=load_shp(b)
    assert (ww,hh,len(records))==(w,h,len(frames))
    assert all(decode(b,r,w,h)==f for f,r in zip(frames,records))

def truck():
    v={}
    def box(x,y,z,w,h,d,c):
        for i in range(x,x+w):
            for j in range(y,y+h):
                for k in range(z,z+d):
                    v[i,j,k]=c
    # Chassis, whitewall wheels, lacquered serving counter.
    box(2,3,6,60,24,5,94)
    box(1,2,10,62,26,3,87)
    box(2,3,13,60,24,7,202)
    box(0,1,19,64,28,2,185)
    for y in (1,28):
        for x in (11,52):
            for i in range(-7,8):
                for j in range(-7,8):
                    r=i*i+j*j
                    if r<=49:
                        box(x+i,y-1,7+j,1,3,1,88 if r<6 else 95 if r<17 else 84 if r<24 else INK)
        for x in (22,30,38):
            box(x,y,12,6,1,7,106)
            box(x+1,y,13,4,1,5,181)
    # Driver's cab, lamps and bumper.
    box(48,3,20,14,24,10,94)
    box(48,2,29,15,26,2,33)
    box(61,4,22,2,22,6,2)
    box(62,14,22,1,2,7,94)
    box(63,3,20,1,24,2,93)
    box(63,14,22,1,2,7,94)
    box(64,2,10,1,26,2,88)
    for y in (3,25):
        box(50,y,22,9,2,6,2)
        box(62,y,15,3,3,3,179)
    box(63,8,13,1,14,5,INK)
    for z in (14,16):box(64,9,z,1,12,1,88)
    # Open charcoal griddle on either side with rows of skewers.
    for x in (4,44):
        for y in (4,25):
            box(x,y,20,2,2,20,108)
            box(x,y,23,2,2,2,182)
    box(9,2,21,32,26,3,95)
    box(10,3,24,30,24,1,201)
    for x in range(11,41,4):
        box(x,0,25,1,30,1,181)
        for y in (3,8,13,18,23):
            box(x-1,y,25,3,3,3,186 if (y+x)%3 else 103)
            box(x,y,28,1,3,1,181)
    for y in (4,24):
        for x,c in ((6,200),(43,184)):
            box(x-1,y-1,21,3,3,6,c)
            box(x,y,27,1,1,2,32)
    # Scalloped striped canopy, paper lanterns and flue.
    for y in range(30):
        for x in range(48):
            z=43-abs(y-15)//3
            c=201 if (x//6)%2==0 else 34
            box(x,y,z,1,1,2,c)
            if y in (0,29):
                box(x,y,z-3-int(x%6 in (2,3)),1,1,4,c)
    for y in (1,28):
        for x in (4,43):
            box(x-1,y-1,29,3,3,7,108)
            box(x-2,y-1,30,5,3,5,200)
            box(x,y-1,30,1,3,5,180)
    box(2,11,40,5,6,12,94)
    box(1,10,52,7,8,2,87)
    box(2,11,54,5,6,1,INK)
    # Two printed faces, with a slight wave across the free edge.
    flag=indexed(Image.open(FLAG).resize((29,29),Image.Resampling.LANCZOS))
    box(10,14,44,2,2,34,108)
    box(10,14,76,2,2,2,181)
    for i in range(29):
        y=14+round(math.sin(i/5))
        box(12+i,y,45,1,2,31,185)
        for j in range(29):
            for side in (0,1):
                v[12+i,y+side,74-j]=flag.getpixel((i if side else 28-i,j))
    return v

def write_truck(v):
    # Reuse only the single-section header, palette and identity transform.
    template=(MOD/'zjtrmcv.vxl').read_bytes()
    header=bytearray(template[:830])
    tail=bytearray(template[-92:])
    w,h,d=65,30,78
    n=w*h
    body=bytearray(8*n)
    # Axis normals of flat metal panels in the RA2 normal table.
    faces=[(0,0,1,152),(0,-1,0,231),(0,1,0,186),(1,0,0,105),(-1,0,0,6),(0,0,-1,146)]
    for j in range(n):
        x,y=j%w,j//w
        col={}
        for z in range(d):
            if (x,y,z) not in v:continue
            for dx,dy,dz,normal in faces:
                if (x+dx,y+dy,z+dz) not in v:
                    col[z]=bytes((v[x,y,z],normal))
                    break
        start=len(body)-8*n
        z=0
        while col and z<d:
            prev=z
            while z<d and z not in col:z+=1
            lo=z
            while z in col:z+=1
            body.extend((lo-prev,z-lo))
            for k in range(lo,z):body.extend(col[k])
            body.append(z-lo)
        struct.pack_into('<i',body,j*4,start if col else -1)
        struct.pack_into('<i',body,4*n+j*4,len(body)-8*n-1 if col else -1)
    struct.pack_into('<I',header,28,len(body))
    struct.pack_into('<III',tail,0,0,4*n,8*n)
    struct.pack_into('<6f4B',tail,64,-w/2,-h/2,0,w/2,h/2,d,w,h,d,4)
    (MOD/'a8bbq.vxl').write_bytes(header+body+tail)
    write_identity_hva(MOD/'a8bbq.hva','BODY','A8BBQ')

def stall(hurt):
    im=Image.new('L',(210,220))
    g=ImageDraw.Draw(im)
    def box(x,y,w,h,c):
        g.rectangle((x,y,x+w-1,y+h-1),c,INK)
    def poly(c,*pts):g.polygon(pts,c,INK)
    for y,c in [(117,INK),(114,93),(111,87)]:
        poly(c,(48,y),(105,y-28),(162,y),(105,y+28))
    for x in range(68,132,8):
        g.line((x,103,x+32,119),94)
    # Chimney and support posts
    box(133,53,10,61,93)
    for y in (52,56,62):box(131,y,14,4,87)
    for x,y in [(65,61),(138,70),(100,82)]:
        box(x,y,5,49,106)
        g.line((x+1,y+1,x+1,y+45),185)
    poly(108,(56,93),(105,116),(105,137),(56,113))
    poly(106,(105,116),(152,93),(152,114),(105,137))
    for s in (-1,1):
        for j in range(4):
            x=105+s*(7+j*11)
            y=122-j*5
            box(x-4,y-4,9,11,202)
            g.line((x-2,y,x+2,y-2),180,2)
    poly(88,(52,92),(104,67),(158,92),(105,119))
    poly(INK,(56,92),(82,80),(126,101),(103,114))
    for j in range(9):
        x,y=61+j*5,96+j*2
        g.line((x,y,x+19,y-10),180)
        for k in (5,10,15):
            box(x+k-2,y-k//2-4,5,5,186 if j%2 else 201)
            g.point((x+k,y-k//2-3),179)
    for i,c in enumerate((200,180,2)):
        box(128+i*6,87-i*2,5,10,c)
        box(129+i*6,84-i*2,3,4,32)
    for x,y in [(63,69),(141,68),(103,85)]:
        box(x-2,y-4,5,18,108)
        g.ellipse((x-6,y,x+6,y+11),200,INK)
        g.line((x,y+2,x,y+9),179,2)
    # Roof planes and hanging valance.
    for j in range(10):
        x,y=51+j*5,60+j*2
        c=201 if j%2 else 33
        poly(c,(x,y),(x+5,y+2),(x+30,y-20),(x+25,y-22))
        poly(202 if j%2 else 82,(x,y),(x+5,y+2),(x+5,y+8),(x+2,y+9),(x,y+7))
    poly(202,(101,80),(126,58),(157,65),(157,71),(101,87))
    poly(34,(76,38),(125,58),(157,65),(107,44))
    for j in range(5):
        x,y=80+j*10,40+j*4
        g.line((x,y,x+29,y+6),201,4)
    g.line((77,38,126,58),108,2)
    box(86,6,4,48,107)
    box(87,5,46,41,185)
    im.paste(indexed(Image.open(FLAG).resize((39,39),Image.Resampling.LANCZOS)),(91,6))
    if hurt:
        for x,y in [(68,60),(115,75),(135,111),(91,121),(143,60)]:
            poly(INK,(x-8,y-5),(x+2,y-7),(x+7,y),(x+2,y+5),(x-4,y+3))
            g.line((x-3,y,x,y+2,x+5,y-1),186,2)
            g.point((x,y),6)
        poly(94,(118,5),(133,5),(133,23),(125,15),(123,19))
    return im

def chef(i,lamp):
    im=Image.new('L',(164,86))
    g=ImageDraw.Draw(im)
    # SlaveSequence uses eight directions starting north.
    start,count=next((start,n) for start,n in [(276,8),(228,6),(164,8),(116,6),(101,15),
                    (86,15),(71,15),(56,15),(8,6),(0,1)] if i>=start)
    face,step=divmod(i-start,count)
    if start in (56,71,86,101,276):face=4 if start==56 else 6
    t=step*math.tau/count
    side=-1 if face in (1,2,3) else 1
    back=face in (0,1,7)
    profile=face in (2,6)
    walk=start in (8,228)
    fall=start in (86,101)
    swing=start in (116,164)
    reach=round(4*(1-math.cos(t))) if swing else 0
    x=82+side*(reach//3+int(profile))
    y=47+reach//2+(round(2*math.sin(t)**2) if walk else 0)
    if fall:y+=min(9,step)
    def box(x,y,w,h,c):g.rectangle((x,y,x+w-1,y+h-1),c,INK)
    def oval(x,y,w,h,c):g.ellipse((x-w,y-h,x+w,y+h),c,INK)
    def limb(a,b,c,w):
        g.line((a,b),INK,w+2)
        g.line((a,b),c,w)
    for k in (-1,1):
        u=82+k*(2+round(3*math.sin(t)) if walk else 3)
        v=48-(max(0,round(k*3*math.cos(t))) if walk else 0)
        if not profile and walk:
            u=82+k*2
            v-=max(0,round(k*math.sin(t)*2))
        limb((x+k*2,y-9),(u,v),94,3)
        box(u-2,v-1,5,3,93)
    # White double-breasted jacket, contrasting apron and belt
    box(x-5,y-16,11,12,34)
    box(x-4,y-12,9,8,94)
    g.line((x-4,y-9,x+4,y-9),lamp,2)
    for k in (-1,1):
        g.point((x+k*2,y-13),INK)
    hand=x+side*(8 if profile else 6)
    hy=y-11+reach-(round(3*math.sin(t)) if start in (56,71,276) else 0)
    limb((x-side*4,y-14),(x-side*6,y-8),34,3)
    oval(x-side*6,y-7,2,2,97)
    if start==228:
        box(x-side*7-3,y-17,7,11,106)
        oval(x-side*7,y-17,3,2,182)
    oval(x,y-20,5 if profile else 6,6,97)
    if back:
        oval(x,y-20,5,5,106)
    else:
        if profile:
            oval(x+side*5,y-19,1,1,97)
            g.line((x-side*4,y-23,x-side*4,y-18),106,3)
        for k in ((side,) if profile else (-1,1)):
            xx=x+k*2+(0 if face==4 else side)
            g.line((xx,y-21,xx,y-20),INK)
        mid=x+(0 if face==4 else side*(3 if profile else 1))
        g.line((mid-2,y-18,mid-1,y-17,mid+1,y-17,mid+2,y-18),107)
    g.line((x-4,y-15,x+4,y-15),lamp,2)
    # Puffy hat with a hand-lettered 7x7 牛 badge.
    for dx in (-5,0,5):oval(x+dx,y-31-(dx==0)*2,4,4,32)
    g.rectangle((x-6,y-32,x+6,y-24),32)
    for k in (-1,1):
        g.line((x+k*6,y-29,x+k*6,y-24),INK)
        limb((x+k*6,y-33),(x+k*8,y-38),91,1)
        oval(x+k*8,y-38,2,2,lamp)
    g.rectangle((x-6,y-24,x+6,y-23),INK)
    g.line((x-5,y-24,x+5,y-24),lamp)
    for row,bits in enumerate(('0101000','0111110','1001000','0001000','1111111','0001000','0001000')):
        for col,b in enumerate(bits):
            if b=='1':g.point((x-3+col,y-32+row),203)
    # Pan handle ends at the wrist throughout the scoop cycle.
    limb((x+side*4,y-14),(hand,hy),34,3)
    px=hand+side*((7 if face in (0,4) else 9)+reach//3)
    py=hy-4+(reach//2 if swing else 0)
    if start==276:py-=8
    limb((hand,hy),(px,py),93,2)
    oval(hand,hy,2,2,97)
    oval(px,py,6,4,94)
    oval(px,py-1,6,3,86)
    oval(px,py-1,4,2,95)
    if start==228 or (swing and step>=count//2):
        for u in (-2,1):oval(px+u,py-2,2,1,184)
    if fall:
        tile=im.crop(im.getbbox())
        tile=tile.rotate(min(88,step*8)*(-side),expand=True,resample=Image.Resampling.NEAREST)
        tile=tile.crop(tile.getbbox())
        im=Image.new('L',im.size)
        im.paste(tile,(82-tile.width//2,50-tile.height))
    return im

def main():
    OUT.mkdir(exist_ok=True,parents=True)
    write_truck(truck())
    from a87_field_preview import files,vehicle
    files['a8bbq.vxl']=(MOD/'a8bbq.vxl').read_bytes()
    views=list(vehicle('a8bbq',False))
    states=[stall(False),stall(True)]
    pack('a8stall',states+[states[1]])
    build=[]
    for i in range(20):
        f=Image.new('L',states[0].size)
        f.paste(states[0],(0,round(112*(1-i/19))))
        ImageDraw.Draw(f).rectangle((0,146,209,219),0)
        build.append(f)
    assert build[-1]==states[0]
    pack('a8stlmk',build)
    raw=find_asset('cameo.pal')
    cp=[tuple(c*4 for c in raw[i:i+3]) for i in range(0,768,3)]
    def icon(key,pic,title):
        canvas=Image.new('RGBA',(60,48),'#29364b')
        pic=pic.copy()
        pic.thumbnail((60,35),Image.Resampling.LANCZOS)
        canvas.alpha_composite(pic,((60-pic.width)//2,35-pic.height))
        d=ImageDraw.Draw(canvas)
        d.rectangle((0,35,59,47),fill='#161921')
        d.text((30,46),title,font=ImageFont.truetype(FONT_CN,11),fill='white',anchor='ms')
        write_shp(str(MOD/(key+'icon.shp')),60,48,[quantize(canvas,cp)],cp)
    icon('a8bb',views[0],'A8烤串')
    sheet=Image.new('RGB',(920,762),'#14292e')
    pen=ImageDraw.Draw(sheet)
    def panel(x,y,w,h,pic,label,scale):
        pen.rounded_rectangle((x,y,x+w,y+h),8,fill='#d2dcc5')
        pic=pic.crop(pic.getbbox())
        scale=min(scale,(w-8)/pic.width,(h-8)/pic.height)
        pic=pic.resize((round(pic.width*scale),round(pic.height*scale)),Image.Resampling.NEAREST)
        sheet.paste(pic,(x+(w-pic.width)//2,y+(h-pic.height)//2),pic)
        pen.text((x+w//2,y+h+18),label,anchor='mm',font=ImageFont.truetype(FONT_CN,16),fill='#ffdfa1')
    for j,pic in enumerate([views[0],views[2],view(states[0]),view(states[1])]):
        panel(12+j*226,12,218,258,pic,['A8烤串 · 右前','左后','展开','受损'][j],1.7)
    for rank,(suffix,lamp,code) in enumerate(GRADES):
        frames=[chef(i,lamp) for i in range(284)]
        assert all(im.getbbox() and im.getbbox()[1]>0 for im in frames)
        pack('a87miner'+suffix,frames,False)
        icon('a8c'+code,view(frames[4]).crop((65,5,106,50)),['矿工','蓝矿工','黄矿工'][rank])
        for j,k in enumerate((4,27,137,249,3)):
            panel(12+j*181,312+rank*150,173,113,view(frames[k]),
                  ['待命','行进','采矿','搬运','左前'][j],3)
    sheet.save(OUT/'preview.png')

if __name__=='__main__':
    main()
