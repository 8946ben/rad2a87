"""Player-facing attribute tables for the A87 field guide."""
from html import escape

# Only real offensive weapons count. Scanners, disguise and defusing tools also
# use projectiles but cannot be used as anti-air guns.
SLOTS={
    'N':['步枪'],'BLUE':['步枪'],'YELLOW':['步枪'],'DOG':['扑咬'],
    'PROTO':['拳击','重击'],'DESO':['辐射枪'],'SNIPE':['狙击枪'],'IVAN':['定时弹'],
    'TANY':['双枪','爆破'],'MINER':['近战'],'MINERB':['近战'],'MINERY':['近战'],
    'KUANG':['坦克炮'],'FC':['电弧','磁力波'],'TY':['机炮','高射炮'],
    'WX':['主炮','导弹'],'YZJ':['航弹'],'SUB':['鱼雷','巡航导弹'],
    'MMM':['合成炮','防空炮'],'BELIEF':['机枪'],'FLAK':['防空炮'],'COIL':['电弧','充能电弧'],
}
ROLES={
    'ENGINEER':'维修 · 占领 · 拆弹','SPY':'伪装 · 渗透','YUN':'两栖运输','BASEM':'展开建造场',
    'BASE':'建筑生产','POWER':'发电','BARR':'步兵训练','GARA':'载具生产','SHIP':'海军生产',
    'REPA':'载具维修','RADAR':'雷达侦察','LIBR':'高级科技','CLON':'复制步兵','WALL':'阻挡通行',
    'ADMIN':'收编 · 发电','CARTOON':'特殊补给','DOT':'一次诱引','REDBOMB':'全图召集',
    'MM':'敞篷载员 · 采矿'
}

def yes(x,key):
    return x.get(key,'').lower() in ('yes','true','1')

