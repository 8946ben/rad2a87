"""A8 comic studio. Indexed isometric tiles, four states and construction."""
from PIL import Image, ImageDraw, ImageFont, ImageFilter
import numpy as np
from a87proto_to_shp import load_palette, write_shp
from build_a87n_cameo import MOD, ROOT, FONT_CN, find_asset, quantize
from build_a87_infantry_helmets import load_shp, decode

pal = load_palette()
size = (200,214)
ink = 165

def studio(state):
    im = Image.new('L',size)
    d = ImageDraw.Draw(im)
    def poly(c,*p):
        d.polygon(p,c,ink)
    def line(c,*p):
        d.line(p,c)
    def box(x,y,w,h,c):
        d.rectangle((x,y,x+w,y+h),c,ink)
    def block(x,y,r,h,top,left,right):
        t = r//2
        poly(left,(x-r,y),(x,y+t),(x,y+t+h),(x-r,y+h))
        poly(right,(x,y+t),(x+r,y),(x+r,y+h),(x,y+t+h))
        poly(top,(x,y-t),(x+r,y),(x,y+t),(x-r,y))
        line(35,(x-r+2,y),(x,y+t-1),(x+r-2,y))
    block(100,109,29,5,85,90,94)
    block(100,106,26,4,65,86,92)
    if state==3:
        for x,y,r,h in [(97,103,12,5),(88,107,6,3),(109,109,9,4),(98,116,5,3)]:
            block(x,y,r,h,89,92,95)
        poly(185,(82,103),(101,111),(98,115),(79,107))
        return im
    block(100,79,23,28,65,35 if not state else 86,87 if not state else 92)
    # Print shop loading hatch and side windows
    poly(94,(81,91),(96,98),(96,116),(81,109))
    for i in range(3):
        x,y=103+6*i,96-3*i
        poly(182 if not state else 95,(x,y),(x+4,y-2),(x+4,y+8),(x,y+10))
        line(165,(x,y+5),(x+4,y+3))
    for i in range(5):
        x=76+i*4
        poly(186 if state else [187,33][i%2],(x+3,84+2*i),(x+7,86+2*i),
             (x+2,91+2*i),(x-2,89+2*i))
    block(100,74,26,6,82,92,95)
    block(100,72,24,3,39,184,187)
    block(86,105,8,8,182,185,187)
    line(110,(80,104),(86,107),(92,104))
    line(110,(86,107),(86,116))
    box(85,110,2,2,5)
    # Oversize hexagonal pencil and chrome nib behind the cover.
    if not state:
        poly(185,(102,70),(116,38),(125,42),(111,74))
        poly(247,(103,69),(116,38),(121,40),(108,72))
        line(5,(107,66),(118,42))
        poly(96,(116,38),(126,28),(125,42))
        poly(94,(122,32),(126,28),(126,34))
    else:
        poly(186,(102,70),(111,53),(114,57),(119,55),(111,74))
    poly(91,(87,74),(79,53),(86,51),(94,70))
    poly(35,(79,55),(76,39),(87,50),(86,55))
    line(165,(77,42),(82,51))
    # Layered comic book spine and mascot cover
    for dx,dy,c in [(3,2,186),(2,1,34),(0,0,32 if not state else 67)]:
        poly(c,(81+dx,48+dy),(109+dx,41+dy),(109+dx,73+dy),(81+dx,80+dy))
    line(100,(84,49),(84,77))
    line(185,(86,74),(105,69))
    line(186,(86,76),(99,73))
    for x,y in [(89,53),(98,50)]:
        line(165,(x,y),(x+2,y+5))
        d.ellipse((x-2,y-2,x+1,y+1),32,ink)
    d.ellipse((86,53,106,70),32,ink)
    for x,y in [(91,61),(100,59)]:
        d.ellipse((x-4,y-4,x+4,y+3),32,103)
        d.ellipse((x-1,y-1,x+1,y+1),110)
    poly(202,(94,66),(101,63),(100,67),(97,68))
    if state:
        poly(93,(101,44),(107,40),(112,44),(109,56),(105,53),(106,48))
        line(165,(105,48),(99,53),(102,56),(96,63),(98,66),(91,76))
        poly(94,(112,82),(117,78),(120,82),(117,86),(117,91),(114,93))
        line(165,(115,90),(110,97),(113,101),(108,112))
        for x,y in [(103,116),(114,109),(94,119),(79,98)]:
            block(x,y,4,3,87,91,95)
    return im

