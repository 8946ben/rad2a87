"""Battlefield stills from the installed A87 art. No external assets."""
import struct
import numpy as np
from PIL import Image
from build_a87n_cameo import GAME,ra2mix
from build_a87_infantry_helmets import load_shp,decode
def assets():
 files={}
 for m in ['ra2.mix','ra2md.mix','expandmd01.mix']:
    for k,b in ra2mix.read(mix_data=(GAME/m).read_bytes()).items():
        if k.lower() in 'local.mix localmd.mix generic.mix genermd.mix conquer.mix conqmd.mix cache.mix cachemd.mix temperat.mix tem.mix neutral.mix ntrlmd.mix isogen.mix isogenmd.mix isotemmd.mix'.split():
            files.update({name.lower():data for name,data in ra2mix.read(mix_data=b).items()})
        elif k.lower().endswith(('.shp','.vxl','.pal')): files[k.lower()]=b
 for f in GAME.iterdir():
    if f.suffix.lower() in ('.shp','.vxl','.pal'): files[f.name.lower()]=f.read_bytes()
 return files
files=assets()
files['a87deso.shp']=(GAME.parent/'mod/a87deso.shp').read_bytes()

def palette(name):
    p=np.array(list(files[name+'.pal']),dtype=int).reshape(-1,3)*4
    if name=='unittem':
        p[16:32]=np.linspace([137,219,255],[11,32,99],16)
    return p.clip(0,255).astype('uint8')
pal=palette('unittem')

def sprite(blob,i,civil=False):
    w,h,frames=load_shp(blob)
    f=list(frames[i])
    f[4]=f[4]&255 or 1
    indices=np.frombuffer(decode(blob,f,w,h),dtype='uint8').reshape(h,w)
    colors=palette('isotem') if civil else pal
    return Image.fromarray(np.dstack([colors[indices],np.where(indices==1,65,(indices!=0).astype('uint8')*255)]))