def card_stats(k,x,r,art,names):
    unit=k[3:]
    facts=[]
    weapons=[]
    targets=set()
    def add(label,value):
        facts.append(f'<div><dt>{label}</dt><dd>{escape(str(value))}</dd></div>')
    def add_weapon(slot,label):
        w=r[x[slot].upper()]
        p=r[w['Projectile'].upper()]
        target='对空' if yes(p,'AA') else '对地'
        if unit=='SUB':target='对海' if slot=='Primary' else '对陆'
        if unit=='DOG':target='对步兵'
        targets.add(target)
        def params(data):
            damage=data['Damage']
            if unit=='MMM':damage='随驻军'
            elif unit=='SUB' and slot=='Secondary':damage=r['GENERAL']['CMislDamage']
            elif unit=='IVAN':damage=r['COMBATDAMAGE']['IvanDamage']
            if int(data.get('Burst',1))>1:damage+=' × '+data['Burst']
            reach=(data['MinimumRange']+'–' if 'MinimumRange' in data else '')+data['Range']
            return damage,reach,data['ROF']
        def row(title,values):
            weapons.append('<tr><th scope="row">'+title+'</th>'+''.join(f'<td>{v}</td>' for v in values)+'</tr>')
        values=params(w)
        row(target+' · '+label,values)
        elite=x.get('Elite'+slot)
        if elite and elite.upper() in r and params(r[elite.upper()])!=values:
            row('精英'+target+' · '+label,params(r[elite.upper()]))
    if unit=='KC':
        for n in range(6):
            add_weapon('Weapon'+str(n+1),str(n//2+1)+'档')
    else:
        for slot,label in zip(('Primary','Secondary'),SLOTS.get(unit,[])):
            add_weapon(slot,label)
    aa='对空' in targets
    if unit=='MMM':
        role='对地、对空 · 需驻军'
    elif unit=='MM':
        role='无自带武器 · 乘员可射击'
    elif weapons:
        role='、'.join(t for t in ('对地','对海','对陆','对步兵','对空') if t in targets)
    else:
        role=ROLES[unit]
    if unit in ('MM','MMM'):
        cap=int(x['A87.MiningFactory.MaxMiners'])
        born=int(x['SlavesNumber'])
        mobile=unit=='MM'
        add('初始矿工',f'出厂 {born} 名普通矿工' if mobile else f'直接建造 {born} 名，展开保留原班矿工')
        add('转化上限',f'共 {cap} 名矿工，新建后还能转化 {cap-born} 人')
        add('载员上限' if mobile else '驻军上限',
            f"{x['Passengers']} 人，单人体积 ≤ {x['SizeLimit']}" if mobile else f"{x['MaxNumberOccupants']} 人，与矿工分开计算")
        add('转化顺序','新兵、蓝牌、黄牌先转为对应矿工，矿工满编后才占驻防位')
        add('阵亡补员',x['SlaveRegenRate']+' 帧后按普通矿工补员')
        add('摊位被毁','存活矿工每人返还 1 名新兵')
        if not mobile:add('合成火力','按驻军武器伤害和火力倍率合计，空驻军伤害为 0')
    if unit.startswith('MINER'):
        add('背筐容量',x['Storage']+' 单位')
        add('采集间隔',x['HarvestRate']+' 帧')
    if unit=='YUN':
        add('运输容量',x['Passengers']+' 点，单个单位体积 ≤ '+x['SizeLimit'])
    if unit=='ADMIN':
        add('收编半径',x['A87.AdminOnBuild.Range']+' 格')
        add('可收编类型',str(len(x['A87.AdminOnBuild.Types'].split(',')))+' 类，限中立 A87')
    if unit=='CARTOON':
        add('存续时间',x['AutoDeath.AfterDelay']+' 帧后自动销毁')
        add('70% 单位','附近 1 名中立 A87 步兵或 1 辆中立 A87 载具')
        add('20% 金钱','与普通金钱箱相同')
        add('10% 升级','与普通升级箱相同')
    if unit=='REDBOMB':
        sw=r[x['SuperWeapon'].upper()]
        add('充能时间',sw['RechargeTime']+' 分钟（游戏时间）')
        add('落点效果','无直接伤害，无辐射')
    if unit=='SUB':
        add('导弹储备',x['SpawnsNumber']+' 枚，补充间隔 '+x['SpawnRegenRate']+' 帧')
        add('精英导弹','单枚中心伤害 '+r['GENERAL']['CMislEliteDamage'])
    if unit=='IVAN':
        add('引爆延迟',r['COMBATDAMAGE']['IvanTimedDelay']+' 帧')
    if 'SensorsSight' in x:add('探测距离',x['SensorsSight']+' 格')
    if 'Size' in x:add('单位体积',x['Size'])
    if 'Foundation' in art:add('建筑占地',art['Foundation'].replace('x',' × '))
    if 'BuildLimit' in x:add('数量限制',x['BuildLimit'])
    if x.get('TechLevel','-1')!='-1':add('科技等级',x['TechLevel'])
    if yes(x,'A87.MiningFactory.Convertible'):
        add('进摊转化',names[x['A87.MiningFactory.MinerType']])
    flags=[label for key,label in [('SelfHealing','自愈'),('ImmuneToPsionics','免疫心控'),
        ('Cloakable','可隐形'),('CanDisguise','可伪装'),('Occupier','可进驻'),
        ('C4','C4 爆破'),('Spyable','可被间谍渗透'),('Powered','需要供电'),
        ('OpportunityFire','移动射击'),('DetectDisguise','识破伪装')] if yes(x,key)]
    if x.get('Crushable','').lower()=='no' and 'Size' in x:flags.append('不可碾压')
    if int(x.get('A87.MemberValue','0'))>0:flags.append('参与雕塑生命共享')
    if flags:add('其他特性','、'.join(flags))
    if not weapons and unit!='MM':add('常规武器','无')
    table=''
    if weapons:
        table='<table><thead><tr><th>武器</th><th>伤害</th><th>射程</th><th>间隔</th></tr></thead><tbody>'+''.join(weapons)+'</tbody></table>'
    badges=f'<div class="roles"><b>{role}</b><span>视野 {x["Sight"]} 格</span></div>'
    return aa,badges+'<dl>'+''.join(facts)+'</dl>'+table
