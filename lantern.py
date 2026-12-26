"""逐个核验羁绊上限开放。点击决定之前落盘。无法确定结果的消费绝不重发。"""
import functools,json,re,subprocess,time
from pathlib import Path
import cv2
import numpy as np
import cevision, navigation, device
from device import require
import local_data as pd

HERE=Path(__file__).resolve().parent
BASE=cevision.MAA
CONTROLS={}
with np.load(HERE/'lantern.npz',allow_pickle=False) as z:
    for key in z.files:
        name,x,y=key.split('_')
        CONTROLS[name]=(int(x),int(y),z[key])

def read(a,boxes,*,details=False):
    cmd=[BASE/'python/python.exe','-B','-X','utf8',HERE/'bond_ocr.py',BASE/'resource/base/model/OCR',json.dumps(boxes)]
    if details:cmd.append('--details')
    try:
        return json.loads(subprocess.check_output(cmd,input=cv2.imencode('.png',a)[1].tobytes(),
            timeout=22,stderr=subprocess.PIPE,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)))
    except Exception:
        raise RuntimeError('MaaFgo 本机文字识别不可用，未继续操作。') from None

def grade(a,name):
    x,y,t=CONTROLS[name]
    h,w=t.shape[:2]
    area=(x-7,y-7,x+w+7,y+h+7)
    score=navigation.search(a,area,t)[0]
    # 「开放」文字会周期性放大。只在原按钮区域内匹配动画，不放宽阈值。
    if name=='open' and score<=.88:
        for scale in (1.07,.94):
            variant=cv2.resize(t,None,fx=scale,fy=scale)
            score=max(score,navigation.search(a,area,variant)[0])
            if score>.88:break
    return score

def ispage(a,*keys):
    return all(grade(a,n)>.88 for n in keys)

def entry(a):
    t=CONTROLS['entry'][2]
    v,x,y=navigation.search(a,(810,98,1207,614),t)
    if v<.89:return
    c=navigation.search(a,(684,y-24,814,y+80),CONTROLS['flame'][2])[0]
    if c>.87:return 980,y+27

def face_templates(sid):
    p=str(sid)[:-2]
    folder=BASE/'resource/base/image/servant_face'
    for f in folder.glob('f_'+p+'*.png'):
        if re.fullmatch('f_'+p+r'\d{3}d?\.png',f.name):
            yield cv2.resize(navigation.image(f),(112,112))[25:92,16:97]

def target(a,sid):
    require(ispage(a,'title','list','list2'),'需要牵绊等级上限开放的从者列表。')
    chips=list(face_templates(sid))
    require(chips,'本机图库缺少目标从者。')
    mask=np.full((67,81),255,np.uint8)
    mask[24:48]=0
    hits=set()
    eligible=CONTROLS['eligible'][2]
    for row in range(4):
        y0=193+142*row
        if y0+100>713:break
        for col in range(7):
            x0=77+133*col
            roi=a[y0+15:y0+102,x0+6:x0+107]
            score=max(float(cv2.matchTemplate(roi,chip,cv2.TM_CCOEFF_NORMED,mask=mask).max()) for chip in chips)
            if score<.89:continue
            v,_,_=navigation.search(a,(x0+6,y0+39,x0+107,y0+83),eligible)
            if v>.70:hits.add((x0+56,y0+60))
    require(hits,'可开放列表没有匹配的目标。请检查可开放状态、七列视图、筛选及排序。')
    return min(hits,key=lambda xy:(xy[1],xy[0]))

PAGE_WAIT=45

def wait(dev,test,seconds=PAGE_WAIT,*,label='梦火页面'):
    stop=time.monotonic()+seconds
    while True:
        raw,a,_=dev.snap()
        if test(a):return a
        if time.monotonic()>=stop:
            hits=[k for k in ('main','menu','strength','title','list','list2','empty','open','popup','success','back')
                  if grade(a,k)>.88]
            dev.log(f'梦火等待超时 · {label} · {seconds} 秒，识别标记 '+('、'.join(hits) or '无'))
            if hits:
                import diagnostics
                diagnostics.recognition(a,'lantern','梦火超时')
            raise RuntimeError(f'等待{label}超过 {seconds} 秒，已暂停，未重复点击。')
        time.sleep(.38)

