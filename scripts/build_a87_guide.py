from pathlib import Path
import sys,re,base64,io
from build_a87n_cameo import GAME,ra2mix,decode_single
from a87_field_preview import panel
from a87_guide_stats import card_stats
from PIL import Image
def ini(n):
    sections={}
    current={}
    for line in (GAME/n).read_text('latin1').splitlines():
        line=line.split(';',1)[0].strip()
        if line.startswith('[') and line.endswith(']'):
            current=sections.setdefault(line[1:-1].upper(),{})
        elif '=' in line:
            key,value=line.split('=',1)
            current[key.strip()]=value.strip()
    return sections
r,a=ini('rulesmd.ini'),ini('artmd.ini')
icons={}
def walk(blob):
    for k,b in ra2mix.read(mix_data=blob).items():
        k=k.lower()
        if k.endswith('.mix') and ('cameo' in k or 'local' in k or 'cache' in k):walk(b)
        elif k.endswith('icon.shp') or k=='cameo.pal':icons[k]=b
for f in ['ra2.mix','ra2md.mix','language.mix','langmd.mix']:walk((GAME/f).read_bytes())
for f in GAME.glob('a8*icon.shp'): icons[f.name.lower()]=f.read_bytes()
icons['a87dicon.shp']=(GAME.parent/'mod/a87dicon.shp').read_bytes()
def url(im):
    b=io.BytesIO();im.save(b,'PNG');return 'data:image/png;base64,'+base64.b64encode(b.getvalue()).decode()
def pic(k):
    key=a[r[k].get('Image',k).upper()]['Cameo'].strip().lower()+'.shp'
    blob=icons[key]
    if blob[16]==0:
        blob=blob[:16]+bytes([1,0,0,0])+blob[20:]
    _,_,w,h,p=decode_single(blob)
    im=Image.frombytes('P',(w,h),p);im.putpalette(bytes(min(255,x*4) for x in icons['cameo.pal']))
    return url(im.crop((0,0,w,35)))
