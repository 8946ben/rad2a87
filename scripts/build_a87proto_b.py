"""Compile the B prototype into the 285-frame BruteSequence plus shadow slots."""
import math
from PIL import Image, ImageDraw, ImageFont
from a87proto_to_shp import load_palette, write_shp
from build_a87_infantry_helmets import load_shp, decode
from build_a87n_cameo import MOD, ROOT, FONT_CN

OUT=ROOT/'assets/generated/proto_views'
SIZE=(134,96)

def pose(base,direction,action,step,count):
    angle=direction*math.pi/4
    dx,dy=-math.sin(angle),-math.cos(angle)
    phase=step*math.tau/count
    wave=math.sin(phase)
    beat=math.sin(phase/2)**2
    lean=rise=turn=0
    stride=0
    if action=='walk':
        stride=wave
        lean=wave*2
        rise=abs(wave)*3
    elif action in ('strike','rush'):
        thrust=(0,-2,-3,-2,3,7,6,4,2,0)[step]
        lean=thrust*(1 if action=='strike' else 1.35)
        rise=-abs(thrust)*.55
        turn=-dx*thrust*.6
    elif action=='rest':
        rise=-beat*3
        turn=wave*5
    elif action=='cheer':
        rise=beat*5
        turn=wave*6
    elif action=='fall':
        t=min(1,step/11)
        turn=(1 if direction==3 else -1)*77*t
        rise=-20*t
    elif action=='drop':
        rise=3
    else:
        return base
    # Keep the face together. The lower body contracts and the feet alternate.
    im=Image.new('L',(72,64))
    for row in range(44):
        f=min(1,(43-row)/12)
        offset=round(lean*dx*f)
        y=10+row-round((rise-lean*dy*.5)*f)
        if row<10:
            offset+=round((10-row)*wave*.18)
        if row>=39 and action=='walk':
            for x in range(40):
                c=base.getpixel((x,row))
                if c:
                    sign=1 if (x//8)%2 else -1
                    im.putpixel((16+x+offset+round(sign*stride*dx),
                                 y-round(max(0,sign*stride)*(row-38)*.45)),c)
        else:
            strip=base.crop((0,row,40,row+1))
            im.paste(strip,(16+offset,y))
            if row and y>last+1:
                im.paste(strip,(16+offset,y-1))
        last=y
    if turn:
        im=im.rotate(turn,resample=Image.Resampling.NEAREST,expand=True)
    im=im.crop(im.getbbox())
    if action=='fall':
        im=im.resize((im.width,max(8,round(im.height*(1-.74*t)))),Image.Resampling.NEAREST)
    return im.crop(im.getbbox())

def main():
    pal=load_palette()
    src=(OUT/'proto_b_views.shp').read_bytes()
    w,h,records=load_shp(src)
    assert (w,h,len(records))==(*SIZE,8)
    ready=[bytes(decode(src,r,w,h)) for r in records]
    base=[Image.frombytes('L',SIZE,b).crop((47,12,87,56)) for b in ready]
    frames=ready.copy()
    # Exact order of [BruteSequence] in artmd.ini.
    for action,count,directions in [('walk',6,range(8)),('rest',15,[4,6]),
                                    ('fall',15,[3,5]),('strike',10,range(8)),
                                    ('rush',10,range(8)),('cheer',8,[6]),('drop',1,[4])]:
        for direction in directions:
            for step in range(count):
                piece=pose(base[direction],direction,action,step,count)
                im=Image.new('L',SIZE)
                im.paste(piece,((w-piece.width)//2,56-piece.height))
                frames.append(im.tobytes())
    assert len(frames)==285
    for index,f in enumerate(frames):
        x,y,r,b=Image.frombytes('L',SIZE,f).getbbox()
        assert b==56 and y>0 and abs(x+r-w)<=1,(index,x,y,r,b)
        assert not set(f).intersection({1,*range(16,32)})
    frames.extend([bytes(w*h)]*285)
    path=MOD/'a87proto.shp'
    write_shp(str(path),w,h,frames,pal)
    blob=path.read_bytes()
    ww,hh,records=load_shp(blob)
    assert (ww,hh,len(records))==(w,h,570)
    assert all(decode(blob,r,w,h)==f for r,f in zip(records,frames))
    sheet=Image.new('RGB',(688,210),'#192e31')
    d=ImageDraw.Draw(sheet)
    for j,(i,label) in enumerate([(4,'待命'),(29,'行进'),(151,'攻击'),(63,'休息')]):
        im=Image.frombytes('P',SIZE,frames[i])
        im.putpalette(bytes(c for rgb in pal for c in rgb))
        im.info['transparency']=0
        im=im.convert('RGBA').crop((39,4,95,58)).resize((168,162),Image.Resampling.NEAREST)
        x=86+172*j
        d.rounded_rectangle((x-82,6,x+82,169),8,fill='#d2dcc5')
        sheet.paste(im,(x-84,6),im)
        d.text((x,189),label,font=ImageFont.truetype(FONT_CN,16),anchor='mm',fill='#ffe1ab')
    sheet.save(OUT/'active.png')

if __name__=='__main__':
    main()