def press(dev,test,xy,seconds=PAGE_WAIT):
    deadline=time.monotonic()+seconds
    while True:
        wait(dev,test,max(0,deadline-time.monotonic()))
        dev.guard()
        _,b,_=dev.snap()
        if test(b):break
        require(time.monotonic()<deadline,'梦火页面持续变化，未点击。')
        time.sleep(.3)
    require(not dev.cancelled(),'已暂停。')
    dev.run('shell','input','tap',*xy)
    time.sleep(.8)

def qp(t):
    value,score=t
    require(score>=.89 and re.fullmatch(r'\d{1,3}(?:,\d{3})+|\d+',value),'量子数字识别不清。')
    return int(value.replace(',',''))

def levels(values,level):
    require([x[0].replace(' ','') for x in values]==[f'{level-1}/{level-1}',f'{level-1}/{level}']
            and min(x[1] for x in values)>.80,'开放前后的等级与计划不一致，停止。')

# The display name in the CN client may differ from the catalog.
# Only accept an alternate full name for its exact catalog identity.
CN_DISPLAY_NAMES={('600500','开膛手杰克'):'雾都弃子'}

def normal_name(value):
    return re.sub(r'[\s·・\[\]【】〔〕（）()]','',value)

def verified_name(feed,values):
    name=feed['name']
    alias=CN_DISPLAY_NAMES.get((str(feed.get('id')),name))
    if any(normal_name(v)==normal_name(name) and c>=.88 for v,c in values):return True
    return bool(alias and len(values)>=2 and all(v.strip()==alias and c>=.88 for v,c in values))

def check_name(a,feed,values):
    """仅在两个读数均为目标全名但分数不足时，避开职阶文字和卡框重新核对。"""
    if verified_name(feed,values):return
    name=feed['name']
    alias=CN_DISPLAY_NAMES.get((str(feed.get('id')),name))
    target=normal_name(name)
    regular=bool(target) and all(normal_name(v)==target for v,_ in values)
    alternate=bool(alias) and all(v.strip()==alias for v,_ in values)
    require(len(values)==2 and (regular or alternate),
            f'未能核对{name}的完整姓名，已在点击「开放」前暂停。')
    # 同一帧，不反复抽样取最大值。两种新取景都要独立通过原置信度门槛。
    width=min(146,max(46,len(alias if alternate else name)*9+9))
    retry=read(a,[[196-width,621,196+width,645],[192-width,620,200+width,644]])
    require(len(retry)==2 and all(c>=.88 and
            (v.strip()==alias if alternate else normal_name(v)==target) for v,c in retry),
            f'{name}的姓名识别置信度不足，已在点击「开放」前暂停。')

def inspect(a,feed):
    require(ispage(a,'title','select','open','cost'),'未识别完整的梦火开放界面。')
    size=min(164,max(48,len(feed['name'])*9+16))
    alias=CN_DISPLAY_NAMES.get((str(feed.get('id')),feed['name']))
    extra=min(151,len(alias)*9+13) if alias else 151
    values=read(a,[[196-size,620,196+size,646],[196-extra,618,196+extra,647],
                   [437,234,565,296],[892,234,1018,296],[741,628,881,668],
                   [510,534,552,566],[487,562,550,592],[695,672,890,711]])
    check_name(a,feed,values[:2])
    levels(values[2:4],feed['level'])
    price,owned=qp(values[4]),qp(values[7])
    require(values[5][0]=='1' and values[5][1]>.93 and values[6][0].isdigit() and values[6][1]>.90
            and int(values[6][0])>0,'未能确认只使用一枚梦火或库存不足。')
    require(0<price<=owned,'量子余额不足或费用异常，未使用梦火。')
    if feed['level']==11: require(price==10000000,'开放至 Lv.11 的费用异常。')
    return price,owned

def same(a,b,rects):
    for l,t,r,u in rects:
        delta=cv2.absdiff(a[t:u,l:r],b[t:u,l:r])
        if delta.mean()>6 or (delta.max(axis=2)>50).mean()>.025:return False
    return True

def popup(a,b,price,owned):
    require(ispage(b,'popup','question','decide','cancel') and same(a,b,[(33,153,168,533)]),
            '二次确认框或从者立绘不匹配。')
    require(list(map(qp,read(b,[[667,290,874,349],[628,345,880,399]])))==[price,owned],
            '二次确认时费用或持有量已变化。')

