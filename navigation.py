"""国服上次执行、助战、战利品页面的定向交互。不会点击连续出击。"""
import time, functools, json
import numpy as np
import cv2
import frameio
import apguard
import cevision as ce
import resultvision as rv
from device import ROOT, require
from runner import targets, MLB

CN=ce.MAA/'resource/cn/image'
BASE=ce.MAA/'resource/base/image'
with np.load(ROOT/'nav.npz',allow_pickle=False) as data:
    REF={n:data[n] for n in data.files}

@functools.lru_cache(maxsize=250)
def image(path):
    return frameio.template(path)

def search(a,rect,t):
    l,u,r,b=rect
    l,u,r,b=max(0,l),max(0,u),min(1280,r),min(720,b)
    if b-u<t.shape[0] or r-l<t.shape[1]:return 0,0,0
    s=cv2.matchTemplate(a[u:b,l:r],t,cv2.TM_CCOEFF_NORMED)
    _,v,_,(x,y)=cv2.minMaxLoc(s)
    return v,l+x,u+y

def assist_page(a):
    return search(a,(990,0,1280,87),image(CN/'助战选择界面标记.png'))[0]>.92

class MultipleMarkers(RuntimeError):
    pass


def last_quest(a,quest):
    tpl=image(CN/'event/卡片上回挑战.png')
    score,x,y=search(a,(0,58,1260,661),tpl)
    if score<.87:return None
    area=a[58:661,:1260]
    m=cv2.matchTemplate(area,tpl,cv2.TM_CCOEFF_NORMED)
    m[max(0,y-58-20):y-58+22,max(0,x-32):x+34]=0
    if m.max()>=.83:raise MultipleMarkers('出现多个上次执行标记，未选择关卡。')
    require(x<=770 and y<=594,'上次执行的关卡卡片未完整显示。')
    return (x+254,y+43)

