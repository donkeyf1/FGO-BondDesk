"""仅处理国服七列布局的经验卡。每批限制在确认页能逐一看到的范围内。"""
from pathlib import Path
import time
import cv2
import numpy as np
from device import require

with np.load(Path(__file__).with_name('embers.npz'),allow_pickle=False) as data:
    T={k:data[k] for k in data.files}


def policy(o):
    if o is None:return dict(mode='stop',stars=[4],limit=63,authorized=False)
    require(type(o) is dict and set(o)=={'mode','stars','limit','authorized'} and
            o['mode'] in ('stop','store','sell','both') and type(o['stars']) is list and
            1<=len(o['stars'])<=2 and all(type(s) is int and s in (4,5) for s in o['stars']) and
            len(set(o['stars']))==len(o['stars']) and type(o['limit']) is int and o['limit'] in (63,105,0)
            and type(o['authorized']) is bool,'种火设置无效。')
    require(o['mode'] not in ('sell','both') or o['authorized'],'本次没有授权变还，未执行。')
    return dict(o)


def score(a,x,y,t,r=2):
    h,w=t.shape[:2]
    box=a[y-r:y+h+r,x-r:x+w+r]
    if box.shape[0]<h or box.shape[1]<w:return -1.
    return float(cv2.minMaxLoc(cv2.matchTemplate(box,t,cv2.TM_CCOEFF_NORMED))[1])


def near(a,x,y,key,s=.91):
    return score(a,x,y,T[key])>=s


def sell(a):
    return (near(a,1032,6,'sell') and near(a,49,99,'selTab') and
            a[108:145,17:32,2].mean()>170 and not near(a,565,29,'prompt'))


def store(a):
    return (near(a,985,6,'store') and near(a,49,99,'selTab') and near(a,1080,321,'inward')
            and a[108:145,17:32,2].mean()>170 and a[342:384,1079:1092,2].mean()>190
            and not near(a,202,75,'moveTitle'))


def empty(a):
    if store(a):
        # OCR independently confirms selected=0 before any move.
        return (a[452:489,1084:1098,2].mean()<162)
    return near(a,812,113,'empty',.97)


