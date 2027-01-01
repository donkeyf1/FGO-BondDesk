"""国服上次执行、助战、战利品页面的定向交互。不会点击连续出击。"""
import time, functools, json
import numpy as np
import cv2
import frameio
import admission
from theme_match import foreground_match
import questguard
import apguard
import cevision as ce
import resultvision as rv
from device import ROOT, require
import widget_events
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

def title_position(a,rect,t,minimum):
    """仅对非交互标题启用笔画复核。图标状态、按钮和关卡身份仍由原有验证负责。"""
    l,u,r,b=rect
    h,w=t.shape[:2]
    area=a[max(0,u):b,max(0,l):r]
    if area.shape[0]<h or area.shape[1]<w:return None
    score,x,y=search(a,rect,t)
    if score>minimum or foreground_match(a[y:y+h,x:x+w],t):return (x,y)
    # 底色复杂时彩色相关性峰值可能偏移，改用局部亮度差定位，再独立复核笔画。
    def strokes(img):
        gray=cv2.cvtColor(img,cv2.COLOR_BGR2GRAY)
        return cv2.subtract(gray,cv2.GaussianBlur(gray,(7,7),0))
    _,_,_,(dx,dy)=cv2.minMaxLoc(cv2.matchTemplate(strokes(area),strokes(t),cv2.TM_CCORR_NORMED))
    if foreground_match(area[dy:dy+h,dx:dx+w],t):
        return max(0,l)+dx,max(0,u)+dy

def title_hit(a,rect,t,minimum):
    return title_position(a,rect,t,minimum) is not None

def assist_page(a):
    return title_hit(a,(990,0,1280,87),image(CN/'助战选择界面标记.png'),.92)

class MultipleMarkers(RuntimeError):
    pass


def last_quest(a,quest):
    hit=_last_marker(a)
    if hit:return hit
    target=questguard.card_name(quest.get('name')) if isinstance(quest,dict) else ''
    if target:return questguard.named(questguard.scan(a,target),target)


def seek_quest(dev,a,quest):
    """在已授权的回关路径内查找。滚动后须重新取帧，禁止将旧坐标用于点击。"""
    point=last_quest(a,quest)
    if point:
        dev.quest_scroll=None
        return point
    scroll_list(dev,a,quest)