rows="""N 新兵 基础火力 用近距离射击守住路口。送进未满编的A8烤串可转成普通矿工，留在前线则能接受A8明星治疗。
BLUE 蓝牌 火力骨干 单发基础伤害 40，射程 6 格。可由原型受击等机制生成，也可在间谍解锁后免费训练。
YELLOW 黄牌 远程火力 单发基础伤害 60，射程 8 格。适合在新兵身后输出，也可转为载量最高的黄矿工。
DOG 警犬 反间谍 移速快，能识破伪装并扑杀步兵。留一只巡逻兵营和实验室周边，防止间谍靠近。
ENGINEER 工程师 战地维修 占领敌方建筑，修复己方建筑和桥梁，还能拆除伊文炸弹。自身缺少火力，靠护送接近目标。
PROTO 原型 受击增援 自愈且无法被碾压。每累计受到其他所属单位 10 次攻击，就在身旁生成我方卡牌。初始给蓝牌，老兵起给黄牌。
DESO A8明星 部署治疗 部署后每 15 帧为 4 格内我方新兵、蓝牌和黄牌恢复生命。初始、老兵、精英每次分别恢复 20、40、60 点。
SNIPE 狙击手 目标升阶 命中其他所属的 A87 步兵会让对方升一档，最高精英，并至少留 1 血。对普通敌军仍能致命，选目标时要区分。
SPY 间谍 渗透解锁 伪装后潜入其他玩家的兵营，解锁蓝牌和黄牌。自己也要有兵营才能训练。潜入电厂不会解锁卡牌。
IVAN 伊文 定时爆破 在目标上安放炸弹。炸毁其他所属的载具或建筑，生成 3 名中立蓝牌。击杀步兵不会触发。
TANY 谭雅 两栖突袭 限造一名，可自愈、使用 C4，免疫心控。击杀异主步兵给我方 1 蓝，老兵起给 1 黄。摧毁异主载具或建筑依次给 3 蓝、2 蓝 1 黄、3 黄。
MINER 矿工 采集 戴“牛”字厨师帽，用平底锅采矿。由 A8烤串自带或新兵转化，自动往返矿区与摊位，无需单独指挥。
MINERB 蓝矿工 采集 蓝牌转化而来。背筐容量 8，同一次满载能带回普通矿工两倍的矿石。阵亡后按普通矿工重生。
MINERY 黄矿工 采集 黄牌转化而来。背筐容量 14，满载量是普通矿工的 3.5 倍。采集节拍相同，阵亡后按普通矿工重生。
BASEM 机动基地车 展开基地 开局找一块能展开的平地，部署为建造场。丢失基地车后，可凭战车工厂和维修厂再造。
MM A8烤串 移动采矿 驶入矿区可展开，附近无矿时收起。移动时火力来自车上可以开火的乘员，展开后驻军可通过合成炮防空。
KC 空川坦克 连射防空 战车工厂建成即可生产。盖特武器对地对空均有三档，持续开火能升档，适合守住敌军连续经过的路口。
KUANG 狂川坦克 阵亡增援 靠坦克炮正面交火。自身被摧毁时，按等级留下 1、3、5 名我方蓝牌。单纯击杀敌人不会掉牌。
FC 繁川坦克 位置互换 每第 3 次开火尝试与地面步兵或载具交换位置，换目标不清零。落点必须合法，不能从桥下换到桥上。
TY 天引坦克 中立掉牌 高速、低血量，可对空对地，不能运兵。阵亡固定留下 8 蓝 2 黄，全部归中立。靠近己方基地时要谨慎。
WX 万象坦克 重装突击 双发主炮、对空导弹并能自愈。摧毁异主载具或建筑，按等级为我方生成 1 蓝、1 黄、2 蓝 1 黄。
YZJ 鱼子酱空艇 空中轰炸 靠近目标后投弹，能自愈。每摧毁一辆异主载具或一座异主建筑，生成 10 名中立蓝牌，击杀步兵不触发。
YUN 装甲运兵船 两栖运输 可在水陆之间运兵，无自带武器。总容量 12，单个乘客体积上限 6，大型载具会占多个位置。
SUB 攻击潜舰 隐形打击 对海使用双发鱼雷，射程 7 格。对陆配置两枚巡航导弹，射程 8 至 20 格。贴岸时要留出发射距离。
BASE 建造场 基地核心 基地车展开后的形态，负责建造设施。先铺设供电和生产线，需要搬迁时可收回基地车。
POWER 发电厂 能源 一座提供 200 电力，开启兵营、A8烤串等设施。生产中心或发射井各自就要消耗一座电厂的产能。
BARR 兵营 步兵生产 训练基础步兵和专业人员，解锁战车工厂与海军船坞。间谍渗透成功后可在这里训练蓝黄牌。
MMM A8烤串·展开 采矿与驻防 直接建造时自带矿工，从采矿车展开时保留原有矿工和驻军。驻军为合成炮提供火力，矿工只负责采集。
GARA 战车工厂 载具生产 生产采矿车、坦克和空艇。早期可直接造空川，繁川、万象和鱼子酱空艇还需作战实验室。
SHIP 海军船坞 海军生产 沿岸建造，生产装甲运兵船。建成雷达后还能生产攻击潜舰，兼顾登陆与远程打击。
REPA 维修厂 车辆保障 修复受损载具。也是重新生产机动基地车的必要设施，准备扩建分基地时记得保留。
RADAR 雷达 战场侦察 提供雷达视野，解锁A8明星、狙击手、潜舰和管理员等成员，也是建造作战实验室的前置。
LIBR 作战实验室 高级科技 解锁间谍、谭雅和高级载具。还可建造生产中心与小红点炸弹发射井，注意预留电力。
BELIEF A8雕塑 生命共享 机枪自动防御。每 450 帧将 10 格内符合条件的我方成员按生命上限重新分配现有血量。伤员回血，健康队友会分担损失。
CLON 生产中心 延迟复制 记录正常生产的步兵。被摧毁或出售时一次释放老兵级中立复制体。机制生成的卡牌不会再次进入复制队列。
WALL 围墙 阵地封锁 以墙段封住基地缺口，给防御炮争取射击时间。为采矿车和大型载具留出足够宽的进出口。
FLAK 防空炮 对空专防 用高射炮拦截来袭飞行单位。部署在电厂和生产设施附近，并用地面部队保护炮位。
ADMIN A8管理员 建成收编 建成时一次性收编 12 格内在场的中立 A87 步兵、载具及建筑，数量不限。不影响其他玩家的单位，也不直接收编运输中的乘员。持续提供 100 电力。
CARTOON A8漫画家 特殊资金箱 每 150 帧在 10 格内尝试放置一只特殊箱，最多同时保留 5 只。每箱只抽取一项奖励，金钱和升级按普通箱规则结算。没有合法的单位落点时改发金钱。
DOT 小红点信号仪 一次诱引 放置 75 帧后，吸引全图符合条件的中立 A87 移动单位来攻击自己。每座只触发一次，可提前布置防线。
COIL 共振线圈 火力共享 电弧攻击地面目标。每 450 帧将 7 格内我方有武器的移动单位攻击力拉向平均值，强者会让出部分火力。
REDBOMB 小红点炸弹发射井 全图召集 向指定地点发射零伤害、零辐射的小红点炸弹，召集中立 A87 移动单位前往落点。召集不会改变所属。"""
items=[('A87'+k,n,t,d) for k,n,t,d in (l.split(' ',3) for l in rows.splitlines())]
names={k:n for k,n,t,d in items}
assert len(names)==42 and set(names)=={k for k in r if k.startswith('A87') and 'Strength' in r[k]}
armor=dict(none='无甲',plate='板甲',flak='防弹衣',light='轻甲',medium='中甲',heavy='重甲',wood='木质',steel='钢质',concrete='混凝土')
def concept():
    from a87_field_preview import files,sprite
    views=[]
    for index,label in zip((4,3,2,1,0,7,6,5),'正面 左前 左侧 左后 背面 右后 右侧 右前'.split()):
        im=sprite(files['a87proto.shp'],index).crop((47,12,87,56))
        views.append((label,url(im)))
    controls=''.join(f'<button type="button" data-pose="{src}" aria-pressed="{str(i==0).lower()}">{label}</button>' for i,(label,src) in enumerate(views))
    return f"""<div class="stage concept"><small>八方向待命　40 × 44 像素</small>
    <div class="duo"><figure><img alt="原型 · 正面" src="{views[0][1]}"><figcaption>3× 像素细节</figcaption></figure><figure><img alt="" src="{views[0][1]}"><figcaption>1× 战场尺寸</figcaption></figure></div>
    <div class="faces" role="group" aria-label="八方向待命">{controls}</div></div>"""