def shadow(im):
    sh = Image.new('L',size)
    for x,y in zip(*np.nonzero(np.asarray(im).T)):
        z=max(0,111-int(y))
        sh.putpixel((int(x)+z//2,int(y)+z*3//4),1)
    return sh.filter(ImageFilter.MaxFilter(3))

def pack(name,images):
    frames=[im.tobytes() for im in images+[shadow(im) for im in images]]
    path=MOD/(name+'.shp')
    write_shp(str(path),*size,frames,pal)
    blob=path.read_bytes()
    w,h,seq=load_shp(blob)
    assert len(seq)==len(frames)
    for f,raw in zip(seq,frames):
        assert decode(blob,f,w,h)==raw and any(raw)
    return [rgba(decode(blob,f,w,h)) for f in seq[:len(images)]]

def rgba(raw):
    im=Image.frombytes('P',size,bytes(raw))
    im.putpalette(bytes(c for rgb in pal for c in rgb))
    im.info['transparency']=0
    return im.convert('RGBA')

def main():
    normal=studio(0)
    sprites=pack('a8studio',[normal,studio(1),normal,studio(3)])
    steps=[]
    for i in range(12):
        im=normal.copy()
        ImageDraw.Draw(im).rectangle((0,0,199,111-round(i*85/11)),0)
        steps.append(im)
    assert steps[-1].tobytes()==normal.tobytes()
    pack('a8stmk',steps)
    raw=find_asset('cameo.pal')
    cp=[tuple(c*4 for c in raw[i:i+3]) for i in range(0,768,3)]
    icon=Image.new('RGBA',(60,48),(58,74,96,255))
    icon.alpha_composite(sprites[0].crop((71,38,131,73)))
    di=ImageDraw.Draw(icon)
    di.rectangle((0,35,59,47),fill='#171922')
    di.text((30,46),'A8漫画家',font=ImageFont.truetype(FONT_CN,11),fill='white',anchor='ms')
    write_shp(str(MOD/'a8cticon.shp'),60,48,[quantize(icon,cp)],cp)
    out=ROOT/'assets/generated/a8studio'
    out.mkdir(exist_ok=True)
    sheet=Image.new('RGB',(600,430),'#14292e')
    d=ImageDraw.Draw(sheet)
    def label(x,y,t):
        d.text((x,y),t,font=ImageFont.truetype('C:/Windows/Fonts/msyhbd.ttc',15),anchor='mm',fill='#ffe4a6')
    label(118,22,'A8漫画家    /    漫画工作室')
    label(495,22,'1×   实机背景合成')
    field=Image.open(next((ROOT/'docs/evidence/stagef').glob('a87_spy_coldload*105026_blue.png')))
    sheet.paste(field.crop((24,199,596,319)),(14,43))
    for j,(im,title) in enumerate(zip([sprites[0],sprites[1],sprites[3]],['完好','受损','废墟'])):
        x=108+j*192
        tile=im.crop((70,26,130,130))
        sheet.paste(tile,(x-30,53),tile)
        d.rounded_rectangle((x-92,176,x+92,394),7,fill='#becdb9')
        big=tile.resize((120,208),Image.Resampling.NEAREST)
        sheet.paste(big,(x-60,181),big)
        label(x,410,title+'   2×')
    sheet.save(out/'preview.png')

if __name__=='__main__':
    main()