def scroll_list(dev,a,quest):
    target=questguard.card_name(quest.get('name')) if isinstance(quest,dict) else ''
    if not target or not (bar:=questguard.scrollbar(a)):return False
    cards=questguard.scan(a,target)
    if not any(valid for *_,valid in cards) or any(title==target for title,*_ in cards):return False
    if _last_marker(a):return False
    direction=questguard.direction(cards,target)
    state=vars(dev).get('quest_scroll')
    if not state or state[0]!=target:state=(target,set(),1)
    _,seen,way=state
    if not direction:
        if sum(valid for *_,valid in cards)<2:return False
        direction=-1 if bar[1]>=476 else way
    if (direction==1 and bar[1]>=476) or (direction==-1 and bar[0]<=12):return False
    key=(tuple(title for title,*_ in cards),bar[0]//8,direction)
    if key in seen or len(seen)>=10:return False
    dev.guard()
    _,fresh,page=dev.snap()
    if (page or _last_marker(fresh) or questguard.scrollbar(fresh)!=bar
            or questguard.scan(fresh,target)!=cards):return False
    require(not dev.cancelled(),'已请求暂停。')
    seen.add(key)
    dev.quest_scroll=(target,seen,direction)
    dev.log('回关 · 当前屏未见「'+target+'」，向'+('下' if direction>0 else '上')+'查找关卡。')
    start,end=(558,302) if direction>0 else (302,558)
    dev.run('shell','input','swipe',920,start,920,end,588)
    time.sleep(1)
    return True


def _last_marker(a):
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
        from lineup import roster_id
        return roster_id(_names(ce.MAA).get(cfg.get(f'servant_{s-1}_name'))),['','']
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
    import ds_recovery as ds
    try:
        with bridge.temporary_team(dev,cfg,runner.sync_names(step,cfg)) as bound:
            return _select_support(dev,step,bound)
    except ds.Lost:
        require(not getattr(dev,'recovering_assist',False) and not bridge.state()['device_running'],
                '重选助战后支援再次失效，已停止重复回关。')
        dev.recovering_assist=True
        try:
            ds.recover(dev,dev.ds_quest)
            back_to_team(dev,dev.ds_quest,step,cfg,verified_list=True)
            return dev.snap()
        finally:dev.recovering_assist=False


def _check_capacity(a):
    import overflow
    if overflow.detect(a):raise overflow.Full(0)


@widget_events.scoped('support')
def _select_support(dev,step,cfg):
    """BBC owns support selection only. A completed request is not proof of the next screen."""
    import bridge
    bridge.assist_ready()
    if isinstance(cfg,dict) and cfg.get('assistMode')=='冠位助战':
        import scriptbank
        ordinary=scriptbank.ordinary_support(dev.snap()[1],cfg)
        if ordinary!=cfg:
            try:bridge.scripts_ready()
            except RuntimeError:
                dev.log('BBC 已占用临时脚本或不支持切换，继续按当前助战条件查找。')
            else:
                require(bridge.same_config(dev.guard(),cfg) and not dev.cancelled() and
                        scriptbank.ordinary_support(dev.snap()[1],cfg)==ordinary,'助战选择页或 BBC 设置已变化。')
                dev.log('普通助战列表已匹配目标和首栏满破礼装，临时使用从者礼装模式，选完即还原。')
                with bridge.temporary_script(dev,cfg,ordinary) as bound:
                    return _select_support(dev,step,bound)
    def still_choosing():
        # BBC 初始化战斗类时会在 usedServant 末尾补齐缺少的前排。
        # 只接受这一个运行期差异，不能把更换脚本误报成列表变化。
        require(not dev.cancelled(),'已请求暂停。')
        require(bridge.same_config(dev.guard(),cfg),'BBC 助战配置已变化，未重试。')
        require(assist_page(dev.snap()[1]),'助战列表已变化。')
        require(not dev.cancelled(),'已请求暂停。')
    still_choosing()
    dev.log('BBC 正在按第一标签页选助战，尚未发送出击指令。')
    require(not dev.cancelled(),'已请求暂停。')
    done=False
    deadline=None
    screen_retries=0
    reconnected=False
    import ds_recovery as ds
    import diagnostics
    stalls=diagnostics.BBCStallWatch()
    next_probe=0
    assist_started=time.monotonic()
    try:
        dev.bbc_active=True
        bridge._request('bond_assist_select')
        ds_checks=0
        while True:
            if deadline is not None and time.monotonic()>=deadline:
                import ds_recovery
                if ds_checks>=3 or not ds_recovery.fallback(dev,dev.snap()[1],'助战后返回队伍'):break
                ds_checks+=1
                deadline=time.monotonic()+12
            require(not dev.cancelled(),'已请求暂停。')
            st=bridge._request('bond_assist_status')
            state=st.get('state')
            if state=='working':
                now=time.monotonic()
                tracing=getattr(dev,'observe_support',False) is True
                if now>=next_probe and (tracing or isinstance(getattr(dev,'ds_quest',None),dict)):
                    next_probe=now+(8 if tracing else 2)
                    _,view,kind=dev.peek()
                    if tracing:
                        where='助战列表' if assist_page(view) else '队伍确认' if kind=='confirm' else '页面切换中'
                        dev.log(f'BBC 选助战 · {int(now-assist_started)} 秒 · {where} · '+str(st.get('detail',''))[:50])
                    stalls.observe(view,st.get('detail'),now,'BBC 选助战停滞',45)
                time.sleep(.3)
                continue
            if not bridge.state()['device_running']:dev.bbc_active=False
            # 仅在 BBC 还没开始切职阶或选人时重试。名单加载时刷新按钮可能稍晚出现。
            if state=='failed':
                phase=str(st.get('detail','')).split(' / ')[0]
                diagnostics.detail('support',retry=screen_retries,working=dev.bbc_active,
                                   step={'prepare':1,'screen':2,'class':3,'support':4,'stop':5}.get(phase,0),
                                   rotation=cfg.get('screenRotation'),reconnected=reconnected)
            if (state=='failed' and st.get('detail')=='prepare / AdbShellError'
                    and not reconnected and not dev.bbc_active and not done):
                still_choosing()
                reconnected=True
                if bridge.reconnect_assist(dev,cfg):
                    still_choosing()
                    dev.log('BBC 已重新连接原设备，仍在助战页，按原条件重新选人。')
                    dev.bbc_active=True
                    bridge._request('bond_assist_select')
                    continue
            if (state=='failed' and st.get('detail')=='screen / RuntimeError'
                    and not dev.bbc_active and not done and screen_retries<3):
                screen_retries+=1
                dev.log(f'助战列表暂未就绪，等待加载后重试（{screen_retries}/3）。')
                time.sleep(1.5*screen_retries)
                require(not dev.cancelled(),'已请求暂停。')
                still_choosing()
                dev.bbc_active=True
                bridge._request('bond_assist_select')
                continue
            if state=='failed' and not dev.bbc_active and isinstance(getattr(dev,'ds_quest',None),dict) and ds.enabled():
                a=dev.snap()[1]
                if rv.detect_frame(a)['kind']=='support_lost':
                    if rv.detect_frame(dev.snap()[1])['kind']=='support_lost':raise ds.Lost(0)
                if not done and ds_checks<3 and ds.fallback(dev,a,'助战选择'):
                    ds_checks+=1
                    still_choosing()
                    dev.bbc_active=True
                    bridge._request('bond_assist_select')
                    continue
            if state=='failed' and st.get('detail')=='screen / RuntimeError' and not dev.bbc_active:
                angle=cfg.get('screenRotation')
                hint=f'（BBC 旋转 {angle}°）' if type(angle) is int and angle in (90,180,270,-90,-180,-270) else ''
                raise RuntimeError('BBC 选择助战未完成，未识别「列表更新」'+hint+
                                   '。请在 BBC 的「连接 → 测试连接状况」刷新画面，若侧转请转正后确定。')
            require(state in ('working','done'),'BBC 选择助战未完成，请检查配置和列表。'+str(st.get('detail',''))[:70])
            _,a,page=dev.peek()
            _check_capacity(a)
            screen=rv.detect_frame(a)
            if (screen['kind']=='support_lost' and not dev.bbc_active and isinstance(getattr(dev,'ds_quest',None),dict)
                    and ds.enabled() and rv.detect_frame(dev.snap()[1])['kind']=='support_lost'):
                raise ds.Lost(0)
            if screen['kind'] in ('disconnect','ap') and not dev.bbc_active and ds_checks<3:
                if ds.fallback(dev,a,'助战选择'):
                    ds_checks+=1
                    continue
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
    return (title_hit(a,(518,160,774,233),REF['masterXp'],.90) and
            title_hit(a,(508,610,770,685),REF['takeRewards'],.83))

def friend_action(d,add_friend):
    k=d['kind']
    if k=='friend' and d.get('close_center'):
        if d.get('limit_reached'):return '申请已满，结束',d['close_center']
        if d.get('already_sent'):
            return '已申请好友，结束',d['close_center']
        if add_friend:
            if not d.get('apply_center'):return None
            return '按 BBC 设置申请好友',d['apply_center']
        return '结束好友申请',d['close_center']


FRIEND_ACTIONS={'申请已满，结束','按 BBC 设置申请好友','已申请好友，结束','结束好友申请'}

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
    time.sleep(.1)
    _,b,page=dev.snap()
    dev.guard()
    require(not page and friend_action(rv.detect_frame(b),add_friend)==action,
            '好友申请页面发生变化，未点击。')
    if title=='按 BBC 设置申请好友':
        # 截图仅在内存内比较同一行，不保留昵称或任何玩家信息。
        require(cv2.absdiff(a[348:402,407:787],b[348:402,407:787]).mean()<4,
                '好友申请对象发生变化，未提交。')
    require(not dev.cancelled(),'已请求暂停。')
    used.add(title)
    dev.log('好友申请页 · '+title)
    dev.run('shell','input','tap',*point)
    time.sleep(.42 if title=='按 BBC 设置申请好友' else .25)
    return True


def finish_friend(dev,a):
    """只在已核实结算且 BBC 停止后收尾。停留在后续页面，不发起连续出击。"""
    import ds_recovery as ds
    import ds_steps
    config=getattr(dev,'expected',None)
    add=(config if isinstance(config,dict) else dev.guard()).get("addFriend",0)
    require(add in (0,1),"无法识别 BBC 好友申请设置。")
    used=set()
    def ready(frame):
        screen=rv.detect_frame(frame[1])
        if screen['kind']!='friend':
            return ds_steps.done('结算回关',frame[1],dev.ds_quest)
        action=friend_action(screen,add==1)
        return bool(action and action[0] not in used)
    for attempt in range(2):
        for _ in range(10):
            require(not dev.cancelled() and dev.bbc_active is not True,'已请求暂停或 BBC 已接管。')
            if not handle_friend(dev,a,add==1,used):
                kind=rv.detect_frame(a)['kind']
                if kind not in ('friend','disconnect'):return
                time.sleep(.3)
            _,a,_=dev.snap()
        if rv.detect_frame(a)['kind'] not in ('friend','disconnect'):return
        if attempt or not ds.fallback(dev,a,'好友申请后返回',ready=ready,
                                    cause='结算后好友页未关闭，保留已执行操作，不再提交申请'):break
        dev.guard()
        _,a,_=dev.snap()
    raise RuntimeError('好友申请界面没有关闭，未重复提交，请核对游戏画面。')


def experience_page(a):
    return (getattr(a,'shape',None)==(720,1280,3)
            and title_hit(a,(668,173,853,231),REF['expHeading'],.91))


CE_SHOW='继续羁绊礼装展示'
CE_INFO='关闭羁绊礼装详情'
BOND_UP='确认牵绊等级提升奖励'

def bond_card_action(a):
    # 仅用于已结算后的回关。展示与详情都不能独立作为结算凭据。
    if getattr(a,'shape',None)!=(720,1280,3):return None
    def hit(key,x,y,score=.88):
        t=REF[key]
        h,w=t.shape[:2]
        rect=(x-5,y-5,x+w+5,y+h+5)
        if key in ('ceTouch','ceType','ceInfo','ceSkill','ceLabel'):
            return title_hit(a,rect,t,score)
        return search(a,rect,t)[0]>=score
    if rv.bond_reward(a):return BOND_UP,(641,641)
    if hit('ceTouch',505,672,.82) and hit('ceType',595,597,.80):
        return CE_SHOW,(640,688)
    if hit('ceBack',3,10) and hit('ceInfo',708,106) and hit('ceSkill',518,471) and hit('ceLabel',1162,62):
        return CE_INFO,(35,40)
    return None


class BondCardTask:
    """只处理已结算后的升绊、礼装展示和详情。每帧重判，不计局、不按固定张数连点。"""
    def __init__(self):
        self.last=None
        self.retry=0
        self.total=0

    def reset_view(self):
        self.last=None

    def step(self,dev,a,action,*,active=False):
        title,point=action
        require(title in (CE_SHOW,CE_INFO,BOND_UP),'未知礼装页，未点击。')
        now=time.monotonic()
        if self.last!=(title,active):
            self.last=(title,active)
            self.retry=now+(6 if active and title!=BOND_UP else 0)
        if now<self.retry:return False
        if self.total>=24:
            import ds_recovery as ds
            if not active and not getattr(self,'rescued',False) and ds.fallback(dev,a,'结算回关'):
                self.total=20
                self.rescued=True
                return False
            raise RuntimeError('牵绊奖励反复出现，已停止重复点击。')
        if active:
            # 只有 BBC 仍在动作时才需要防止同时点击。
            import bridge
            if not bridge.state()['device_running']:return False
            _,b,k=dev.snap()
            if k or bond_card_action(b)!=action:return False
        else:dev.guard()
        if dev.cancelled():return False
        self.total+=1
        dev.log(f'战后奖励 · {title}（第 {self.total} 步）'+(' · BBC 等待超时' if active and title!=BOND_UP else ''))
        dev.run('shell','input','tap',*point)
        self.retry=time.monotonic()+(6 if active and title!=BOND_UP else .8)
        time.sleep(.65)
        return True


def _action(a,quest,allow_map=False,*,add_friend=False):
    if card:=bond_card_action(a):return card
    d=rv.detect_frame(a)
    k=d['kind']
    if k in ('disconnect','defeat','support_lost','battle'):
        raise RuntimeError('换段时遇到非预期画面。'+d['evidence'])
    if k=='ap' or (k=='unknown' and title_hit(a,(512,26,766,100),REF['recoverHeader'],.89) and
                   search(a,(934,76,1072,224),REF['recoverList'])[0]>.81):
        raise RuntimeError('回关时出现行动力回复窗口。请处理补给，返回原关卡队伍确认页后再继续。')
    if k=='victory' and d.get('bond_summary') and d['proof']:
        return '确认已结算的牵绊页',(641,641)
    if k=='unknown' and experience_page(a) and title_hit(a,(481,0,801,86),REF['xpBattle'],.90):
        return '确认已结算的经验页',(641,641)
    if k=='victory' and d['proof'] and experience_page(a):
        return '确认已结算的经验页',(641,641)
    if k=='victory' and d['proof'] and award_prompt(a):
        return '领取已结算的报酬',(641,641)
    if k=='victory' and d['proof'] and title_hit(a,(508,610,770,685),REF['takeRewards'],.83):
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
    """刷新时不能从标记切换到按名称识别，也不能反向切换。"""
    if isinstance(point,questguard.NamedPoint):
        time.sleep(.28)
        dev.guard()
        _,b,k=dev.snap()
        require(not k and (main is None or main(b)) and rv.detect_frame(b)['kind']=='unknown',
                '已离开关卡列表，未点击。')
        hit=last_quest(b,quest)
        require(isinstance(hit,questguard.NamedPoint) and max(abs(x-y) for x,y in zip(hit,point))<=2,
                '关卡名称、难度或位置已变化，未点击。')
        require(not dev.cancelled(),'已请求暂停。')
        import diagnostics
        diagnostics.detail('quest',x=hit[0],y=hit[1],ready=True)
        dev.quest_scroll=None
        dev.log('未见上次执行，已两次定位方案关卡「'+quest['name']+'」。')
        return b,hit
    if getattr(dev,'first_raid',False) is True:
        import lantern
        require(point is not None,'首战卡片未匹配。')
        time.sleep(.3)
        dev.guard()
        _,b,k=dev.snap()
        hit=lantern.new_raid(b,quest,getattr(dev,'raid_hint',None)) if not k else None
        require(hit and max(abs(v-w) for v,w in zip(point,hit))<=3,
                '首次追忆战卡片变化，未点击。请核对名称和难度。')
        dev.log('已复核首次追忆战名称、难度、AP 与位置。')
        return b,hit
    def refresh():
        time.sleep(.26)
        dev.guard()
        _,a,k=dev.snap()
        require(not k and not assist_page(a),'已离开关卡列表，未点击关卡。请核对当前页面。')
        if main is not None and not main(a):return a,None
        try:action=_action(a,{},False)
        except MultipleMarkers:return a,None
        require(not action or action[0]=='上次执行的关卡','回关时页面已改变，未点击关卡。')
        return a,action[1] if action else None
    result=dev.route.check(frame,point,refresh)
    dev.quest_scroll=None
    return result

def duel_entry_target(a,point,quest):
    """仅供本次 checked_card 后调用。上次执行的标记本身不能授权处理入场提示。"""
    if not isinstance(quest,dict) or quest.get('ap') not in (None,40,'40'):return ''
    target=questguard.duel_name(questguard.card_name(quest.get('name')))
    if not target:return ''
    if isinstance(point,questguard.NamedPoint):return target
    # 标记与按名称定位时采用不同的点击偏移，比较两者对应的卡片左上角。
    hit=questguard.named(questguard.scan(a,target),target)
    if hit and abs(hit[0]-point[0]-53)<=8 and abs(hit[1]-point[1]-27)<=8:return target
    return ''


# 入场道具由游戏判断。名称、消耗和持有量都不截取，也不参与帧间比对。
_DUEL_TEXT=((426,93,859,140),(509,465,770,508),(385,539,488,590),
            (761,540,926,587),(480,263,802,300))
_GRAND_TEXT=(*_DUEL_TEXT[:4],(422,207,860,242),(731,260,791,299))


def _duel_layout(a,target):
    if getattr(a,'shape',None)!=(720,1280,3) or not target or questguard.duel_name(target)!=target:return False
    # 两个白色按钮和独立难度笔画。Ⅰ 的 OCR 常为全角竖线，不能只比中文名。
    if any((a[550:579,x:x+22].min(axis=2)>170).mean()<.95 for x in (345,490,744,910)):return False
    mask=(a[93:141,790:881].min(axis=2)>175).astype(np.uint8)
    parts=cv2.connectedComponentsWithStats(mask)[2][1:]
    if len(parts)!=len(target)-len(target.rstrip('i')):return False
    centers=[]
    for x,y,w,h,area in parts:
        if not (2<=w<=4 and 9<=y<=13 and 25<=h<=31 and area>=.72*w*h):return False
        centers.append(x+(w-1)/2)
    return abs(np.mean(centers)-29)<=3 and all(5<=d<=13 for d in np.diff(sorted(centers)))


def confirm_duel_entry(dev,a,target):
    """狂战士低难度的入场确认，后续只允许进入助战选择。"""
    if not _duel_layout(a,target):return False
    import lantern, unicodedata
    rows=lantern.read(a,_DUEL_TEXT,details=True)
    if len(rows)!=len(_DUEL_TEXT):return False
    text,scores=rows[0]
    # 已在 _duel_layout 逐笔核对难度。实机 Ⅰ 有时被识别为低置信度的角引号。
    # 只处理该提示中的单竖线，列表定位及明确识别出的其他难度仍须严格匹配。
    if (text.endswith(('「','」')) and len(text)==len(scores) and scores[-1]<.9
            and target.endswith('〕i')):
        text=text[:-1]+'Ⅰ'
    if (questguard.duel_name(text)!=target or len(text)!=len(scores)
            or any(q<.90 for c,q in zip(text,scores) if '\u4e00'<=c<='\u9fff')):return False
    for (text,scores),expected in zip(rows[1:],('是否挑战该关卡?','取消','任务开始','AP消耗:40')):
        if (unicodedata.normalize('NFKC',text).replace(' ','')!=expected
                or len(scores)!=len(text) or min(scores)<.90):return False
    dev.guard()
    _,fresh,page=dev.snap()
    if page or not _duel_layout(fresh,target) or apguard.panel(fresh):return False
    for x,y,r,b in _DUEL_TEXT:
        if (cv2.absdiff(a[y:b,x:r],fresh[y:b,x:r]).max(axis=2)>38).mean()>.009:return False
    require(not dev.cancelled(),'已请求暂停。')
    if dev.bbc_active is True:return False
    dev.log('已核对戴冠战入场提示，进入助战选择。')
    dev.run('shell','input','tap',837,563)
    return True


def _grand_level(a,role):
    """单独看难度笔画，避免 OCR 把 Ⅶ 当作 Ⅴ。"""
    if getattr(a,'shape',None)!=(720,1280,3):return ''
    if any((a[550:579,x:x+22].min(axis=2)>170).mean()<.95 for x in (345,490,744,910)):return ''
    center=819-(3-len(role))*17
    mask=(a[93:141,center-28:center+29].min(axis=2)>175).astype(np.uint8)
    pieces=cv2.connectedComponentsWithStats(mask)[2][1:]
    strokes=''
    positions=[]
    for x,y,w,h,n in sorted(pieces,key=lambda p:p[0]):
        if not (9<=y<=13 and 25<=h<=31):continue
        if 2<=w<=4 and n>=.72*w*h:
            strokes+='i'
        elif 16<=w<=23 and .16*w*h<n<.46*w*h:
            v=mask[y:y+h,x:x+w]
            if not (v[:6,:6].any() and v[:6,-6:].any() and v[-5:,w//2-2:w//2+3].any()
                    and not v[-5:,:4].any() and not v[-5:,-4:].any()):return ''
            strokes+='v'
        else:return ''
        positions.append((x,x+w))
    if not positions or abs((positions[0][0]+positions[-1][1])/2-28)>5:return ''
    return strokes


def _grand_read(a,expected):
    """先区分入场、补给和其他弹窗。仅保留明确属于入场确认、可让 DS 复看的疑点。"""
    if not expected or _grand_level(a,expected[0])!=expected[1]:return
    import lantern,unicodedata
    rows=lantern.read(a,_GRAND_TEXT,details=True)
    if len(rows)!=len(_GRAND_TEXT):return
    def clean(text):return unicodedata.normalize('NFKC',text).replace(' ','').replace('[','〔').replace(']','〕')
    title,question,cancel,button,warning,cost=[clean(t) for t,_ in rows]
    # 难度已按独立笔画核对。Ⅶ 被 OCR 读成 V 时不能再用末尾文字覆盖笔画结果。
    if not title.startswith('冠位钻研战〔'+expected[0]+'〕') or cancel!='取消':return
    ask='是否挑战该关卡?'
    if question!=ask and (len(question)!=len(ask) or sum(a!=b for a,b in zip(question,ask))>1):return
    def confident(i):
        text,scores=rows[i]
        return len(text)==len(scores) and all(p>=.89 for c,p in zip(text,scores)
                if ('\u4e00'<=c<='\u9fff' or i and c.isalnum()))
    if button=='回复AP' and warning.rstrip('。')=='当前AP不足,无法开始该关卡':
        if question==ask and all(confident(i) for i in range(5)):return '回复AP',''
        return
    if (button!='任务开始' or cost!='40' or not confident(5)
            or any(word in warning for word in ('不足','无法','不能','购买','圣晶石'))):return
    if question!=ask or not confident(1):return '任务开始','入场问句识别不完整'
    if not confident(0):return '任务开始','关卡标题置信度偏低'
    if not confident(3):return '任务开始','任务开始按钮置信度偏低'
    return '任务开始',''


def _grand_fresh(dev,a,expected,action):
    """模型响应期间可能已切页。再次核对按钮、标题、限制提示，不比对库存和背景。"""
    dev.guard()
    _,fresh,page=dev.snap()
    if page or _grand_level(fresh,expected[0])!=expected[1] or apguard.panel(fresh):return
    for x,y,r,b in (_GRAND_TEXT[:5] if action=='回复AP' else _GRAND_TEXT):
        if (cv2.absdiff(a[y:b,x:r],fresh[y:b,x:r]).max(axis=2)>38).mean()>.009:return
    require(not dev.cancelled(),'已请求暂停。')
    if dev.bbc_active is not True:return fresh


def grand_prompt(dev,a,expected,*,review=None):
    """只在原关卡已核实后调用。回复 AP 只打开列表，不能授权任何补给。"""
    decision=_grand_read(a,expected)
    if not decision:return ''
    action,doubt=decision
    if doubt and not review:return ''
    fresh=_grand_fresh(dev,a,expected,action)
    if fresh is None:return ''
    if doubt:
        return action if review(fresh,expected,doubt) else ''
    dev.log('戴冠战入场 · '+('AP 不足，打开回复 AP 列表，按 BBC 设置补给。' if action=='回复AP' else '确认进入助战选择。'))
    dev.run('shell','input','tap',837,563)
    return action


class ReturnPaused(RuntimeError):
    """结算回关时收到停止请求，尚未点击下一场的关卡。"""


def back_to_team(dev,quest,step,cfg,*,stop_at_list=False,verified_list=False,resume_grand=False):
    """只在 BBC 已停止且上一段已结算时调用。每一步最多点击一次。"""
    dev.guard()
    targets(step,cfg)
    used={'已核对关卡列表'} if verified_list else set()
    # 回关会依次经过奖励、战利品、连续出击和地图。每个已验证的新步骤独立计时。
    deadline=time.monotonic()+150
    duplicates=0
    add_friend=cfg.get('addFriend',0)==1
    submitted=None
    meter=apguard.supply.meter(dev)
    reply_deadline=None
    cards=BondCardTask()
    list_seen=False
    tried=0
    refill_tries=0
    idle_since=None
    duel_target=''
    duel_until=0
    grand=None
    opened_ap=False
    retried_menu=False
    reviewed=False
    def review_entry(image,target,doubt):
        nonlocal reviewed
        if reviewed or stop_at_list or dev.bbc_active or dev.cancelled():return False
        import ds_recovery as ds
        reviewed=True
        if not ds.enabled():
            dev.log('戴冠战入场 · '+doubt+'，未启用 AI，继续本地复查。')
            return False
        dev.log('戴冠战入场 · '+doubt+'，请 DeepSeek 仅定位入场按钮。')
        return ds.grand_entry(dev,image,target,doubt)
    def check_stop():
        if not dev.cancelled():return
        if (not stop_at_list and not verified_list and '上次执行的关卡' not in used
                and not submitted and reply_deadline is None and not (meter and meter.pending)
                and used.intersection({'战利品下一步','关闭连续出击提示'})):
            raise ReturnPaused('已请求暂停。')
        raise RuntimeError('已请求暂停。')

    if resume_grand:
        # 只接管与本次任务明确匹配的弹窗，不把关卡列表当作已点击。
        check_stop()
        grand=questguard.grand_dialog_title(quest.get('name'))
        _,current,page=dev.snap()
        require(not stop_at_list and not verified_list and not page and grand
                and quest.get('ap') in (40,'40') and not dev.bbc_active and not apguard.panel(current)
                and _grand_read(current,grand),'入场确认页已变化，请回到原关卡助战页继续。')
        used.add('上次执行的关卡')
        duel_until=time.monotonic()+25
        dev.log('已匹配目标戴冠战入场框，从当前步骤继续，不重选关卡。')

    while True:
        check_stop()
        if time.monotonic()>=deadline:
            import ds_recovery
            stage='补给后返回' if reply_deadline is not None else '结算回关'
            if tried>=3 or not ds_recovery.fallback(dev,dev.snap()[1],stage,
                    cause='回关等待超时，已处理 '+('、'.join(sorted(used)) or '无操作')):break
            tried+=1
            deadline=time.monotonic()+15
        _,a,k=dev.snap()
        popup=apguard.panel(a)
        if reply_deadline is not None:
            if time.monotonic()>=reply_deadline:
                import ds_recovery
                require(refill_tries<3 and ds_recovery.fallback(dev,a,'补给后返回',
                        cause='已提交补给，等待返回原关卡、助战或队伍超时'),
                        '已提交补给，未能确认返回助战或队伍页，不重复点击。'+apguard.STOP)
                refill_tries+=1
                reply_deadline=time.monotonic()+12
                continue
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
                    '行动力回复窗口并非来自本次核对并点击的关卡，未使用道具。'+apguard.STOP)
            if popup=='header':
                time.sleep(.35)
                _,a,k=dev.snap()
                popup=apguard.panel(a)
                if not popup:continue
            started=time.monotonic()
            with widget_events.scoped('ap'):
                submitted=apguard.replenish(dev,a,previous=submitted)
            if grand:duel_until=time.monotonic()+25
            list_seen=False
            reply_deadline=time.monotonic()+20
            deadline=max(reply_deadline,deadline+time.monotonic()-started)
            continue
        if admission.refused(dev,a,quest):
            raise admission.OutOfPasses()
        _check_capacity(a)
        if k=='confirm':
            if meter:meter.finish()
            require(not stop_at_list,'梦火操作必须从指定关卡列表进入。')
            return
        if assist_page(a):
            require('上次执行的关卡' in used,'未确认从关卡列表进入，不能排除选助战后直接开战。请手动回到队伍确认页。')
            dev.first_raid=False
            dev.raid_hint=None
            if meter:meter.finish()
            if submitted is not None:dev.log('补给后已进入原关卡助战页，继续换队。')
            dev.log('已回到该关卡的助战列表。')
            select_support(dev,step,cfg)
            return
        if (duel_target and not k and time.monotonic()<duel_until
                and confirm_duel_entry(dev,a,duel_target)):
            used.add('戴冠战入场提示')
            grand=None
            duel_target=''
            idle_since=None
            time.sleep(.65)
            continue
        if (grand and not k and time.monotonic()<duel_until
                and '上次执行的关卡' in used and (not opened_ap or reply_deadline is not None)):
            prompt=grand_prompt(dev,a,grand,review=review_entry)
            if prompt:
                if prompt=='回复AP':
                    opened_ap=True
                else:
                    used.add('戴冠战入场提示')
                    grand=duel_target=None
                idle_since=None
                time.sleep(.9)
                continue
        from_result=bool((FRIEND_ACTIONS | {'战利品下一步','关闭连续出击提示'}) & used)
        allow_map=from_result and '上次执行的关卡' not in used
        new_card=getattr(dev,'first_raid',False) is True and verified_list
        try:
            if new_card:
                import lantern
                point=lantern.new_raid(a,quest,getattr(dev,'raid_hint',None)) if '上次执行的关卡' not in used or reply_deadline is not None else None
                action=('上次执行的关卡',point) if point else None
            else:action=_action(a,quest,allow_map,add_friend=add_friend)
        except MultipleMarkers:
            duplicates+=1
            if duplicates>=3:raise
            time.sleep(.35)
            continue
        except RuntimeError:
            import ds_recovery as ds
            if rv.detect_frame(a)['kind']!='disconnect' or tried>=3 or not ds.fallback(dev,a,'网络重连'):raise
            tried+=1
            time.sleep(1)
            continue
        duplicates=0
        if (not action and not k and not new_card and not reply_deadline and '上次执行的关卡' not in used
                and (stop_at_list or verified_list or from_result) and rv.detect_frame(a)['kind']=='unknown'
                and scroll_list(dev,a,quest)):
            idle_since=None
            continue
        if action and action[0] not in used:
            idle_since=None
        elif isinstance(getattr(dev,'ds_quest',None),dict):
            if idle_since is None:idle_since=time.monotonic()
            elif time.monotonic()-idle_since>=25 and tried<3:
                if reviewed and grand and _grand_level(a,grand[0])==grand[1]:
                    # 同一弹窗不再发送给没有入场权限的普通「结算回关」。
                    dev.log('戴冠战入场 · 未确认可用的入场按钮，已保留当前进度。')
                    break
                import ds_recovery as ds
                if ds.enabled():
                    stage='补给后返回' if reply_deadline is not None else '结算回关'
                    if not ds.fallback(dev,a,stage,cause='回关 25 秒无进展，已处理 '+('、'.join(sorted(used)) or '无操作')):break
                    tried+=1
                    idle_since=None
                    if (not retried_menu and stage=='结算回关' and not stop_at_list and not new_card
                            and submitted is None and '上次执行的关卡' in used and not opened_ap
                            and not grand and not duel_target and not dev.cancelled()):
                        _,restored,kind=dev.snap()
                        _check_capacity(restored)
                        if (not kind and not apguard.panel(restored) and not assist_page(restored)
                                and rv.detect_frame(restored)['kind']=='unknown' and last_quest(restored,quest)):
                            retried_menu=True
                            used.remove('上次执行的关卡')
                            dev.log('异常提示已处理，重新核实原关卡入口后再进入一次。')
                    continue
        if action and action[0] in FRIEND_ACTIONS:
            handle_friend(dev,a,add_friend,used)
            continue
        if reply_deadline is not None and action and action[0]=='上次执行的关卡':
            # 补给后有些客户端会退回关卡列表，重新核对标记，再进入一次。
            used.discard(action[0])
            if meter:meter.finish()
            reply_deadline=None
        if action and action[0] in (CE_SHOW,CE_INFO,BOND_UP):
            if cards.step(dev,a,action):deadline=time.monotonic()+150
            else:time.sleep(.3)
            continue
        cards.reset_view()
        if action and action[0] not in used:
            title,point=action
            if title=='上次执行的关卡':
                # 关闭满仓提示后可能经黑屏直接回到列表。只读回关仍核实标记，不点击出击。
                require(stop_at_list or from_result or '已核对关卡列表' in used,
                        '缺少从本段结算进入关卡列表的记录。')
                started=time.monotonic()
                if meter:meter.map(a)
                verified,point=checked_card(dev,quest,a,point)
                deadline+=time.monotonic()-started
                if stop_at_list:return
                if not new_card and '戴冠战入场提示' not in used:
                    reviewed=False
                    duel_target=duel_entry_target(verified,point,quest)
                    if isinstance(quest,dict) and quest.get('ap') in (40,'40'):
                        grand=questguard.grand_dialog_title(quest.get('name'))
                        opened_ap=False
                    duel_until=time.monotonic()+25
            else:
                time.sleep(.35)
                dev.guard()
                _,b,k=dev.snap()
                if k or _action(b,quest,allow_map,add_friend=add_friend)!=action:
                    time.sleep(.35)
                    continue
            label='方案同名关卡' if isinstance(point,questguard.NamedPoint) else ('首次执行的关卡' if new_card else title)
            dev.log('换段准备  ·  '+label)
            check_stop()
            used.add(title)
            dev.run('shell','input','tap',*point)
            deadline=time.monotonic()+150
            time.sleep(.35 if title=='战利品下一步' else 1.25)
        else:
            time.sleep(.35)
    raise RuntimeError('换段时未能确认结算、上次执行标记或队伍页。请手动回到同一关卡的队伍确认页。')
