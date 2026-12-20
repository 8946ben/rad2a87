"""A8 administrator, native indexed sprites."""
from PIL import Image, ImageDraw, ImageFont
from a87proto_to_shp import load_palette, write_shp
from build_a87_infantry_helmets import load_shp, decode
from build_a87n_cameo import MOD, ROOT, FONT_CN, find_asset, quantize
from build_zjtr_mcv_assets import shadow_frame

SIZE = (200,214)
PAL = load_palette()
INK = 166

def frame(hurt,t=0):
    im=Image.new('L',SIZE)
    d=ImageDraw.Draw(im)
    def oval(x,y,w,h,c):
        d.ellipse((x-w,y-h,x+w,y+h),c)
    def poly(c,*pts):
        d.polygon(pts,c,INK)
    def band(y,r,c):
        for j,k in [(4,INK),(2,93),(1,82),(0,c)]:
            oval(100,y+j,r,r//3,k)
    # Generator plinth and cooling stacks
    for y,c in [(109,INK),(106,93),(103,82),(102,89)]:
        poly(c,(71,y),(100,y-14),(129,y),(100,y+14))
    band(102,23,92)
    for x in (81,119):
        top=85 if hurt and x==119 else 70
        for i,c in enumerate([INK,89,82,87,92,INK]):
            d.rectangle((x-6+2*i,top,x-5+2*i,101),c)
        for y in (101,96,top):
            oval(x,y,7,3,INK)
            oval(x,y-2,6,2,88)
            oval(x,y-2,4,1,95)
        for j in range(4):
            d.line((x-4,92-j*3,x+3,92-j*3),INK)
            d.line((x-3,92-j*3,x,92-j*3),6 if hurt else 9 if j==t%4 else 2)
    band(101,17,22)
    for i,c in enumerate([INK,88,83,81,86,91,94,INK]):
        d.rectangle((84+i*4,68,87+i*4,100),c)
    d.rounded_rectangle((90,80,109,104),5,95,INK,2)
    poly(180 if not hurt else 186,(100,82),(106,82),(101,90),(106,90),(95,102),(98,94),(93,94))
    band(75,19,23)
    band(70,21,94)
    # Signal stalks
    for x,dx in [(88,-8),(112,8)]:
        end=(124,31) if hurt and dx>0 else (x+dx,17)
        d.line([(x,40),(x,28),end],INK,4)
        d.line([(x-1,40),(x-1,28),(end[0]-1,end[1])],87,1)
        oval(*end,5,5,INK)
        oval(*end,4,4,93 if hurt and dx>0 else 185)
        oval(end[0]-1,end[1]-1,3,3,(6 if hurt else 176) if t<7 else 184)
        d.point((end[0]-2,end[1]-2),32)
    # Porcelain mascot, oversized eyes and single tooth
    oval(100,55,22,19,INK)
    oval(100,54,21,18,86)
    oval(98,53,19,17,97)
    oval(97,51,18,17,34)
    for x in (88,103):
        oval(x,53,6,7,INK)
        oval(x,53,5,6,32)
        if hurt and x==103:
            d.line([(100,50),(106,56)],INK,2)
            d.line([(100,56),(106,50)],INK,2)
        elif t==9:
            d.line((x-4,54,x+4,54),INK,2)
        else:
            oval(x-1,54,2,3,INK)
            d.point((x-2,53),32)
    poly(8,(89,61),(101,60),(99,65),(95,67),(92,66))
    d.rectangle((94,61,96,63),32)
    d.line((95,65,98,64),6)
    # Navy peaked cap with gold piping
    poly(94,(80,44),(74,34),(79,29),(99,24),(119,27),(125,33),(117,45),(98,43))
    poly(23,(76,34),(98,25),(118,28),(121,32),(96,36),(81,40))
    d.line([(79,33),(98,26),(114,28)],82)
    d.line([(81,41),(97,38),(118,37)],182,2)
    poly(95,(81,42),(97,40),(113,42),(104,46),(84,47),(76,45))
    d.line([(78,45),(88,46),(104,45)],184)
    # Headset
    for x,r in [(79,4),(119,7)]:
        oval(x,54,r,10,INK)
        oval(x,53,r-1,8,88)
        oval(x,54,r-2,6,94)
        oval(x,53,r-3,4,200 if hurt else 22)
    d.line([(119,57),(115,65),(105,66)],INK,3)
    oval(105,66,3,2,INK)
    d.line((104,65,106,65),6 if hurt else 9)
    if hurt:
        poly(INK,(108,28),(113,26),(120,29),(116,35),(110,38),(113,32))
        d.line([(110,41),(108,46),(112,49),(110,54)],INK)
        d.line([(85,83),(90,88),(86,96),(92,101)],INK,2)
        for x in (116,120,123):
            d.line((x,81,x-2,75+x%4),INK,2)
            d.point((x-2,75+x%4),6)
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
    pack('a8admin',idle+[idle[1]])
    pack('a8admin_a',[frame(h,t) for h in (False,True) for t in range(12)])
    build=[]
    for i in range(20):
        offset=round(90*(1-i/19))
        im=Image.frombytes('L',SIZE,idle[0])
        stage=Image.new('L',SIZE)
        stage.paste(im,(0,offset))
        ImageDraw.Draw(stage).rectangle((0,124,199,213),0)
        build.append(stage.tobytes())
    assert build[-1]==idle[0]
    pack('a8admk',build)
    def view(raw):
        im=Image.frombytes('P',SIZE,raw)
        colors=PAL.copy()
        colors[16:32]=[(135-i*8,215-i*12,251-i*9) for i in range(16)]
        im.putpalette(bytes(c for rgb in colors for c in rgb))
        im.info['transparency']=0
        return im.convert('RGBA')
    icon=Image.new('RGBA',(60,48),(37,48,63,255))
    icon.alpha_composite(view(idle[0]).crop((60,24,140,71)).resize((60,35),Image.Resampling.LANCZOS))
    di=ImageDraw.Draw(icon)
    di.rectangle((0,35,59,47),fill='#151822')
    di.text((30,46),'A8管理员',font=ImageFont.truetype(FONT_CN,10),fill='white',anchor='ms')
    raw=find_asset('cameo.pal')
    cp=[tuple(c*4 for c in raw[i:i+3]) for i in range(0,768,3)]
    write_shp(str(MOD/'a8adicon.shp'),60,48,[quantize(icon,cp)],cp)
    out=ROOT/'assets/generated/a8admin'
    out.mkdir(exist_ok=True)
    sheet=Image.new('RGB',(168,132),'#d2dcc5')
    for i,f in enumerate(idle):
        im=view(f).crop((58,0,142,132))
        sheet.paste(im,(84*i,0),im)
    sheet.resize((672,528),Image.Resampling.NEAREST).save(out/'preview.png')

if __name__=='__main__':
    main()
