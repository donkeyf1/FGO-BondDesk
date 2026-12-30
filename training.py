"""满仓时优先按指定顺序使用种火。强化与梦火授权互相独立。"""
from pathlib import Path
import json,re,time
import cv2
import device,lantern as l,embers as e
from device import require

def targets(raw):
    if raw is None or raw==[]:return []
    require(type(raw)==list and 1<=len(raw)<=20,'请选择 1 至 20 位强化目标。')
    js=(Path(__file__).parent/'web/catalog.js').read_text('utf8')
    data=json.loads(js.split('=',1)[1].strip().rstrip(';'))
    names={p['id']:p['name'] for p in data['servants']}
    out=[]
    for row in raw:
        require(type(row)==dict and type(row.get('id'))==int and row['id'] in names and
                type(row.get('level'))==int and 2<=row['level']<=120 and
                all(t['id']!=row['id'] for t in out),'请核对强化名单、重复项和目标等级。')
        out.append(dict(id=row['id'],name=names[row['id']],level=row['level']))
    return out

def hit(a,key):
    k='train'+key
    xy=e.T[k+'XY']
    return e.score(a,*xy,e.T[k],32 if key=='Menu' else 3)>.90 or e.header(a,*xy,k)

def picker(a):return hit(a,'Title') and hit(a,'Pick')
def home(a):return hit(a,'Title') and hit(a,'Empty')
def chosen(a):return hit(a,'Title') and hit(a,'Back') and not hit(a,'Ask')
def popup(a):return all(hit(a,k) for k in ('Ask','Prompt','Accept','Cancel'))

def find(a,sid):
    if not picker(a) or e.grid(a)!=7:return
    hits=[]
    for chip,_ in device.faces(str(sid)):
        mat=cv2.matchTemplate(a[178:712,65:998],chip,cv2.TM_CCOEFF_NORMED)
        for col in range(7):
            x=95+133*col-65
            _,s,_,(u,v)=cv2.minMaxLoc(mat[:,x-6:x+7])
            if s>=.73 and 205<=v+202<662:hits.append((v+202,x+u+102,s))
    if hits:
        y,x,_=min(hits)
        return x,y

def choose(dev,t):
    # 扫描玩家现有排序，先回顶。只选择小图且完整可见的头像。
    old=e.layout(dev,picker,lantern_list=True)
    for top in (True,False):
        prev=None
        for _ in range(52):
            a=e.wait(dev,picker,'强化目标列表')
            p=find(a,t['id'])
            if p:
                e.click(dev,lambda b:find(b,t['id'])==p,*p,'强化目标头像')
                return True
            view=a[192:645,80:984]
            if prev is not None and cv2.absdiff(prev,view).mean()<3:break
            prev=view.copy()
            dev.guard()
            require(not dev.cancelled(),'已请求暂停。')
            y,z=(250,607) if top else (607,250)
            dev.run('shell','input','swipe',578,y,578,z,515)
            time.sleep(1.05)
    if old!=7:e.layout(dev,picker,old,lantern_list=True)
    return False

