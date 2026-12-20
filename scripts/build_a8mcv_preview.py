from build_a87n_cameo import MOD,ROOT,find_asset,quantize,FONT_CN,write_shp_frames
import a87_field_preview as a
from PIL import Image,ImageDraw,ImageFont
from pathlib import Path
p=ROOT/'assets/generated/mcv'
p.mkdir(exist_ok=True)
sheet=Image.new('RGB',(700,562),'#192d34')
d=ImageDraw.Draw(sheet)
def label(x,y,s):
 d.text((x,y),s,fill='#ffdfa1',anchor='mm',font=ImageFont.truetype('C:/Windows/Fonts/msyhbd.ttc',16))
def put(s,x,y,n):
 s=s.resize((round(s.width*n),round(s.height*n)),Image.Resampling.NEAREST)
 sheet.paste(s,(x-s.width//2,y-s.height//2),s)
label(350,21,'A87BASEM    /    机动基地车')
d.rounded_rectangle((10,42,690,210),8,fill='#dfe6d2')
a.files['zjtrmcv.vxl']=(MOD/'zjtrmcv.vxl').read_bytes()

views=list(a.vehicle('zjtrmcv',False))
for i,s in enumerate([views[0],views[2]]):
 put(s,175+350*i,126,1.1)
 label(175+350*i,231,['驾驶舱','折叠吊臂'][i])
for j,s in enumerate(views):
 x,y=178+j%2*344,322+j//2*154
 d.rounded_rectangle((x-166,y-70,x+166,y+70),8,fill='#b7ccbd')
 put(s,x,y,.9)
sheet.save(p/'preview.png')

icon=Image.new('RGBA',(60,48),(43,55,75,255))
view=views[0].copy()
view.thumbnail((60,35),Image.Resampling.LANCZOS)
icon.alpha_composite(view,((60-view.width)//2,35-view.height))
draw=ImageDraw.Draw(icon)
draw.rectangle((0,35,59,47),fill='#171922')
draw.text((30,46),'机动基地车',font=ImageFont.truetype(FONT_CN,11),fill='white',anchor='ms')
raw=find_asset('cameo.pal')
cp=[tuple(c*4 for c in raw[i:i+3]) for i in range(0,768,3)]
write_shp_frames(MOD/'a8mvicon.shp',60,48,[quantize(icon,cp)],cp)
