"""仅处理国服七列布局的经验卡。每批限制在确认页能逐一看到的范围内。"""
from pathlib import Path
import time
import cv2
import numpy as np
from device import require
from theme_match import foreground_match

with np.load(Path(__file__).with_name('embers.npz'),allow_pickle=False) as data:
    T={k:data[k] for k in data.files}


def policy(o):
    if o is None:return dict(mode='stop',stars=[4],limit=63,authorized=False)
    if type(o)==dict and o.get('nativeBBC') is True:
        import bbc_embers
        return bbc_embers.policy(o)
    require(type(o) is dict and set(o)=={'mode','stars','limit','authorized'} and
            o['mode'] in ('stop','store','sell','both','train') and type(o['stars']) is list and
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


def header(a,x,y,key):
    # 仅页头文字随剧情底图变化。分类页签、存入方向、勾选和提交控件仍用原有校验。
    if key not in ('sell','store','shopTitle','formation','trainTitle','trainPick'):return False
    t=T[key]
    h,w=t.shape[:2]
    return foreground_match(a[y:y+h,x:x+w],t)


def near(a,x,y,key,s=.91):
    return score(a,x,y,T[key])>=s or header(a,x,y,key)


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


def wait(dev,test,what,seconds=12,*,stage='种火页面'):
    stop=time.monotonic()+seconds
    tried=0
    while True:
        require(not dev.cancelled(),'已请求暂停。')
        a=dev.snap()[1]
        if test(a):return a
        if tried<3 and seconds>=8 and time.monotonic()>=stop:
            import ds_recovery
            tried+=1
            if ds_recovery.fallback(dev,a,stage,ready=lambda frame:test(frame[1]),cause=f'等待{what}超过 {seconds:g} 秒'):
                stop=time.monotonic()+10
                continue
        require(time.monotonic()<stop,'种火处理暂停，未确认'+what+'。请核对游戏画面。')
        time.sleep(.24)


def click(dev,test,x,y,what,delay=.85):
    wait(dev,test,what)
    dev.guard()
    require(not dev.cancelled() and test(dev.snap()[1]),what+'已变化，停止点击。')
    dev.run('shell','input','tap',x,y)
    time.sleep(delay)


def red_frame(a):
    x,y=point(0)
    b,g,r=a[y-36:y+36,x-61:x-48].astype('int16').transpose(2,0,1)
    return ((r>155)&(r-g>75)&(r-b>65)).mean(axis=0).max()>.65


def _can_delegate(dev):
    import device
    if not isinstance(dev,device.Device):return False
    require(getattr(dev,'active',True) and (not getattr(dev,'observer',None) or dev.confirmed),
            '未授权实操，未向 BBC 发送种火操作。')
    return not dev.cancelled()


def native_prepare(dev,kind,action):
    """仅调用 BBC 独立的列表入口和小图切换，由调用方按新画面接续。"""
    import bridge
    if not _can_delegate(dev) or getattr(dev,'no_ember_prepare',False):return False
    cfg=dev.guard()
    if dev.cancelled():return False
    try:
        r=bridge._request('bond_ember_prepare',dict(kind=kind,action=action,expected=bridge.config_id(cfg)))
    except RuntimeError as exc:
        if '未能完成 bond_ember_prepare' not in str(exc):raise
        dev.no_ember_prepare=True
        dev.log('当前 BBC 无法使用种火导航接口，本次沿用手帐导航。')
        return False
    dev.guard()
    steps=r.get('steps',[])
    label='切换小图' if action=='small' else '进入灵基变还' if kind=='sell' else '进入保管室'
    dev.log(f'BBC 搓丸子 · {label} · '+('已识别目标页' if r.get('ready') else '按当前画面继续')+
            f' · {len(steps)} 次操作。')
    return True


def native_drag(dev,valid,count):
    import bridge,device
    if not _can_delegate(dev) or valid not in (store,sell) or getattr(dev,'no_ember_drag',False):return False
    cfg=dev.guard()
    if dev.cancelled():return False
    try:
        r=bridge._request('bond_ember_drag',dict(kind='store' if valid is store else 'sell',
                         count=count,expected=bridge.config_id(cfg)))
    except RuntimeError as exc:
        if '未能完成 bond_ember_drag' not in str(exc):raise
        r={'detail':'接口不可用'}
    dev.guard()
    time.sleep(.36)
    image=dev.snap()[1]
    require(valid(image),'BBC 拖选后未返回原列表，未提交。')
    if r.get('drag') is True:
        dev.log(f'已调用 BBC 搓丸子红框拖选，目标 {count} 张。')
        return True
    dev.no_ember_drag=True
    dev.log('BBC 拖选未完成，切换手帐选择。'+str(r.get('detail',''))[:50])
    return any(selected(image,*point(i)) for i in range(21))


def block_select(dev,valid,a,expected):
    x,y=point(0)
    if red_frame(a):return False
    dev.guard()
    require(not dev.cancelled(),'已请求暂停。')
    native=native_drag(dev,valid,len(expected))
    if not native:
        if vars(dev).get('observer') and hasattr(dev,'active'):return False
        local_drag(dev,valid,x,y,expected)
    return verify_drag(dev,valid,expected)

def local_drag(dev,valid,x,y,expected):
    try:
        dev.run('shell','input','motionevent','DOWN',x,y)
        time.sleep(.85)
        held=dev.snap()[1]
        if valid(held) and red_frame(held) and not dev.cancelled():
            x,y=point(len(expected)-1)
            dev.run('shell','input','motionevent','MOVE',x,y)
            time.sleep(.3)
    finally:
        dev.run('shell','input','motionevent','UP',x,y)

def verify_drag(dev,valid,expected):
    time.sleep(.32)
    require(not dev.cancelled(),'已请求暂停。')
    b=dev.snap()[1]
    require(valid(b),'拖选后已离开种火列表。')
    seen={i for i in range(21) if selected(b,*point(i))}
    require(seen<=set(range(len(expected))),'拖选超过目标数量，未提交。')
    if len(seen)==len(expected):
        dev.log(f'红框拖选已核实 {len(expected)} 张种火。')
        return b
    dev.log(f'拖选命中 {len(seen)}/{len(expected)}，仅补选未选中的种火。')
    return False


def select_batch(dev,valid,expected):
    require(0<len(expected)<=21,'未核验到符合条件的经验卡。')
    target=set(range(len(expected)))
    def marked(a):
        return {i for i in range(21) if selected(a,*point(i))}
    a=wait(dev,lambda b:valid(b) and empty(b) and not marked(b),'种火未选状态',4)
    require(cards(a,(4,5))[:len(expected)]==expected,'种火卡面或星级已变化。')
    if len(expected)>1:
        result=block_select(dev,valid,a,expected)
        if result is not False:return result
    for i,rank in enumerate(expected):
        if i%7==0:dev.guard()
        a=dev.snap()[1]
        require(valid(a) and grid(a)==7,'种火列表已改变。')
        seen=marked(a)
        require(set(range(i))<=seen<=target,'选中位置已改变，未提交。')
        if i in seen:continue
        x,y=point(i)
        require(rarity(a,x,y)==rank and not dev.cancelled(),'待选种火位置或星级已变化。')
        dev.run('shell','input','tap',x,y)
        time.sleep(.2)
        wait(dev,lambda b:valid(b) and selected(b,x,y),'种火选中状态',4)
    return wait(dev,lambda b:valid(b) and marked(b)==target,'种火已选状态',4)


def _show_sale(dev,expected):
    require(1<=len(expected)<=18 and all(n in (4,5) for n in expected),'变还清单必须为 1–18 张四、五星种火。')
    a=select_batch(dev,sell,expected)
    require(near(a,1219,567,'sellZero',.96),'稀有魔力棱镜数量不为零或无法辨认，已停止。')
    click(dev,lambda b:sell(b) and near(b,1219,567,'sellZero',.96) and
          all(selected(b,*point(i))==(i<len(expected)) for i in range(21)),1150,668,'灵基变还列表')

def sell_batch(dev,settings,expected):
    opts=policy(settings)
    require(opts['mode'] in ('sell','both') and opts['authorized'] and
            all(n in opts['stars'] for n in expected),'本次未授权变还这些种火。')
    _show_sale(dev,expected)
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
    if target==7 and initial!=target and not lantern_list and valid in (store,sell):
        if native_prepare(dev,'sell' if valid is sell else 'store','small'):
            old=grid(wait(dev,lambda b:safe(b) and grid(b),'BBC 调整后的列数',5))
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
        require(m and confidence>=.97,f'种火数量读取失败，区域 {len(out)+1}，置信度 {confidence:.3f}。')
        out.append(tuple(map(int,m.groups())))
    require(len(out)==len(boxes),'无法读取种火容量。')
    return out


def capacity(a,count=0):
    (selected_count,remaining),(space,total)=ratios(a,[(487,106,589,153),(1091,580,1220,612)])
    require(selected_count==count and remaining==space and 0<=space<=total and total>0,
            '保管室容量或选中数量不符，未继续。')
    return space


def read_space(dev,a,count=0):
    import lantern,re
    from collections import Counter
    for attempt in range(3):
        if attempt:
            time.sleep(.35)
            dev.guard()
            a=dev.snap()[1]
            require(store(a) and (empty(a) if not count else
                    all(selected(a,*point(i))==(i<count) for i in range(21))),
                    '保管室页面或选中卡片发生变化。')
        try:
            return capacity(a,count)
        except RuntimeError as exc:
            dev.log(f'保管室数量复读 {attempt+1}，改用多个区域交叉核对。{exc}')
        boxes=[(487,106,589,153),(1091,580,1220,612)]
        try:
            rows=lantern.read(a,[(x-r,y+d,u+r,v-d) for x,y,u,v in boxes
                                  for r,d in [(0,0),(3,-2),(0,4),(-3,2)]])
        except RuntimeError:
            continue
        def votes(group):
            counts=Counter()
            for value,score in group:
                match=re.fullmatch(r'([0-9]{1,4})/([0-9]{1,4})',value.replace(' ',''))
                if match and score>=.88:counts[tuple(map(int,match.groups()))]+=1
            return [pair for pair,n in counts.items() if n>=2]
        top,bottom=votes(rows[:4]),votes(rows[4:])
        # 已满时顶部只有三个字符，宽框会混入相邻文字。仅在下方已交叉确认 0 格时缩窄复核。
        if not count and not top and len(bottom)==1 and bottom[0][0]==0 and empty(a):
            try:
                small=votes(lantern.read(a,[(501,109,575,150),(503,111,573,148),(507,112,569,147)]))
                if small==[(0,0)]:top=small
            except RuntimeError:
                continue
        if len(top)==len(bottom)==1:
            n,left=top[0]
            space,total=bottom[0]
            if n==count and left==space and count<=space<=total and total>0:
                dev.log(f'保管室两处读数一致，已选 {count}，剩余 {space}。')
                return space
        # No selected cards. A stable free-space label alone can guide
        # selection, but never infer zero space or authorize a sale from it.
        if count and not top and len(bottom)==1 and bottom[0][0]==count and bottom[0][1]>=count:
            if all(selected(a,*point(i))==(i<count) for i in range(21)):
                dev.log(f'按逐张选择标记和保管室余量核对 {count} 张。')
                return count
        if not count and not top and len(bottom)==1 and empty(a):
            space,total=bottom[0]
            if 0<space<=total:
                dev.log(f'按保管室余量 {space} 选择，提交前复核选中数量。')
                return space
    raise RuntimeError('保管室多次读数不一致，未提交或改用变还。')


def stored_space(dev,expected):
    # 入库已提交且已关闭成功回执，只重读，不重放按钮操作。
    for attempt in range(2):
        a=wait(dev,lambda b:store(b) and empty(b),'入库后列表')
        try:
            observed=read_space(dev,a) if expected==0 else capacity(a)
            require(observed==expected,f'保管室余量 {observed}，预期 {expected}。')
            return True
        except RuntimeError as exc:
            if attempt:
                dev.log(f'已收到入库成功回执，余量未核实（预期 {expected}）。{exc} 本次不再整理或变还，继续周回。')
                return False
            time.sleep(.45)


def archive_batch(dev,expected,space):
    require(0<len(expected)<=space,'保管室空间不足。')
    a=select_batch(dev,store,expected)
    require(read_space(dev,a,len(expected))==space,'保管室数据发生变化。')
    click(dev,lambda b:store(b) and near(b,1120,645,'decision',.86) and
          all(selected(b,*point(i))==(i<len(expected)) for i in range(21)),1150,668,'保管室存入列表')
    click(dev,lambda a:all(near(a,x,y,k) for x,y,k in [(202,75,'moveTitle'),(395,334,'move'),
          (791,578,'execute'),(397,579,'stop')]),836,601,'从持有栏位移入保管室')
    click(dev,lambda a:near(a,202,75,'moveTitle') and near(a,373,355,'stored') and
          near(a,586,578,'closeStored'),640,604,'入库成功回执',1.25)
    return stored_space(dev,space-len(expected))


def qp_limit(a):
    return all(near(a,x,y,k) for x,y,k in (
        (565,29,'prompt'),(486,176,'qpCap'),(482,252,'qpLoss'),
        (300,538,'receipt'),(558,539,'qpEnhance'),(879,537,'qpYes')))


def sold_page(a):
    return (near(a,565,29,'prompt') and near(a,587,606,'receipt') and
            (near(a,526,216,'sold') or near(a,524,160,'soldHigh')))


def sell_receipt(dev):
    # Only reached after sell_batch validated all selected embers and submitted the list.
    a=wait(dev,lambda b:sold_page(b) or qp_limit(b),'变还回执或量子上限提示')
    if qp_limit(a):
        dev.log('量子已达上限，按已核验的种火清单继续变还，不再获得量子。')
        click(dev,qp_limit,925,559,'量子上限确认',.45)
    click(dev,sold_page,640,629,'变还成功回执',.55)
    return wait(dev,lambda a:sell(a) and empty(a),'变还后列表')


def branch(dev,kind):
    import lantern
    require(kind in ('sell','store'),'未知的种火处理类型。')
    dest='storeBtn' if kind=='sell' else 'formationBtn'
    valid=sell if kind=='sell' else store
    def menu(a):
        return lantern.ispage(a,'menu','menuClose') and near(a,763 if kind=='sell' else 257,617,dest)
    def entry(a):
        return (near(a,951,9,'shopTitle') and near(a,949,321,'shop') if kind=='sell' else
                near(a,1150,7,'formation') and near(a,927,598,'archiveBtn'))
    wait(dev,lambda a:lantern.ispage(a,'main'),'关卡列表菜单')
    page=None
    if native_prepare(dev,kind,'open'):
        page=wait(dev,lambda a:valid(a) or entry(a) or menu(a) or lantern.ispage(a,'main'),
                  'BBC 导航后的种火入口',6)
        if valid(page):return valid
    if page is None or not entry(page):
        if page is None or not menu(page):
            click(dev,lambda a:lantern.ispage(a,'main'),1188,650,'关卡列表菜单')
        click(dev,menu,809 if kind=='sell' else 308,598,'菜单中的商店或编队')
    if kind=='sell':
        click(dev,entry,1018,342,'灵基变还入口')
        return sell
    click(dev,entry,930,612,'灵基保管室入口')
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
    space=read_space(dev,a) if kind=='store' else 9999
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
        expected=cards(a,ranks)[:min(space,remaining-done,21 if kind=='store' else 18)]
        require(expected,'未能核实经验值卡面与星级，不执行。')
        if kind=='store':
            if archive_batch(dev,expected,space) is False:
                done+=len(expected)
                ember_filter.reset(dev,kind,valid)
                if original!=7:layout(dev,valid,original)
                return done,False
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


def completed_targets(dev):
    # engine.run 每次手动启动都会新建 Device。自动换段、补给和重启 BBC 共用同一个。
    return vars(dev).setdefault('_completed_training',set())


def return_menu(a,*,read_title=False):
    """Only menus or idle, empty inventories can be dismissed on a return route."""
    import lantern
    if not isinstance(a,np.ndarray) or a.shape!=(720,1280,3) or not lantern.ispage(a,'back'):return ''
    if sell(a):return '灵基变还（已选 0 张）' if empty(a) else ''
    if store(a):
        if not empty(a):return ''
        try:count=ratios(a,[(487,106,589,153)])[0][0]
        except RuntimeError:return ''
        return '灵基保管室（已选 0 张）' if count==0 else ''
    if lantern.ispage(a,'strength'):return '强化'
    if near(a,1150,7,'formation'):return '编队'
    if near(a,951,9,'shopTitle'):return '商店'
    if not read_title or not lantern.ispage(a,'main'):return ''
    # A different version of the heading can still be read. Never use the
    # corner button alone. It also appears on the daily quest list itself.
    try:words=lantern.read(a,[[1120,0,1278,62],[950,0,1278,62]])
    except RuntimeError:return ''
    for word,score_ in words:
        title=''.join(word.split())
        if score_>=.90 and title in ('强化','编队','编成','商店','达·芬奇工房'):
            return title
    return ''


def verify_native_return(dev,quest,*,startup=False):
    """Resume navigation only after BBC has finished. Never replay an inventory command."""
    import lantern,navigation,relaunch
    point=None
    route=None
    visited=set()
    stage='周回启动回关' if startup else '种火处理后回关'
    def arrived(a):
        nonlocal point,route
        point=route=None
        if return_menu(a):return True
        if lantern.ispage(a,'main'):
            # 退出商店后可能回到终端，不能直接把它当成关卡列表。
            if isinstance(a,np.ndarray) and quest.get('name'):
                candidate=relaunch.known(a,quest)
                if candidate and candidate[0] in ('迦勒底之门','每日任务','终端中的终章','终章光谱节点'):
                    if candidate[0] in visited:return False
                    route=candidate
                    return True
            point=navigation.seek_quest(dev,a,quest)
        return bool(point)
    def on_list(a):
        return not return_menu(a) and lantern.ispage(a,'main')
    taps=0
    last=''
    deadline=time.monotonic()+48
    while True:
        require(not dev.bbc_active and not dev.cancelled(),'BBC 尚未交回或已请求暂停，未操作种火菜单。')
        frame=wait(dev,arrived,'原关卡列表',12,stage=stage)
        if point:
            checked=navigation.checked_card(dev,quest,frame,point,main=on_list)
            return checked[0] if startup else None
        if route:
            require(time.monotonic()<deadline and not dev.cancelled() and not dev.bbc_active,
                    '回关入口发生变化或任务已停止，未继续。')
            # 只走已校验的关卡入口，不操作登录、编成、助战或出击。
            dev.guard()
            fresh=dev.snap()[1]
            if relaunch.known(fresh,quest)!=route:continue
            require(not dev.cancelled() and not dev.bbc_active,'已停止回关。')
            label,(x,y)=route
            dev.log('返回原关卡 · '+label)
            dev.run('shell','input','tap',x,y)
            visited.add(label)
            time.sleep(1.65)
            continue
        name=return_menu(frame)
        require(time.monotonic()<deadline and taps<2,'未能退出分类菜单。请核对游戏画面。')
        time.sleep(.24 if not last else .65)
        dev.guard()
        current=dev.snap()[1]
        if not name or return_menu(current)!=name:continue
        require(not dev.cancelled() and not dev.bbc_active,'已停止种火回关，未点击关闭。')
        dev.log(('周回启动，' if startup else 'BBC 已交回，')+f'关闭「{name}」，返回原关卡列表。')
        dev.run('shell','input','tap',88,41)
        taps+=1
        last=name
        time.sleep(1.2)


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
        def location(a):return lantern.ispage(a,'main') and navigation.seek_quest(dev,a,quest)
        a=wait(dev,location,'原关卡列表',32)
        navigation.checked_card(dev,quest,a,location(a),main=lambda b:lantern.ispage(b,'main'))
    verify()
    if opts.get('nativeBBC'):
        import bbc_embers
        return bbc_embers.process(dev,opts,bundle.get('_training') or [],lambda:verify_native_return(dev,quest))
    total=0
    max_cards=opts['limit'] or 9999
    if bundle.get('_training'):
        import training
        for target in bundle['_training']:
            if total>=max_cards:break
            if (target['id'],target['level']) in completed_targets(dev):
                dev.log(f"{target['name']} 本轮已达到强化目标或等级上限，跳过。")
                continue
            total+=training.one(dev,target,opts['stars'],max_cards-total,preview_only=False)
            verify()
    order={'both':('store','sell'),'train':()}.get(opts['mode'],(opts['mode'],))
    for kind in order:
        if total>=max_cards:break
        if kind=='store' and opts['mode']=='both' and vars(dev).get('_storage_full'):
            dev.log('本轮已确认保管室满，直接变还剩余种火。')
            continue
        valid=branch(dev,kind)
        n,full=clean_list(dev,kind,opts,max_cards-total)
        total+=n
        leave(dev,kind,valid)
        verify()
        if kind=='store' and full and opts['mode']=='both':
            dev._storage_full=True
            dev.log('保管室已满，本次自动执行不再尝试存放。')
        if total>=max_cards or not full:break
    require(total>0,'没有可处理的指定星级种火或保管室已满，已暂停。')
    dev.log(f'本次共处理 {total} 张种火，已核对原关卡，继续未结算局。')