def material(a,i):
    x=round(433+87.5*(i%10))
    y=235+97*(i//10)
    if e.score(a,x-19,y-19,e.T['trainAdd'],4)>.86:return 0
    rank=e.portrait(a,x,y,True)
    if rank not in (4,5) or e.score(a,x-41,y+34,e.T['trainGold'],4)<.79:return -1
    five=e.score(a,x-7,y+21,e.T['trainFive'],4)
    four=max(e.score(a,x,y+23,e.T[k],5) for k in ('tinyFour','tinyFourExp'))
    if rank==5 and five>.73 and five>four+.1:return 5
    if rank==4 and four>.72 and four>five+.1:return 4
    return -1

def materials(a):
    if not chosen(a) or not hit(a,'On'):return []
    ranks=[material(a,i) for i in range(20)]
    used=[r for r in ranks if r]
    return used if -1 not in used and ranks[:len(used)]==used else []

def same(a,b):
    return chosen(b) and all(cv2.absdiff(a[y:z,x:w],b[y:z,x:w]).mean()<5 for x,y,w,z in
        [(28,150,340,578),(389,185,1265,381),(446,455,582,496),(788,628,876,664)])

def plan(a,t,stars,remaining):
    cards=materials(a)
    if not cards or not set(cards)<=set(stars) or len(cards)>remaining:return
    data=l.read(a,[[70,619,320,649],[120,619,276,647],[440,449,587,501],[888,440,1042,499],[761,621,887,666]])
    if not l.verified_name(t,data[:2]):return
    def level(item):
        s,c=item
        match=re.fullmatch(r'(\d{1,3})/(\d{1,3})',s.replace(' ',''))
        if match and c>=.65:return tuple(map(int,match.groups()))
        return 0,0
    before,cap=level(data[2])
    after,limit=level(data[3])
    cost=data[4][0].replace(',','')
    if (0<before<after<=cap==limit<=120 and after<=t['level'] and cost.isdecimal()
            and int(cost)>0 and data[4][1]>.9):
        return cards,before,after,int(cost)

def receipt(a,b,n):
    if not popup(b) or not 1<=n<=20:return False
    # 确认页每行至多十个。匹配卡面中心及下沿，再检查是否有额外素材。
    sample=b[164:371,184:1095]
    gray=cv2.cvtColor(sample,cv2.COLOR_BGR2GRAY)
    mask=gray.copy();mask.fill(255)
    for i in range(n):
        x=round(433+87.5*(i%10))
        y=235+97*(i//10)
        chip=a[y-34:y+34,x-34:x+34]
        cols=min(10,n)  # 双行清单的第二行也从第一列开始。
        cx=round(640+89.5*((i%10)-(cols-1)/2))
        cy=263 if n<=10 else 222+94*(i//10)
        if e.score(b,cx-34,cy-34,chip,7)<.83:return False
        mask[max(0,cy-164-50):cy-164+50,max(0,cx-184-48):cx-184+48]=0
    # 额外的卡片在清单留白区造成明显纹理。
    return cv2.countNonZero(cv2.bitwise_and(cv2.Canny(gray,90,160),mask))<400

def leave(dev):
    a=e.wait(dev,lambda b:home(b) or picker(b) or chosen(b) or hit(b,'Menu'),'强化页面返回')
    if picker(a):
        e.click(dev,picker,87,42,'关闭目标列表')
        a=e.wait(dev,lambda b:home(b) or chosen(b) or hit(b,'Menu'),'强化入口')
    if not hit(a,'Menu'):e.click(dev,lambda b:home(b) or chosen(b),80,42,'返回强化菜单')
    e.click(dev,lambda b:hit(b,'Menu') and l.ispage(b,'strength','back'),87,42,'返回关卡列表')

def remember_level(dev,t,reading):
    level,confidence=reading
    m=re.fullmatch(r'(\d{1,3})/(\d{1,3})',level.replace(' ',''))
    if not m or confidence<.85:return False
    current,cap=map(int,m.groups())
    if not 0<current<=cap<=120 or current<min(cap,t['level']):return False
    e.completed_targets(dev).add((t['id'],t['level']))
    reason='目标等级' if current>=t['level'] else '当前等级上限'
    dev.log(f"{t['name']} 已达到{reason} Lv.{current}，本次自动执行不再尝试强化。")
    return True


def dismiss_result(dev,c):
    # 强化结果无按钮，底部提示会闪烁。用静止的结果栏复核，避免点到切换后的页面。
    if popup(c) or chosen(c):return False
    (hint,score),(title,conf)=l.read(c,[[486,635,802,709],[432,415,537,453]])
    hint=hint.replace(' ','')
    if title.replace(' ','')=='强化结果' and conf>.88 and hint in ('请点击游戏界面','请点击游戏画面') and score>.85:
        region=(slice(416,530),slice(410,1060))
    elif hint in ('关闭','下一步','确定') and score>.94:
        region=(slice(629,705),slice(515,767))
    else:return False
    dev.guard()
    now=dev.snap()[1]
    if dev.cancelled() or popup(now) or chosen(now) or cv2.absdiff(c[region],now[region]).mean()>=4:return False
    dev.run('shell','input','tap',642,663)
    dev.log('已点击强化结果页，等待核对强化后的等级。')
    return True


def one(dev,t,stars,remaining,*,preview_only):
    e.click(dev,lambda a:l.ispage(a,'main'),1188,651,'关卡菜单')
    e.click(dev,lambda a:l.ispage(a,'menu','menuClose'),472,600,'强化菜单')
    for _ in range(6):
        menu=e.wait(dev,lambda b:l.ispage(b,'strength','back'),'强化菜单')
        if hit(menu,'Menu'):break
        dev.guard()
        dev.run('shell','input','swipe',824,163,824,589,410)
        time.sleep(.9)
    e.click(dev,lambda a:l.ispage(a,'strength','back') and hit(a,'Menu'),999,152,'从者强化')
    a=e.wait(dev,lambda b:home(b) or chosen(b),'从者强化首页')
    if chosen(a):e.click(dev,chosen,246,42,'重新选择从者')
    else:e.click(dev,home,201,405,'选择强化目标')
    if not choose(dev,t):
        dev.log('未找到指定强化目标，跳过。')
        leave(dev)
        return 0
    a=e.wait(dev,chosen,'强化目标')
    time.sleep(.55)
    a=dev.snap()[1]
    spec=plan(a,t,stars,remaining)
    if not spec:
        finished=False
        if not preview_only and chosen(a):
            data=l.read(a,[[70,619,320,649],[120,619,276,647],[440,449,587,501]])
            finished=l.verified_name(t,data[:2]) and remember_level(dev,t,data[2])
        if not finished:
            dev.log('当前等级、推荐种火或预计等级不符合设置，本次跳过 '+t['name']+'，下次满仓重试。')
        leave(dev)
        return 0
    cards,start,end,cost=spec
    dev.log(f"{t['name']} Lv.{start} → {end}，推荐 {len(cards)} 张，{cost:,} QP。")
    e.click(dev,lambda b:same(a,b) and materials(b)==cards,1136,669,'强化预览')
    b=e.wait(dev,popup,'从者强化确认')
    amount,conf=l.read(b,[[678,374,834,424]])[0]
    valid=receipt(a,b,len(cards)) and conf>.9 and amount.replace(',','')==str(cost)
    if not valid:
        import diagnostics
        diagnostics.detail('training',expected=len(cards),score=conf,matched=receipt(a,b,len(cards)),ocr=amount.replace(',','')==str(cost))
        diagnostics.incident('强化推荐素材',a)
        diagnostics.incident('强化清单未通过，取消本次强化',b)
    if preview_only or not valid:
        dev.log('强化仅预览，已取消。' if valid else '强化清单未通过，取消本次强化。')
        e.click(dev,popup,438,590,'取消强化')
        leave(dev)
        return 0
    # 出现扣费确认后不重发，结果不明确也不再变还同一批。
    e.click(dev,lambda c:receipt(a,c,len(cards)) and cv2.absdiff(b[367:455,401:849],c[367:455,401:849]).mean()<3,
            841,588,'本次从者强化决定',2)
    until=time.monotonic()+65
    while time.monotonic()<until:
        require(not dev.cancelled(),'已请求暂停。')
        c=dev.snap()[1]
        if chosen(c):
            level,score=l.read(c,[[440,449,587,501]])[0]
            m=re.fullmatch(r'(\d+)/\d+',level.replace(' ',''))
            if m and score>=.65 and int(m[1])>=end:
                dev.log(f"{t['name']} 已强化至 Lv.{m[1]}。")
                remember_level(dev,t,(level,score))
                leave(dev)
                return len(cards)
        else:dismiss_result(dev,c)
        time.sleep(1)
    raise RuntimeError('已提交强化，尚未核实新等级，请先查看结果。')