def last_map(a):
    """仅匹配活动地图上唯一的上次标记，后续仍须独立识别关卡卡片。"""
    t=image(CN/'event/地图上次挑战标记.png')
    mask=cv2.bitwise_not(cv2.inRange(t,(0,245,0),(8,255,8)))
    if cv2.countNonZero(mask)<220:return None
    roi=a[90:606,130:1190]
    scores=cv2.matchTemplate(roi,t,cv2.TM_CCOEFF_NORMED,mask=mask)
    scores[~np.isfinite(scores)]=-1
    _,v,_,(x,y)=cv2.minMaxLoc(scores)
    if v<.91:return None
    h,w=t.shape[:2]
    if max(cv2.mean(cv2.absdiff(roi[y:y+h,x:x+w],t),mask=mask)[:3])>28:return None
    scores[max(0,y-h):y+h,max(0,x-w):x+w]=-1
    require(scores.max()<.82,'地图上有不止一个疑似上次挑战标记。')
    point=(130+x+w//2-100,90+y+h//2-19)
    if 106<point[0]<1070 and 110<point[1]<565:return point
    return None

@functools.lru_cache(None)
def faces(sid):
    j=json.loads((ce.MAA/'agent/custom/servant_list.json').read_text(encoding='utf-8-sig'))
    entity=next((s for s in j['servants'] if str(s['id'])==str(sid)),None)
    require(entity and entity.get('images'),'没有该助战从者的头像素材。')
    return [image(BASE/'servant_face'/f)[41:102,50:133] for f in entity['images']
            if (BASE/'servant_face'/f).exists()]

def support_request(step,cfg):
    slots,locked,s=targets(step,cfg)
    if step.get('_own_only') is True:
        # 跨段重新进入助战页时由 BBC 配置指定要选的人，不用规划器的礼装过滤。
        from runner import _names
        return _names(ce.MAA).get(cfg.get(f'servant_{s-1}_name')),['','']
    sid=locked[s-1]
    cards=[slots[s-1][k].removesuffix(MLB) for k in ('ce','grand')]
    for name in cards:
        if name:require((BASE/'lizhuang/满破'/(name+'.png')).is_file(),f'缺少助战礼装模板「{name}」。')
    return sid,cards

def candidates(a,sid):
    points=[]
    for tpl in faces(sid):
        m=cv2.matchTemplate(a[171:716,63:201],tpl,cv2.TM_CCOEFF_NORMED)
        for _ in range(4):
            _,v,_,(x,y)=cv2.minMaxLoc(m)
            if v<.82:break
            m[max(y-72,0):y+73,:]=0
            x,y=x+13,y+130
            if x<42 or x>65 or y<162 or y>553:continue
            if not any(abs(hit[2]-y)<15 for hit in points):points.append((v,x,y))
    return sorted(points,key=lambda h:h[2])

def find_support(a,step,cfg,log=lambda t:None):
    require(assist_page(a),'不在助战列表。')
    sid,cards=support_request(step,cfg)
    for v,x,y in candidates(a,sid):
        ok=True
        grades=[]
        for i,name in enumerate(cards):
            if not name:continue
            tx,ty=(x+170,y+(29 if i==0 else 122)) if cards[1] else (x,y+128)
            tpl=image(BASE/'lizhuang/满破'/(name+'.png'))
            score,bx,by=search(a,(tx-8,ty-9,tx+167,ty+55),tpl)
            star=0
            if score>.78:
                profile=np.float32([[24,224,224],[40,248,247],[75,255,253],[117,255,253],
                  [163,255,255],[170,255,255],[148,222,222],[123,185,185],[127,189,184],[163,227,170],[197,219,158],[209,210,153]])
                err=min(abs(a[by+v:by+v+12,bx+u].astype(np.float32)-profile).mean()
                        for u in range(137,143) for v in range(24,30))
                star=max(0,1-err/100)
            grades.append((round(float(score),2),round(float(star),2)))
            if score<.80 or star<.83:ok=False
        skills=[search(a,(x+off-4,y+140,x+off+27,y+169),REF['skill'])[0] for off in (780,826,872)]
        friend=search(a,(x+1056,y+100,x+1143,y+180),REF['ally'])[0]
        required=cfg.get('skillsLevel') or []
        if cfg.get('onlyFriendAssist') and friend<.82:ok=False
        if any(int(n or 0)>0 and skills[i]<.68 for i,n in enumerate(required[:3])):ok=False
        log(f'助战 {sid}，第 {y} 行，卡面 {v:.2f}，礼装 {grades}，技能 {[round(k,2) for k in skills]}')
        if ok:return (x+480,y+100)
    return None

def select_support(dev,step,cfg):
    import bridge,runner
    with bridge.temporary_team(dev,cfg,runner.sync_names(step,cfg)) as bound:
        return _select_support(dev,step,bound)


def _check_capacity(a):
    import overflow
    if overflow.detect(a):raise overflow.Full(0)


def _select_support(dev,step,cfg):
    """BBC owns support selection only. A completed request is not proof of the next screen."""
    import bridge
    bridge.assist_ready()
    require(dev.guard()==cfg and assist_page(dev.snap()[1]),'未确认助战选择页或 BBC 配置已改变。')
    dev.log('BBC 正在按第一标签页选助战，尚未发送出击指令。')
    require(not dev.cancelled(),'已请求暂停。')
    done=False
    deadline=None
    screen_retries=0
    try:
        dev.bbc_active=True
        bridge._request('bond_assist_select')
        while deadline is None or time.monotonic()<deadline:
            require(not dev.cancelled(),'已请求暂停。')
            st=bridge._request('bond_assist_status')
            state=st.get('state')
            if state=='working':
                time.sleep(.3)
                continue
            if not bridge.state()['device_running']:dev.bbc_active=False
            # 仅在 BBC 还没开始切职阶或选人时重试。名单加载时刷新按钮可能稍晚出现。
            if state=='failed':
                import diagnostics
                phase=str(st.get('detail','')).split(' / ')[0]
                diagnostics.detail('support',retry=screen_retries,working=dev.bbc_active,
                                   step={'prepare':1,'screen':2,'class':3,'support':4,'stop':5}.get(phase,0))
            if (state=='failed' and st.get('detail')=='screen / RuntimeError'
                    and not dev.bbc_active and not done and screen_retries<3):
                screen_retries+=1
                dev.log(f'助战列表暂未就绪，等待加载后重试（{screen_retries}/3）。')
                time.sleep(1.5*screen_retries)
                require(not dev.cancelled(),'已请求暂停。')
                require(dev.guard()==cfg and assist_page(dev.snap()[1]),'助战列表或 BBC 配置已改变，未重试。')
                require(not dev.cancelled(),'已请求暂停。')
                dev.bbc_active=True
                bridge._request('bond_assist_select')
                continue
            require(state in ('working','done'),'BBC 选择助战未完成，请检查配置和列表。'+str(st.get('detail',''))[:70])
            _,a,page=dev.peek()
            _check_capacity(a)
            screen=rv.detect_frame(a)
            require(screen['kind']!='support_lost','该支援角色不存在，已暂停，请手动处理。')
            require(screen['kind']!='ap','选助战时出现行动力回复提示，未自动使用道具。'+apguard.STOP)
            require(screen['kind']!='friend','选助战后出现战后好友申请，无法核实本局进度，请核对后继续。')
            require(screen['kind'] not in ('battle','defeat','disconnect','repeat'),'助战选择期间画面异常，已暂停。')
            if state=='done':
                if not done:deadline=time.monotonic()+90
                done=True
                if page=='confirm':
                    require(not bridge.state()['device_running'],'BBC 尚未停止，未接管编队。')
                    dev.guard()
                    frame=dev.snap()
                    require(frame[2]=='confirm','队伍确认页已变化，停止。')
                    dev.log('BBC 已选完助战并停止，手帐接管队伍和礼装。')
                    return frame
            time.sleep(.24)
        raise RuntimeError('BBC 选择助战后未能确认队伍页，已暂停。')
    finally:
        if not done and dev.cancelled() and getattr(dev,'bbc_active',False) is True:
            bridge._request('bond_assist_stop')
            for _ in range(24):
                if bridge._request('bond_assist_status').get('state')!='working':break
                time.sleep(.2)
            require(not bridge.state()['device_running'],'请立即检查 BBC 是否已停止。')
            dev.bbc_active=False


def award_prompt(a):
    return (search(a,(518,160,774,233),REF['masterXp'])[0]>.90 and
            search(a,(508,610,770,685),REF['takeRewards'])[0]>.83)

def friend_action(d,add_friend):
    k=d['kind']
    if k=='friend' and d.get('close_center'):
        if d.get('already_sent'):
            return '已申请好友，结束',d['close_center']
        if add_friend:
            if not d.get('apply_center'):return None
            return '按 BBC 设置申请好友',d['apply_center']
        return '结束好友申请',d['close_center']


FRIEND_ACTIONS={'按 BBC 设置申请好友','已申请好友，结束','结束好友申请'}

def handle_friend(dev,a,add_friend,used):
    """BBC 已空闲时复核两帧，只按当前批次的选项操作一次。"""
    require(type(add_friend) is bool,'无法识别 BBC 好友申请设置。')
    action=friend_action(rv.detect_frame(a),add_friend)
    if not action:return False
    title,point=action
    if title in used:
        time.sleep(.3)
        return True
    require(not dev.cancelled(),'已请求暂停。')
    time.sleep(.35)
    dev.guard()
    _,b,page=dev.snap()
    require(not page and friend_action(rv.detect_frame(b),add_friend)==action,
            '好友申请页面发生变化，未点击。')
    if title=='按 BBC 设置申请好友':
        # 截图仅在内存内比较同一行，不保留昵称或任何玩家信息。
        require(cv2.absdiff(a[348:402,407:787],b[348:402,407:787]).mean()<4,
                '好友申请对象发生变化，未提交。')
    dev.guard()
    require(not dev.cancelled(),'已请求暂停。')
    used.add(title)
    dev.log('好友申请页 · '+title)
    dev.run('shell','input','tap',*point)
    time.sleep(1.25)
    return True


def finish_friend(dev,a):
    """只在已核实结算且 BBC 停止后收尾。停留在后续页面，不发起连续出击。"""
    add=dev.guard().get("addFriend",0)
    require(add in (0,1),"无法识别 BBC 好友申请设置。")
    used=set()
    for _ in range(10):
        if not handle_friend(dev,a,add==1,used):return
        require(not dev.cancelled(),'已请求暂停。')
        _,a,_=dev.snap()
    raise RuntimeError('好友申请界面没有关闭，未重复提交，请核对游戏画面。')


def experience_page(a):
    return (getattr(a,'shape',None)==(720,1280,3)
            and search(a,(668,173,853,231),REF['expHeading'])[0]>.91)


CE_SHOW='继续羁绊礼装展示'
CE_INFO='关闭羁绊礼装详情'

def bond_card_action(a):
    # 仅用于已结算后的回关。展示与详情都不能独立作为结算凭据。
    if getattr(a,'shape',None)!=(720,1280,3):return None
    def hit(key,x,y,score=.88):
        t=REF[key]
        h,w=t.shape[:2]
        return search(a,(x-5,y-5,x+w+5,y+h+5),t)[0]>=score
    if hit('ceTouch',505,672,.82) and hit('ceFrame',548,48) and hit('ceType',595,597,.80):
        return CE_SHOW,(640,688)
    if hit('ceBack',3,10) and hit('ceInfo',708,106) and hit('ceSkill',518,471) and hit('ceLabel',1162,62):
        return CE_INFO,(35,40)
    return None


def _action(a,quest,allow_map=False,*,add_friend=False):
    if card:=bond_card_action(a):return card
    d=rv.detect_frame(a)
    k=d['kind']
    if k in ('disconnect','defeat','support_lost','battle'):
        raise RuntimeError('换段时遇到非预期画面。'+d['evidence'])
    if k=='ap' or (k=='unknown' and search(a,(512,26,766,100),REF['recoverHeader'])[0]>.89 and
                   search(a,(934,76,1072,224),REF['recoverList'])[0]>.81):
        raise RuntimeError('回关时出现行动力回复窗口。请处理补给，返回原关卡队伍确认页后再继续。')
    if k=='victory' and d.get('bond_reward'):
        return '确认牵绊等级提升奖励',(641,641)
    if k=='victory' and d['proof'] and experience_page(a):
        return '确认已结算的经验页',(641,641)
    if k=='victory' and d['proof'] and award_prompt(a):
        return '领取已结算的报酬',(641,641)
    if k=='victory' and d['proof'] and search(a,(508,610,770,685),REF['takeRewards'])[0]>.83:
        # BBC may have stopped one screen earlier, on the bond summary itself.
        from stagegoals import bond_page
        if bond_page(a):return '确认已结算的牵绊页',(641,641)
    if k=='loot' and d['proof'] and d.get('next_center'):
        return '战利品下一步',d['next_center']
    if k=='repeat' and d['proof'] and d.get('close_center'):
        return '关闭连续出击提示',d['close_center']
    if k=='friend':return friend_action(d,add_friend)
    if k=='unknown':
        hit=last_quest(a,quest)
        if hit and 240<hit[0]<1080 and 96<hit[1]<640:
            return '上次执行的关卡',hit
        if allow_map:
            hit=last_map(a)
            if hit:return '地图上次挑战标记',hit
    return None


def checked_card(dev,quest,frame,point,*,main=None):
    """Re-detect the only last-played marker on every sample."""
    def refresh():
        time.sleep(.26)
        dev.guard()
        _,a,k=dev.snap()
        require(not k and not assist_page(a),'已离开关卡列表，未点击关卡。请核对当前页面。')
        if main is not None and not main(a):return a,None
        try:action=_action(a,quest,False)
        except MultipleMarkers:return a,None
        require(not action or action[0]=='上次执行的关卡','回关时页面已改变，未点击关卡。')
        return a,action[1] if action else None
    return dev.route.check(frame,point,refresh)

def back_to_team(dev,quest,step,cfg,*,stop_at_list=False,verified_list=False):
    """只在 BBC 已停止且上一段已结算时调用。每一步最多点击一次。"""
    dev.guard()
    targets(step,cfg)
    used={'已核对关卡列表'} if verified_list else set()
    # 回关会依次经过奖励、战利品、连续出击和地图。每个已验证的新步骤独立计时。
    deadline=time.monotonic()+150
    duplicates=0
    add_friend=cfg.get('addFriend',0)==1
    submitted=None
    reply_deadline=None
    reward_count=0
    card_steps=0
    card_retry_at=0
    list_seen=False
    while time.monotonic()<deadline:
        require(not dev.cancelled(),'已请求暂停。')
        _,a,k=dev.snap()
        popup=apguard.panel(a)
        if reply_deadline is not None:
            require(time.monotonic()<reply_deadline,'已提交补给，未能确认返回助战或队伍页，不重复点击。'+apguard.STOP)
            if popup:
                # 游戏自动确定用量。过渡期的旧确认框不再点，只有稳定返回道具列表才再选。
                stable=popup=='list' and list_seen
                list_seen=popup=='list'
                if not stable:
                    time.sleep(.5)
                    continue
            else:
                list_seen=False
        if popup:
            require(not stop_at_list and '上次执行的关卡' in used,
                    '行动力回复窗口并非来自本次点击的「上次执行」关卡，未使用道具。'+apguard.STOP)
            if popup=='header':
                time.sleep(.35)
                _,a,k=dev.snap()
                popup=apguard.panel(a)
                if not popup:continue
            started=time.monotonic()
            submitted=apguard.replenish(dev,a,previous=submitted)
            list_seen=False
            reply_deadline=time.monotonic()+20
            deadline=max(reply_deadline,deadline+time.monotonic()-started)
            continue
        _check_capacity(a)
        if k=='confirm':
            require(not stop_at_list,'梦火操作必须从指定关卡列表进入。')
            return
        if assist_page(a):
            require('上次执行的关卡' in used,'未确认从关卡列表进入，不能排除选助战后直接开战。请手动回到队伍确认页。')
            if submitted is not None:dev.log('补给后已进入原关卡助战页，继续换队。')
            dev.log('已回到该关卡的助战列表。')
            select_support(dev,step,cfg)
            return
        from_result=bool((FRIEND_ACTIONS | {'战利品下一步','关闭连续出击提示'}) & used)
        allow_map=from_result and '上次执行的关卡' not in used
        try:action=_action(a,quest,allow_map,add_friend=add_friend)
        except MultipleMarkers:
            duplicates+=1
            if duplicates>=3:raise
            time.sleep(.35)
            continue
        duplicates=0
        if action and action[0] in FRIEND_ACTIONS:
            handle_friend(dev,a,add_friend,used)
            continue
        if reply_deadline is not None and action and action[0]=='上次执行的关卡':
            # 补给后有些客户端会退回关卡列表，重新核对标记，再进入一次。
            used.discard(action[0])
            reply_deadline=None
        if action and action[0] in (CE_SHOW,CE_INFO):
            require(card_steps<10,'羁绊礼装展示重复出现，未继续点击。')
            if action[0] in used:
                if time.monotonic()<card_retry_at:
                    time.sleep(.35)
                    continue
                used.discard(action[0])
                dev.log('礼装奖励画面仍未切换，重新确认后重试。')
        if action and (action[0] not in used or (action[0]=='确认牵绊等级提升奖励' and reward_count<5)):
            title,point=action
            if title=='上次执行的关卡':
                # 关闭满仓提示后可能经黑屏直接回到列表。只读回关仍核实标记，不点击出击。
                require(stop_at_list or from_result or '已核对关卡列表' in used,
                        '缺少从本段结算进入关卡列表的记录。')
                started=time.monotonic()
                _,point=checked_card(dev,quest,a,point)
                deadline+=time.monotonic()-started
                if stop_at_list:return
            else:
                time.sleep(.35)
                dev.guard()
                _,b,k=dev.snap()
                if k or _action(b,quest,allow_map,add_friend=add_friend)!=action:
                    time.sleep(.35)
                    continue
            dev.log('换段准备  ·  '+title)
            if title=='确认牵绊等级提升奖励':
                reward_count+=1
                used.difference_update((CE_SHOW,CE_INFO))
            if title in (CE_SHOW,CE_INFO):
                card_steps+=1
                card_retry_at=time.monotonic()+4
                used.discard(CE_SHOW if title==CE_INFO else CE_INFO)
            used.add(title)
            dev.run('shell','input','tap',*point)
            deadline=time.monotonic()+150
            time.sleep(1.25)
        else:
            time.sleep(.35)
    raise RuntimeError('换段时未能确认结算、上次执行标记或队伍页。请手动回到同一关卡的队伍确认页。')