def voxels(name):
    b=files[name+'.vxl']
    n,_,length=struct.unpack_from('<III',b,20)
    base=802+28*n
    for i in range(n):
        off=base+length+i*92
        start,_,data=struct.unpack_from('<III',b,off)
        x0,y0,z0,x1,y1,z1,w,h,depth,_=struct.unpack_from('<6f4B',b,off+64)
        for j in range(w*h):
            pos=struct.unpack_from('<i',b,base+start+j*4)[0]
            if pos<0:continue
            pos+=base+data
            z=0
            while z<depth:
                z+=b[pos]
                size=b[pos+1]
                pos+=2
                for t in range(size):
                    yield (x0+(j%w+.5)*(x1-x0)/w,y0+(j//w+.5)*(y1-y0)/h,
                           z0+(z+t+.5)*(z1-z0)/depth,b[pos+2*t])
                z+=size
                pos+=2*size+1

def vehicle(name,turret):
    parts=[name]+[name+s for s in ('tur','barl') if turret and name+s+'.vxl' in files]
    x,y,z,c=np.array([p for part in parts for p in voxels(part)]).T
    for angle in (40,140,225,315):
        a=np.radians(angle)
        u=x*np.cos(a)-y*np.sin(a)
        v=x*np.sin(a)+y*np.cos(a)
        X=(2*u+360).round().astype(int)
        Y=(v-1.732*z+280).round().astype(int)
        order=np.argsort(v*.866+z*.5)
        depth=np.zeros((560,720),dtype='int32')
        rank=np.arange(1,len(x)+1,dtype='int32')
        rgb=(pal[c.astype(int)]*(.77+.38*(z-z.min())/max(1,np.ptp(z)))[:,None]).clip(0,255)
        rgba=np.column_stack([rgb,np.full(len(x),255)])[order].astype('uint8')
        for dx in (-1,0,1):
            for dy in (-1,0,1):
                np.maximum.at(depth,(Y[order]+dy,X[order]+dx),rank)
        canvas=np.vstack([np.zeros((1,4),dtype='uint8'),rgba])[depth]
        im=Image.fromarray(canvas)
        yield im.crop(im.getbbox())

def building(n,damaged,art):
    def get(key):
        for mid in ('t','g',key[1]):
            f=key[0]+mid+key[2:]+'.shp'
            if f in files:return files[f]
        raise KeyError(key)
    b=get(n)
    count=load_shp(b)[2]
    index=(16 if n=='nawall' else 1) if damaged else 0
    if index>=len(count)//2:return
    im=sprite(b,index)
    bib=art[n.upper()].get('BibShape')
    if bib:
        base=sprite(get(bib.strip().lower()),0)
        layer=Image.new('RGBA',(max(base.width,im.width),max(base.height,im.height)))
        for part in (base,im):
            layer.alpha_composite(part,((layer.width-part.width)//2,(layer.height-part.height)//2))
        im=layer
    for tag in ('UnderDoorAnim','UnderRoofDoorAnim','IdleAnim','ActiveAnim','ActiveAnimTwo','ActiveAnimThree','SuperAnim'):
        if not art[n.upper()].get(tag):continue
        anim=art[n.upper()].get(tag+('Damaged' if damaged else ''))
        if not anim:continue
        meta=art.get(anim.upper(),{})
        key=meta.get('Image',anim).strip().lower()
        try:blob=get(key)
        except KeyError:continue
        layer=sprite(blob,int(meta.get('Start','0')))
        im.alpha_composite(layer,((im.width-layer.width)//2,(im.height-layer.height)//2))
    if n=='naflak':
        gun=next(vehicle('flaktur',False))
        gun=gun.resize((gun.width//2,gun.height//2))
        im.alpha_composite(gun,((im.width-gun.width)//2,im.height//2-gun.height+12))
    return im

def previews(n,g,a):
    n=n.lower()
    if n=='a87proto':
        for label,index in [('待命',4),('行进',29),('攻击',151),('休息',63)]:
            yield label,sprite(files['a87proto.shp'],index)
        return
    if n=='a8dot':
        for label,phase,index in [('待触发','a',0),('已触发','a',75),('受损','d',0),('受损已触发','d',75)]:
            yield label,sprite(files[f'a8dot_{phase}.shp'],index)
        return
    if n=='a8silo':
        for label,phase,index in [('完好','e',0),('受损','e',1),('开井','f',10),
                                  ('就绪','g',0),('发射后','h',0),('受损就绪','g',1)]:
            yield label,sprite(files[f'a8silo_{phase}.shp'],index)
        yield '升空',sprite(files['a8grub.shp'],0)
        return
    if g==0:
        seq=a[a[n.upper()]['Sequence'].strip().upper()]
        for tag,label in [('Ready','待命'),('Walk','行进'),('Shovel','采矿'),('Carry','搬运'),('FireUp','行动'),('Deploy','部署'),('Idle1','休息')]:
            if tag not in seq:continue
            first,num,stride=map(int,seq[tag].split(',')[:3])
            if num and (tag!='Deploy' or n=='a87deso'):
                yield label,sprite(files[n+'.shp'],first+3*stride+num//2)
    elif g==1:
        yield from zip(['右前','左前','左后','右后'],vehicle(n,n not in ('smin','sub','trs')))
    else:
        for i,label in enumerate(('完好','受损')):
            img=building(n,i,a)
            if img:yield label,img

def panel(n,g,a,url):
    options=[]
    for label,img in previews(n,g,a):
        if not img.getbbox():continue
        im=img.crop(img.getbbox())
        data=url(im)
        if data not in [x[1] for x in options]:options.append((label,data))
    assert options,n
    buttons=''.join(f'<button type="button" aria-pressed="{str(i==0).lower()}" data-img="{src}">{label}</button>' for i,(label,src) in enumerate(options))
    return f'<div class="stage"><small>战场预览</small><img alt="{n} 战场外观" src="{options[0][1]}"><div>{buttons}</div></div>'