cards=[]
for i,(k,n,t,d) in enumerate(items):
    x=r[k]; group=0 if i<14 else 1 if i<24 else 2
    mineral=k.startswith('A87MINER')
    cost=int(x['Cost'])
    pre=' + '.join(names.get(y,'建造场' if y=='A87BUILD' else y) for y in x.get('Prerequisite','').split(','))
    if k in ['A87BLUE','A87YELLOW']:pre+=' + 间谍解锁（训练）'
    if k=='A87BASE':pre='机动基地车展开'
    if mineral:pre='A8烤串 · '+dict(A87MINER='新兵',A87MINERB='蓝牌',A87MINERY='黄牌')[k]+'转化'
    if k=='A87MINER':pre=f"A8烤串出厂自带 {r['A87MM']['SlavesNumber']} 名或新兵转化"
    if k=='A87MMM':pre+='，或由 A8烤串展开'
    extra=('电力',format(int(x.get('Power',0)),'+d')) if group==2 else ('速度',x['Speed'])
    stats=[('造价','转化' if mineral else '展开' if k=='A87BASE' else '$'+str(cost)),('生命',x['Strength']),('护甲',armor[x['Armor']]),extra]
    bars=''.join(f'<div><small>{label}</small><b>{val}</b></div>' for label,val in stats)
    aa,details=card_stats(k,x,r,a[x['Image'].upper()],names)
    cards.append(f"""<article class="g{group}" data-g="{group}" data-aa="{int(aa)}" data-cost="{99999 if mineral or k=='A87BASE' else cost}" data-hp="{x['Strength']}" data-id="{i}">
    <header><img src="{pic(k)}" alt=""><div><small>{['步兵','载具','建筑'][group]}　/　{k}</small><h2>{n}</h2></div><em>{i+1:02}</em></header>
    {concept() if k=='A87PROTO' else ''}{panel(x['Image'],group,a,url)}
    <p><strong>{t}</strong>{d}</p><section>{bars}</section>{details}<footer><span>取得</span>{pre}</footer></article>""")