def point(i):
    return 136+133*(i%7),245+142*(i//7)


def selected(a,x,y):
    b,g,r=a[y-32:y+31,x-60:x-54].astype('int16').transpose(2,0,1)
    return ((g>165)&(g-r>53)&(b>108)).mean()>.48


def portrait(a,x,y,tiny):
    # 两档分别验证全职阶和普通职阶的中心纹样，不依赖角落的职阶图标。
    r=23 if tiny else 33
    y+=1 if tiny else 3
    crop=a[y-r:y+r,x-r:x+r]
    if crop.shape!=(r*2,r*2,3):return 0
    reduced=cv2.resize(cv2.cvtColor(crop,cv2.COLOR_BGR2GRAY),(16,16),interpolation=cv2.INTER_AREA)
    sims=[float(cv2.matchTemplate(reduced,t,cv2.TM_CCOEFF_NORMED)[0,0]) for t in T['centers']]
    four,five=max(sims[:2]),max(sims[2:])
    if max(four,five)<.80 or abs(four-five)<.20:return 0
    return 5 if five>four else 4


def rarity(a,x,y,tiny=False):
    if tiny:
        if score(a,x-13,y+37,T['tinyGold'])<.80:return 0
        templates=('tinyRow','tinyExpFiveRow') if y==244 else ('tinyStars','tinyExpFive')
        five=max(score(a,x-6,y+23,T[k]) for k in templates)
        four=max(score(a,x,y+23,T[k]) for k in ('tinyFour','tinyFourExp'))
    else:
        if score(a,x-20,y+55,T['gold'])<.80:return 0
        five=max(score(a,x-9,y+34,T[k]) for k in ('stars','starsStore'))
        four=max(score(a,x-1,y+34,T[k]) for k in ('fourStars','fourExp'))
    # 四星、五星图案间距不同。星标、经验值字样与卡面必须全部相符。
    kind=portrait(a,x,y,tiny)
    if kind==5 and five>.89 and five-four>.16:return 5
    if kind==4 and four>(.78 if tiny else .86) and four-five>.16:return 4
    return 0


def cards(a,stars):
    out=[]
    for i in range(21):
        x,y=point(i)
        n=rarity(a,x,y)
        if n not in stars or selected(a,x,y):break
        out.append(n)
    return out


def preview(a,expected):
    if not (0<len(expected)<=21 and near(a,565,29,'prompt') and near(a,790,605,'confirm')
            and near(a,397,608,'cancel') and near(a,555,547,'ask')):return False
    for i in range(27):
        x,y=231+100*(i%9),137+107*(i//9)
        if i<len(expected):
            if rarity(a,x,y,True)!=expected[i]:return False
        else:
            # 确保复核网格余下位置没有其它卡片。
            if a[y-32:y+31,x-32:x+32].std(axis=(0,1)).max()>22:return False
    return True


def wait(dev,test,what,seconds=12):
    stop=time.monotonic()+seconds
    while True:
        require(not dev.cancelled(),'已请求暂停。')
        a=dev.snap()[1]
        if test(a):return a
        require(time.monotonic()<stop,'种火处理暂停，未确认'+what+'。请核对游戏画面。')
        time.sleep(.24)


def click(dev,test,x,y,what,delay=.85):
    wait(dev,test,what)
    dev.guard()
    require(not dev.cancelled() and test(dev.snap()[1]),what+'已变化，停止点击。')
    dev.run('shell','input','tap',x,y)
    time.sleep(delay)


def select_batch(dev,valid,expected):
    require(0<len(expected)<=21,'未核验到符合条件的经验卡。')
    def verify(a,n):
        if not valid(a):return False
        return all(selected(a,*point(i))==(i<n) for i in range(21))
    dev.guard()
    for i,rank in enumerate(expected):
        if i and i%7==0:dev.guard()
        x,y=point(i)
        a=wait(dev,lambda b:verify(b,i),'种火选中状态',4)
        require((i or empty(a)) and rarity(a,x,y)==rank,'种火卡面、星级或初始选中数变化。')
        dev.run('shell','input','tap',x,y)
        time.sleep(.2)
    return wait(dev,lambda a:verify(a,len(expected)),'种火已选状态')


def sell_batch(dev,settings,expected):
    opts=policy(settings)
    require(opts['mode'] in ('sell','both') and opts['authorized'] and
            all(n in opts['stars'] for n in expected),'本次未授权变还这些种火。')
    a=select_batch(dev,sell,expected)
    require(near(a,1219,567,'sellZero',.96),'稀有魔力棱镜数量不为零或无法辨认，已停止。')
    click(dev,lambda b:sell(b) and near(b,1219,567,'sellZero',.96) and
          all(selected(b,*point(i))==(i<len(expected)) for i in range(21)),1150,668,'灵基变还列表')
    click(dev,lambda a:preview(a,expected),840,629,'逐张核验种火的最终变还清单',1.75)


def grid(a):
    import cardlayout
    return {'小':7,'中':6,'大':5}.get(cardlayout.size(a),0)


def layout(dev,valid,target=7,*,lantern_list=False):
    # 梦火名单是单选页，不能复用种火列表的选中数量。
    def safe(b):
        return valid(b) and (lantern_list or empty(b))
    label='梦火' if lantern_list else '种火'
    initial=grid(wait(dev,lambda b:safe(b) and grid(b),label+'列表尺寸'))
    old=initial
    for _ in range(3):
        if old==target:
            wait(dev,lambda b:safe(b) and grid(b)==target,label+'列表排列稳定')
            if initial!=target:dev.log(f'{label}列表已从 {initial} 列切到 {target} 列。')
            return initial
        click(dev,lambda b:safe(b) and grid(b)==old,30,670,'卡面排列按钮',1)
        a=wait(dev,lambda b:safe(b) and grid(b) not in (0,old),'切换卡面列数')
        old=grid(a)
    raise RuntimeError('无法设置种火列表列数。')


def ratios(a,boxes):
    import lantern,re
    rows=lantern.read(a,boxes)
    out=[]
    for value,confidence in rows:
        m=re.fullmatch(r'(\d{1,4})/(\d{1,4})',value.replace(' ',''))
        require(m and confidence>=.97,'未能准确读取种火数量，请人工核对。')
        out.append(tuple(map(int,m.groups())))
    require(len(out)==len(boxes),'无法读取种火容量。')
    return out


def capacity(a,count=0):
    (selected_count,remaining),(space,total)=ratios(a,[(487,106,589,153),(1091,580,1220,612)])
    require(selected_count==count and remaining==space and 0<=space<=total and total>0,
            '保管室容量或选中数量不符，未继续。')
    return space


def archive_batch(dev,expected,space):
    require(0<len(expected)<=space,'保管室空间不足。')
    a=select_batch(dev,store,expected)
    require(capacity(a,len(expected))==space,'保管室数据发生变化。')
    click(dev,lambda b:store(b) and near(b,1120,645,'decision',.86) and
          all(selected(b,*point(i))==(i<len(expected)) for i in range(21)),1150,668,'保管室存入列表')
    click(dev,lambda a:all(near(a,x,y,k) for x,y,k in [(202,75,'moveTitle'),(395,334,'move'),
          (791,578,'execute'),(397,579,'stop')]),836,601,'从持有栏位移入保管室')
    click(dev,lambda a:near(a,202,75,'moveTitle') and near(a,373,355,'stored') and
          near(a,586,578,'closeStored'),640,604,'入库成功回执',1.25)
    a=wait(dev,lambda b:store(b) and empty(b),'入库后列表')
    require(capacity(a)==space-len(expected),'保管室余量与预期不符，已暂停。')


def sell_receipt(dev):
    click(dev,lambda a:near(a,565,29,'prompt') and near(a,526,216,'sold') and
          near(a,587,606,'receipt'),640,629,'变还成功回执',1.45)
    return wait(dev,lambda a:sell(a) and empty(a),'变还后列表')


def branch(dev,kind):
    import lantern
    dest='storeBtn' if kind=='sell' else 'formationBtn'
    click(dev,lambda a:lantern.ispage(a,'main'),1188,650,'关卡列表菜单')
    click(dev,lambda a:lantern.ispage(a,'menu','menuClose') and
          (near(a,763,617,dest) if kind=='sell' else near(a,257,618,dest)),
          809 if kind=='sell' else 308,598,'菜单中的商店或编队')
    if kind=='sell':
        click(dev,lambda a:near(a,951,9,'shopTitle') and near(a,949,321,'shop'),1018,342,'灵基变还入口')
        return sell
    click(dev,lambda a:near(a,1150,7,'formation') and near(a,927,598,'archiveBtn'),930,612,'灵基保管室入口')
    return store


def leave(dev,kind,valid):
    import lantern
    click(dev,lambda b:valid(b) and empty(b) and lantern.ispage(b,'back'),88,40,'种火列表返回')
    click(dev,lambda b:lantern.ispage(b,'back') and (near(b,951,9,'shopTitle') if kind=='sell'
          else near(b,1150,7,'formation')),87,41,'返回原关卡列表')


def clean_list(dev,kind,opts,remaining):
    import ember_filter
    valid=store if kind=='store' else sell
    a=wait(dev,lambda b:valid(b) and empty(b),'已清空选择的从者列表',24)
    space=capacity(a) if kind=='store' else 9999
    if not space:return 0,True
    original=layout(dev,valid)
    done=0
    ranks=sorted(opts['stars'])
    label='、'.join(map(str,ranks))
    dev.log(f'正在筛选 {label} 星经验值，逐张核实种火卡面。')
    ember_filter.apply(dev,kind,ranks,valid)
    layout(dev,valid)
    while done<remaining and space:
        def identifiable(b):
            return valid(b) and empty(b) and grid(b)==7 and (
                near(b,307 if kind=='store' else 303,415,'none') or bool(cards(b,ranks)))
        try:
            a=wait(dev,identifiable,'种火卡面及星级',12)
        except RuntimeError as exc:
            if not done or '未确认种火卡面及星级' not in str(exc):raise
            # 已有成功回执，仅在主仓持有数确认低于上限时结束本次处理。
            a=wait(dev,lambda b:valid(b) and empty(b) and grid(b)==7,'处理后的列表')
            if kind!='store' or capacity(a)!=space:raise
            owned,total=ratios(a,[(13,119,174,158)])[0]
            if not 0<owned<total:raise
            dev.log('已确认持有数低于上限，后续卡片无法识别，本次不再处理。')
            ember_filter.reset(dev,kind,valid)
            if original!=7:layout(dev,valid,original)
            return done,False
        if near(a,307 if kind=='store' else 303,415,'none'):break
        expected=cards(a,ranks)[:min(space,remaining-done,18)]
        require(expected,'未能核实经验值卡面与星级，不执行。')
        if kind=='store':
            archive_batch(dev,expected,space)
            space-=len(expected)
        else:
            sell_batch(dev,opts,expected)
            sell_receipt(dev)
        done+=len(expected)
        action='变还' if kind=='sell' else '存入'
        summary='、'.join(f'{expected.count(rank)} 张 {rank} 星' for rank in ranks if rank in expected)
        dev.log(f'已核实{action} {summary}种火。')
    ember_filter.reset(dev,kind,valid)
    if original!=7:layout(dev,valid,original)
    return done,not space


def handle(dev,bundle,step,cfg):
    import bridge,lantern,navigation,overflow
    opts=policy(bundle.get('_embers'))
    require(opts['mode']!='stop','检测到从者满仓。请手动清理，或配置种火处理后继续。')
    require(not bridge.state()['device_running'],'BBC 尚未停止，不能处理种火。')
    overflow.dismiss(dev)
    time.sleep(1)
    lantern.to_list(dev,bundle,step,cfg,True)
    quest=bundle['quest']
    def verify():
        def location(a):return lantern.ispage(a,'main') and navigation.last_quest(a,quest)
        a=wait(dev,location,'原关卡列表',32)
        navigation.checked_card(dev,quest,a,location(a),main=lambda b:lantern.ispage(b,'main'))
    verify()
    total=0
    max_cards=opts['limit'] or 9999
    for kind in (('store','sell') if opts['mode']=='both' else (opts['mode'],)):
        valid=branch(dev,kind)
        n,full=clean_list(dev,kind,opts,max_cards-total)
        total+=n
        leave(dev,kind,valid)
        verify()
        if total>=max_cards or not full:break
    require(total>0,'没有可处理的指定星级种火或保管室已满，已暂停。')
    dev.log(f'本次共处理 {total} 张种火，已核对原关卡，继续未结算局。')