def completed(a,level):
    require(ispage(a,'success','arrows'),'未识别到成功页。')
    # 11/11 的笔画很窄，原框可能给出正确内容但低分。只在成功页另取两个框核对。
    original=read(a,[[675,345,796,410],[675,520,796,585]])
    if len(original)==2 and min(q for _,q in original)>.80:
        levels(original,level)
        return
    expected=(f'{level-1}/{level-1}',f'{level-1}/{level}')
    require(len(original)==2 and all(q<=.80 or v.replace(' ','')==wanted
            for (v,q),wanted in zip(original,expected)),'成功页等级与本次开放不一致。')
    more=read(a,[[669,350,801,403],[669,525,801,578],[665,350,804,405],[665,525,804,580]])
    levels(more[:2],level)
    levels(more[2:],level)

def _people(a):
    import embers
    return ispage(a,'title','list','list2') and embers.grid(a)==7


def _prepare_people(dev):
    import embers
    embers.layout(dev,lambda a:ispage(a,'title','list','list2'),lantern_list=True)
    return wait(dev,_people,label='七列可开放从者列表')


def spend(dev,f,profile,plan):
    sid,level,at=f['id'],f['level'],f['afterRun']
    require(not pd.feed_record(profile,sid,level),'该从者本等级已开放或曾发送过请求。')
    menu=lambda a:ispage(a,'title','empty','back')
    people=_people
    press(dev,menu,(180,403))
    a=_prepare_people(dev)
    point=target(a,sid)
    press(dev,lambda a:people(a) and target(a,sid)==point,point)
    page=lambda a:ispage(a,'title','select','open','cost')
    chosen=wait(dev,page,label='开放详情')
    price,owned=inspect(chosen,f)
    dev.log(f"已核对{f['name']}，准备开放至 Lv.{level}，预计消耗 1 个梦火、{price:,} 量子。")
    press(dev,lambda a:page(a) and same(chosen,a,[(32,155,329,552),(138,619,280,646),(389,223,1061,306),
                (390,424,555,607),(528,623,892,708)]),(1140,667))
    prompt=lambda a:ispage(a,'popup','question','decide','cancel')
    b=wait(dev,prompt,label='梦火确认框')
    popup(chosen,b,price,owned)
    dev.guard()
    _,check,_=dev.snap()
    require(prompt(check) and same(b,check,[(32,155,168,545),(304,158,949,619)]),'确认框发生变化。')
    require(not dev.cancelled(),'已暂停。')
    pd.record(profile,sid,level,'sending',plan,at)
    dev.run('shell','input','tap',841,590)
    finish_spend(dev,f,profile,plan,price,owned)
    return price

def finish_spend(dev,f,profile,plan,price,owned):
    # 这里只核实已提交的消费，绝不点击「开放」或「决定」。
    sid,level,at=f['id'],f['level'],f['afterRun']
    receipt=pd.feed_record(profile,sid,level)
    require(receipt.get('state')=='sending' and receipt.get('plan')==plan
            and receipt.get('afterRun')==at,'梦火回执与本次提交不符。')
    menu=lambda a:ispage(a,'title','empty','back')
    result=lambda a:ispage(a,'success','arrows')
    success=wait(dev,result,65,label='开放成功页')
    completed(success,level)
    press(dev,result,(639,661))
    end=wait(dev,menu)
    require(qp(read(end,[[695,672,890,711]])[0])==owned-price,'量子扣减未能复核，请核对梦火实际使用结果。')
    pd.record(profile,sid,level,'done',plan,at)
    dev.log(f"{f['name']} 已开放 Lv.{level}，成功页和量子扣减均已核验。")

def route(dev):
    press(dev,lambda a:ispage(a,'main'),(1188,651))
    press(dev,lambda a:ispage(a,'menu','menuClose'),(472,600))
    page=lambda a:ispage(a,'strength','back')
    a=wait(dev,page,label='强化菜单')
    for _ in range(5):
        if entry(a):break
        dev.guard()
        _,check,_=dev.snap()
        require(page(check),'强化菜单变化。')
        dev.run('shell','input','swipe',840,591,840,146,520)
        time.sleep(1.3)
        a=wait(dev,page)
    point=entry(a)
    require(point,'强化菜单未发现牵绊等级上限开放。')
    press(dev,lambda b:page(b) and entry(b)==point,point)