html="""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>A87 阵营图鉴 · 0.8.57</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#efeee6;color:#192e2b;font:15px/1.7 "Microsoft YaHei",sans-serif}main,.wrap{max-width:1260px;padding:0 28px;margin:auto}
.hero{background:radial-gradient(ellipse at 88% 50%,#29555088,transparent 55%),repeating-radial-gradient(circle at 85% 50%,transparent 0 44px,#a5d4a51a 45px 46px),#102e2b;color:#fffbed;border-bottom:5px solid #eebd58}
.wrap{padding-block:34px;display:flex;align-items:center;justify-content:space-between;gap:24px}.flag{width:90px;image-rendering:pixelated;vertical-align:middle;margin-right:18px}.stamp,small,em{font:600 12px/1.4 Consolas,monospace;letter-spacing:1px}.stamp{color:#edd28b}h1{font-size:clamp(34px,5vw,62px);line-height:1.14;margin:18px 0 10px;letter-spacing:2px}h1 b{color:#f6c864}.intro{color:#d5e3d8;max-width:590px}.index{display:flex;gap:24px;text-align:center;padding:18px 24px;background:#0e2926ba;border:1px solid #ffffff35;border-radius:12px}.index b{display:block;font:bold 34px Consolas;color:#f6cb76}.index span{font-size:13px;white-space:nowrap}
nav,.tools,.tabs,header,section,.info{display:flex;align-items:center}nav,.info{justify-content:space-between;gap:12px;flex-wrap:wrap}nav{padding:24px 0 12px}.tabs,.tools{gap:7px}button,input,select{font:inherit;color:inherit;border:1px solid #c4ccc2;background:#fafaf5;padding:8px 15px;border-radius:9px;cursor:pointer}button:hover,select:hover{border-color:#245a50}button[aria-pressed=true]{background:#174b42;color:white;border-color:#174b42}input{cursor:text;width:260px;min-width:0}.info{font-size:13px;color:#596d64;margin:2px 0 16px}.info b{color:#174b42}
#deck{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,342px),1fr));gap:17px;align-items:stretch}
article{--c:#22644e;--t:#e1efe3;background:#fffef9;border:1px solid #d5d8cd;border-radius:14px;overflow:hidden;display:flex;flex-direction:column;box-shadow:0 3px 6px #273e3210}.g1{--c:#31577f;--t:#e4ecf5}.g2{--c:#905124;--t:#faebd4}article[hidden]{display:none}
header{padding:19px 18px 0;gap:13px;border-top:4px solid var(--c)}header img{width:84px;height:50px;object-fit:cover;image-rendering:pixelated;border-radius:6px;background:#203531}small{color:var(--c);letter-spacing:.4px}h2{font-size:21px;margin:2px 0 0;line-height:1.4}em{margin-left:auto;align-self:flex-start;font:bold 23px Consolas;color:#96a197}
p{margin:15px 18px 18px;flex:1;color:#364c45;line-height:1.85}strong{background:var(--t);color:var(--c);padding:3px 7px;border-radius:5px;font-size:13px;margin-right:8px;white-space:nowrap}section{border-block:1px solid #e4e6df;padding:12px 0;background:#f8f8f2}section div{width:25%;text-align:center}section div+div{border-left:1px solid #dfe3d9}section small{display:block;font-weight:400;color:#61746b}section b{font:700 16px/1.6 Consolas,"Microsoft YaHei",sans-serif}footer{font-size:13px;padding:12px 18px;color:#475d55}footer span{color:var(--c);font-weight:bold;margin-right:12px}aside{font-size:13px;color:#53695e;margin:26px 0 48px}#empty{text-align:center;padding:48px}
.roles{display:flex;justify-content:space-between;align-items:center;gap:6px;padding:12px 16px 6px;color:var(--c);font-size:14px}.roles span{white-space:nowrap;color:#50655f;font-size:13px}
article p{flex:none;margin-bottom:12px}dl{margin:0 16px 10px;font-size:13px}dl div{display:grid;grid-template-columns:65px 1fr;gap:8px;padding:4px 0;border-bottom:1px dotted #dde2dc}dt{color:#627169}dd{margin:0}table{font-size:12px;border-collapse:collapse;margin:0 14px 12px;font-variant-numeric:tabular-nums}th,td{padding:5px 3px;text-align:center}th:first-child{text-align:left}thead{background:var(--t);color:var(--c)}tbody tr+tr{border-top:1px solid #edf0eb}footer{margin-top:auto;border-top:1px solid #e4e6df}.tabs{flex-wrap:wrap}
@media(max-width:820px){.index{display:none}main,.wrap{padding-inline:15px}.tools{width:100%}input{flex:1}.wrap{padding-block:25px}.tabs button{padding:7px 13px}header img{width:70px;height:42px}h2{font-size:19px}}
@media print{nav,#empty{display:none}#deck{grid-template-columns:1fr 1fr}article{break-inside:avoid}.hero{background:white;color:#143c33}.intro,.stamp,h1 b{color:inherit}.index{display:none}body{font-size:12px}}
.stage{position:relative;background:linear-gradient(27deg,#355c4414 1px,transparent 1px),linear-gradient(-27deg,#355c4414 1px,transparent 1px),radial-gradient(ellipse,#f3f3d9,#d2dfc9);background-size:48px 24px,48px 24px,100% 100%;margin:14px 14px 0;border-radius:9px;text-align:center;padding:14px 0 9px}
.stage small{position:absolute;left:10px;top:9px;font-size:11px;color:#425947}
.stage img{display:block;margin:0 auto 10px;height:116px;width:75%;object-fit:contain;image-rendering:pixelated;filter:drop-shadow(3px 6px 2px #25332042)}
.stage button{font-size:12px;padding:3px 9px;margin:2px;border:none;border-radius:6px}.stage button[aria-pressed=true]{background:var(--c)}
.stage div{display:flex;justify-content:center;flex-wrap:wrap}.stage button:focus-visible{outline:3px solid #d49220}
@media print{.stage button[aria-pressed=false]{display:none}}
.stage.concept{padding-top:32px}.concept .duo{align-items:end;gap:10%;margin-bottom:10px}.duo figure{margin:0;text-align:center}.duo figure img{width:120px;height:132px;filter:none}.duo figure+figure img{width:40px;height:44px}.duo figcaption{font-size:12px;color:#365341}.concept+.stage small{font-size:0}.concept+.stage small:after{content:'战场动作';font-size:11px}
.stage .faces{display:grid;grid-template-columns:repeat(4,1fr);max-width:290px;margin:auto;padding:0 4px}.faces button{padding:5px 2px}
.stage button[aria-pressed=true]{background:var(--c,#174b42)}
@media(max-width:480px){main h1{font-size:24px;letter-spacing:0}}
</style>
<div class="hero"><div class="wrap"><div><div class="stamp"><img class="flag" alt="A87 阵营旗帜" src="FLAG">FIELD GUIDE　 /　 0.8.57</div><h1><b>A87</b> 阵营图鉴</h1><div class="intro">一张蓝牌有三种去处：留在前线交火，送进A8烤串变成矿工，或在矿工满编后留下驻防。中立牌要先用 A8 管理员收编，才能由你指挥。</div></div>
<div class="index"><span><b>14</b>步兵</span><span><b>10</b>载具</span><span><b>18</b>建筑</span></div></div></div>
<main><nav><div class="tabs"><button aria-pressed="true">全部</button><button>步兵</button><button>载具</button><button>建筑</button><button>可对空</button></div><div class="tools"><input type="search" placeholder="搜索名称、技能或代号" aria-label="搜索成员"><select aria-label="排序"><option>图鉴顺序</option><option>造价从低到高</option><option>生命从高到低</option></select></div></nav>
<div class="info"><b id="count">42 / 42 个条目</b><span>等级顺序　初始 → 老兵 → 精英　 ·　 15 帧约 1 秒（标准速度）</span></div>
<div style="margin:0 0 16px;font-size:13px;color:#475d55">射程按格计算，间隔为武器冷却帧数。伤害为基础值，× 表示每轮发射数。可对空筛选包括需要驻军的合成炮，不计乘员自带武器。点击图片下方按钮切换预览。</div>
<div id="deck">CARDS</div><div id="empty" hidden>没有匹配的成员。<button>重置筛选</button></div>
<aside>资料依据　A87-EXT-0.8.57 · 本机游戏规则与扩展代码。卡片展示基础数值，实际伤害受护甲、等级和倍率影响。基地车与建造场、A8烤串两种形态分别计入图鉴。矿工不能单独训练。图标沿用游戏侧栏，部分形态共用图标。</aside></main>
<script>
const cards=[...document.querySelectorAll('article')],tabs=[...document.querySelectorAll('nav button')],q=document.querySelector('input'),sort=document.querySelector('select'),deck=document.querySelector('#deck'),empty=document.querySelector('#empty');
deck.addEventListener('click',e=>{
 const btn=e.target.closest('button[data-img]');if(!btn)return;
 const stage=btn.closest('.stage'),img=stage.querySelector('img');
 img.src=btn.dataset.img;img.alt=(stage.closest('article')?.querySelector('h2').textContent||'原型')+' · '+btn.textContent;
 stage.querySelectorAll('button').forEach(b=>b.setAttribute('aria-pressed',b===btn));
});
deck.addEventListener('click',e=>{
 const b=e.target.closest('[data-pose]');if(!b)return;
 const s=b.closest('.stage');s.querySelectorAll('img').forEach(img=>img.src=b.dataset.pose);
 s.querySelectorAll('button').forEach(t=>t.setAttribute('aria-pressed',t===b));
 s.querySelector('img').alt='原型 · '+b.textContent;
});
let group=-1;
function show(){
 let n=0;
 const term=q.value.trim().toUpperCase();
 cards.sort((a,b)=>{let x=a.dataset,y=b.dataset;return [0,x.cost-y.cost,y.hp-x.hp][sort.selectedIndex]||x.id-y.id});
 for(const card of cards){card.hidden=(group===3?card.dataset.aa!=='1':group>=0&&+card.dataset.g!==group)||!card.textContent.toUpperCase().includes(term);if(!card.hidden)n++;deck.append(card)}
 tabs.forEach((b,i)=>b.setAttribute('aria-pressed',i===group+1));
 document.querySelector('#count').textContent=n+' / 42 个条目';empty.hidden=n>0
}
tabs.forEach((b,i)=>b.onclick=()=>{group=i-1;show()});q.oninput=sort.onchange=show;empty.querySelector('button').onclick=()=>{group=-1;q.value='';sort.selectedIndex=0;show()};show()
</script></html>"""
html=html.replace('FLAG',url(Image.open(GAME/'zjtri.pcx')))
(GAME.parent/'A87阵营图鉴.html').write_text(html.replace('CARDS','\n'.join(cards)),encoding='utf8')
demo=html.split('<div class="hero">')[0]+"""<style>main{max-width:860px}.stage.concept button{font-size:15px}.stage{margin:0 0 15px}h1{font-size:32px}</style>
<main><h1>A87PROTO · 原型</h1><p>切换八个待命朝向和战场动作，查看游戏中的原型精灵。</p>
<div id="deck" style="display:block">"""+concept()+panel('A87PROTO',0,a,url)+"""</div>
<p>累计承受 10 次异主攻击，初始生成我方蓝牌，老兵和精英生成黄牌。</p></main>
<script>const deck=document.querySelector('#deck');"""+html[html.index('deck.addEventListener'):html.index('let group=-1;')]+'</script></html>'
(GAME.parent/'A87PROTO战场预览.html').write_text(demo,encoding='utf8')
