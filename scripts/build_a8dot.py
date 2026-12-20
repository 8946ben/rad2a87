"""A8 signal tower, native indexed sprites."""
from PIL import Image, ImageDraw, ImageFont
from a87proto_to_shp import load_palette, write_shp
from build_a87_infantry_helmets import load_shp, decode
from build_a87n_cameo import MOD, ROOT, FONT_CN, find_asset, quantize
from build_zjtr_mcv_assets import shadow_frame

SIZE = (200,360)
PAL = load_palette()
INK = 166

def frame(broken=False,spent=False,t=0):
    im=Image.new('L',(140,240))
    d=ImageDraw.Draw(im)
    def o(x,y,w,h,c):
        d.ellipse((x-w,y-h,x+w,y+h),c)
    def p(c,*v): d.polygon(v,c,166)
    def ring(y,r,h,c):
        for a,b in [(5,166),(3,94),(1,87),(0,80)]:o(70,y+a,r,h,b)
        o(70,y,r-2,h-1,c)
    lamp=6 if broken else 91 if spent else 9
    for y,c in [(201,166),(198,93),(195,82),(194,90)]:
        p(c,(14,y),(70,y-28),(126,y),(70,y+28))
    ring(190,42,20,94)
    ring(185,36,17,89)
    for j in range(7):
        x,y=61-2*j,189+3*j
        d.line((x,y,x+21,y+10),166,5)
        d.line((x,y-1,x+21,y+9),86,2)
        for dx in (0,21):d.rectangle((x+dx-2,y+dx//2-3,x+dx+1,y+dx//2),185 if j%2 else 93)
    def bar(a,b,w,c):
        d.line((a,b),166,w+2)
        d.line((a,b),c,w)
    for s in (-1,1):
        x=70+s*36
        for j in (2,0,-4):
            o(x,191+j,12,7,166);o(x,189+j,11,6,87);o(x,189+j,8,4,95)
        o(x,184,6,3,lamp)
    d.rectangle((63,55,77,185),166)
    for x,c in [(65,89),(68,95),(71,87),(74,93)]:d.line((x,62,x,183),c,3)
    for y in range(111,183,7):
        d.line((67,y,73,y),lamp,2)
    for y in (110,128,149,171):
        r=11+(y-110)//5
        for s in [-1,1]:
            bar((70+s*r,y),(70-s*(r+4),y+20),2,88 if s==1 else 93)
    for s in [-1,1]:
        def plate(c,*pts):p(c,*[(70+s*x,y) for x,y in pts])
        plate(86 if s==-1 else 90,(8,101),(15,104),(27,157),(41,184),(29,191),(18,160))
        plate(34 if s==-1 else 82,(9,103),(13,103),(24,158),(37,185),(32,187),(20,160))
        plate(196,(19,147),(25,147),(28,161),(22,163))
        plate(94,(26,174),(34,170),(43,185),(32,191))
        plate(185,(28,177),(34,174),(36,177),(30,180))
        bar((70+s*14,107),(70+s*30,156),1,90)
    ring(144,23,8,94)
    ring(140,22,8,196)
    for x,c in [(64,166),(67,87),(70,95),(73,89),(76,166)]:d.line((x,127,x,140),c,3)
    for s in (-1,1):
        bar((70+s*15,124),(70+s*19,139),3,84)
        bar((70+s*15,125),(70-s*14,140),2,89)
    o(70,141,16,4,94)
    o(70,139,13,3,91)
    for x in range(55,88,6):d.line((x,147-(x-70)**2//60,x+2,147-(x-70)**2//60),lamp)
    for y,r,c in [(105,17,94),(100,22,196),(96,26,91),(91,27,95),(85,24,82)]:
        ring(y,r,r//3,c)
    for x in range(48,94,5):
        y=94-(x-70)**2//59
        d.rectangle((x,y,x+2,y+3),lamp if x%3 else 2 if not spent else 93)
    for s in [-1,1]:
        x=70+s*21
        end=(x+s*7,57) if not (broken and s>0) else (108,79)
        bar((x,86),(x,71),3,88)
        bar((x,71),end,2,85)
        o(*end,4,4,166);o(*end,3,3,186);o(end[0]-1,end[1]-1,2,2,179 if not broken else 6)
    for s in (-1,1):
        plate(82 if s<0 else 89,(4,37),(8,40),(15,83),(6,87))
        plate(196,(7,62),(12,62),(13,70),(7,71))
    d.rectangle((66,37,74,84),166)
    for i in range(5):d.rectangle((68,48+i*7,72,51+i*7),lamp)
    for y,r,c in [(46,11,95),(41,15,196),(36,17,93),(33,14,185)]:ring(y,r,5,c)
    for x,y,r,c in [(70,23,14,166),(70,23,13,203),(70,22,12,202),(69,21,11,201),(69,20,10,200),(66,17,6,6),(65,15,3,32)]:
        o(x,y,r,r,{200:202,201:203,6:201,32:100}.get(c,c) if spent else c)
    if not spent:
        for r in (21+t%5,27+t%5):
            for angle in (-36,144):
                d.arc((70-r,23-r,70+r,23+r),angle,angle+72,200 if not broken else 202,2)
    if broken:
        d.line([(74,11),(68,19),(73,22),(66,31)],166,2)
        for x,y in [(83,90),(62,69),(50,150),(99,176),(66,104)]:
            p(166,(x-6,y-3),(x-1,y-7),(x+5,y-2),(x+3,y+5),(x-4,y+4))
            d.line((x-3,y,x,y+2,x+3,y-1),187,2)
            d.point((x,y+1),6)
    canvas=Image.new('L',SIZE)
    canvas.paste(im,(30,2))
    return canvas.tobytes()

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
    idle=[frame(h,True) for h in (False,True)]
    pack('a8dot',idle+[idle[1]])
    for h,key in enumerate(('a8dot_a','a8dot_d')):
        pulse=[frame(h,False,t) for t in range(5)]
        pack(key,[pulse[(t//3)%5] for t in range(75)]+[idle[h]]*2)
    build=[]
    for i in range(25):
        stage=Image.new('L',SIZE)
        stage.paste(Image.frombytes('L',SIZE,idle[0]),(0,round(183*(1-i/24))))
        ImageDraw.Draw(stage).rectangle((0,232,199,359),0)
        build.append(stage.tobytes())
    assert build[-1]==idle[0]
    pack('a8dotmk',build)
    def view(raw):
        im=Image.frombytes('P',SIZE,raw)
        colors=PAL.copy()
        colors[16:32]=[(135-i*8,215-i*12,251-i*9) for i in range(16)]
        im.putpalette(bytes(c for rgb in colors for c in rgb))
        im.info['transparency']=0
        return im.convert('RGBA')
    icon=Image.new('RGBA',(60,48),(37,48,63,255))
    icon.alpha_composite(view(frame()).crop((70,10,130,45)).resize((60,35),Image.Resampling.LANCZOS))
    di=ImageDraw.Draw(icon)
    di.rectangle((0,35,59,47),fill='#151822')
    di.text((30,46),'小红点信号仪',font=ImageFont.truetype(FONT_CN,10),fill='white',anchor='ms')
    raw=find_asset('cameo.pal')
    cp=[tuple(c*4 for c in raw[i:i+3]) for i in range(0,768,3)]
    write_shp(str(MOD/'a8dticon.shp'),60,48,[quantize(icon,cp)],cp)
    out=ROOT/'assets/generated/a8dot'
    out.mkdir(exist_ok=True)
    sheet=Image.new('RGB',(420,240),'#ced8bf')
    for i,f in enumerate([frame(),idle[0],frame(True)]):
        im=view(f).crop((30,2,170,242))
        sheet.paste(im,(140*i,0),im)
    sheet.resize((840,480),Image.Resampling.NEAREST).save(out/'preview.png')

if __name__=='__main__':
    main()