def to_list(dev,bundle,step,cfg,initial):
    if initial:
        _,a,page=dev.snap()
        if navigation.assist_page(a):
            press(dev,lambda b:navigation.assist_page(b) and ispage(b,'prev'),(86,42),PAGE_WAIT)
            wait(dev,lambda b:ispage(b,'main') and navigation.last_quest(b,bundle['quest']),PAGE_WAIT)
            return
        if page=='confirm':
            press(dev,lambda b:device.classify(b)=='confirm' and ispage(b,'prev'),(85,41))
            press(dev,lambda b:navigation.assist_page(b) and ispage(b,'prev'),(86,42),PAGE_WAIT)
            wait(dev,lambda b:ispage(b,'main') and navigation.last_quest(b,bundle['quest']),PAGE_WAIT)
            return
        if ispage(a,'main') and navigation.last_quest(a,bundle['quest']):return
    navigation.back_to_team(dev,bundle['quest'],step,cfg,stop_at_list=True)

def capped_level(a,member,level):
    """只读取已选中的从者及当前上限，不检查材料，也不触碰开放按钮。"""
    require(ispage(a,'title','select','open','cost'),'未识别牵绊详情页。')
    require(10<=level<15,'不能从开放列表核实这个目标等级。')
    size=min(164,max(48,len(member['name'])*9+16))
    values=read(a,[[196-size,620,196+size,646],[45,618,347,647],
                   [437,234,565,296],[892,234,1018,296]])
    check_name(a,member,values[:2])
    levels(values[2:4],level+1)


def check_caps(dev,quest,step,goals):
    """BBC 停在牵绊奖励或经验页、漏掉 MAX 时，通过可开放名单复核。此路径没有消费操作。"""
    members=[s for s in step['slots'] if s.get('id') and int(s['id']) in goals]
    require(goals and len(members)==len(goals) and all(10<=lv<15 for lv in goals.values()),
            '未捕获全部目标的满绊标记，无法从可开放名单核实，请核对结算。')
    def on_map(a):
        return ispage(a,'main') and navigation.last_quest(a,quest)
    def verify_map():
        a=wait(dev,on_map,label='原关卡列表')
        navigation.checked_card(dev,quest,a,on_map(a),main=lambda b:ispage(b,'main'))
    verify_map()
    route(dev)
    menu=lambda a:ispage(a,'title','empty','back')
    people=_people
    page=lambda a:ispage(a,'title','select','open','cost')
    press(dev,menu,(180,403))
    for index,member in enumerate(members):
        if index:press(dev,page,(245,41))
        a=_prepare_people(dev)
        sid=int(member['id'])
        point=target(a,sid)
        press(dev,lambda b:people(b) and target(b,sid)==point,point)
        chosen=wait(dev,page,label='牵绊详情')
        capped_level(chosen,member,goals[sid])
        dev.log(f"{member['name']} 已在游戏中核实 {goals[sid]}/{goals[sid]}，未使用梦火。")
    press(dev,page,(88,41))
    press(dev,lambda a:ispage(a,'strength','back'),(88,41))
    verify_map()


def handle(dev,bundle,events,session):
    """强化前后都用同一套回关核验，避免把转场画面当作关卡变化。"""
    profile=session['profile']
    pending=[]
    for f in events:
        require(f.get('level') in range(11,16),'旧版梦火计划未指定等级，请重新规划。')
        prior=pd.feed_record(profile,f['id'],f['level'])
        if prior.get('state')=='done':
            dev.log(f"{f['name']} Lv.{f['level']} 已核实开放，略过。")
            continue
        require(not prior,'上一次梦火结果待核实，禁止再次使用。')
        pending.append(f)
    require(len(pending)<=session['remain'],'已达本次梦火数量上限。')
    if not pending:return
    def location(a):
        return ispage(a,'main') and navigation.last_quest(a,bundle['quest'])
    def verify_list(seconds):
        a=wait(dev,location,seconds,label='原关卡列表')
        navigation.checked_card(dev,bundle['quest'],a,location(a),main=lambda b:ispage(b,'main'))
    verify_list(PAGE_WAIT)
    route(dev)
    for f in pending:
        spend(dev,f,profile,session['plan'])
        session['remain']-=1
    press(dev,lambda a:ispage(a,'title','empty','back'),(89,40))
    press(dev,lambda a:ispage(a,'strength','back'),(88,41))
    verify_list(PAGE_WAIT)
    dev.log('梦火处理完成，已核对原关卡。')

