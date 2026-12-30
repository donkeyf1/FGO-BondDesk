"""国服 FGO 进程退出时的冷启动。只在自动任务、已启用异常恢复、安卓桌面时接管。"""
import re,subprocess,time
import cv2,numpy as np
import widget_events
from device import require
PKG='com.bilibili.fatego'
class Exited(RuntimeError):
    def __init__(self,won,*,fighting=False):
        super().__init__('国服进程已退出，等待恢复。')
        self.won=won
        self.fighting=bool(fighting)

class RecoveredResult(RuntimeError):
    """只在同一批已进战且尚未结算的恢复窗口内，交还给原结算处理器。"""
    def __init__(self,frame):
        super().__init__('重登后已到本局结算页，请核对结算，未重新出击。')
        self.frame=frame

def interrupted_page(dev,a):
    if getattr(dev,'watch_interrupted_fight',False) is not True:
        return None
    import resultvision as rv
    frame=rv.detect_frame(a)
    if frame['kind']=='battle':
        return 'live'
    if frame.get('proof') and frame['kind'] in ('victory','loot','repeat'):
        raise RecoveredResult(a)
    return None

def focus(dev):
    for line in dev.run('shell','dumpsys','window').splitlines():
        if b'mCurrentFocus=' in line:
            m=re.search(rb'\s([\w.]+)/',line)
            return m[1].decode('ascii') if m else ''
    return ''

def on_launcher(dev):
    current=focus(dev)
    if not current or current==PKG:return False
    out=dev.run('shell','cmd','package','resolve-activity','--brief','-a','android.intent.action.MAIN','-c','android.intent.category.HOME')
    launcher=out.decode('ascii','ignore').strip().splitlines()
    home=launcher[-1].split('/')[0] if launcher else ''
    if current not in {'app.lawnchair','com.android.launcher3','com.android.launcher',home}:return False
    # A minimized game is not a crash. Query only, never stop a process.
    ps=dev.run('shell','ps','-A').splitlines()
    return len(ps)>4 and not any(l.split()[-1:]==[PKG.encode()] for l in ps)

def missing(dev):
    import ds_recovery as ds
    if not ds.enabled() or not on_launcher(dev):return False
    time.sleep(1.3)
    return not dev.cancelled() and on_launcher(dev)

def observe_missing(dev):
    """仅供战斗观察。可选的前台探测失败时继续读结算，不重试任何输入。"""
    retry=getattr(dev,'_exit_probe_retry',None)
    failures,deadline=retry if isinstance(retry,tuple) else (0,0)
    if failures and time.monotonic()<deadline:return False
    try:
        exited=missing(dev)
    except (RuntimeError,subprocess.SubprocessError,OSError) as exc:
        # Device.run 把只读 ADB 的失败包装成 RuntimeError。取消和其他逻辑错误仍应上抛。
        cause=exc.__cause__ if isinstance(exc,RuntimeError) else exc
        if dev.cancelled() or not isinstance(cause,(subprocess.SubprocessError,OSError)):
            raise
        # 本次不阻塞等重试。下次仍有未知画面时，从第一次桌面核对重新开始。
        backoff=(5,10,20,30)
        delay=backoff[min(failures,len(backoff)-1)]
        dev._exit_probe_retry=(failures+1,time.monotonic()+delay)
        if failures<len(backoff):
            reason='超时' if isinstance(cause,subprocess.TimeoutExpired) else '失败'
            dev.log(f'游戏前台查询{reason}，继续观察结算。至少 {delay} 秒后按需重试，未判定闪退。')
        return False
    if failures:
        dev._exit_probe_retry=None
        dev.log('游戏前台查询已恢复。')
    return exited

def open_game(dev):
    import ds_recovery as ds
    for retry in range(2):
        require(ds.enabled() and not dev.cancelled() and dev.bbc_active is not True,'已取消闪退恢复或 BBC 已接管。')
        if focus(dev)==PKG:return
        require(on_launcher(dev),'模拟器已切换应用或游戏仍在运行，未接管。')
        out=dev.run('shell','cmd','package','resolve-activity','--brief','-a','android.intent.action.MAIN','-c','android.intent.category.LAUNCHER',PKG)
        hits=re.findall(rb'(?m)^com\.bilibili\.fatego/[\w.$]+\s*$',out)
        require(len(hits)==1,'找不到国服 FGO 启动入口。')
        require(not dev.cancelled() and dev.bbc_active is not True,'已取消闪退恢复或 BBC 已接管。')
        dev.log(f'检测到游戏退出，从安卓桌面重新启动国服 FGO（{retry+1}/2）。')
        dev.run('shell','am','start','-f','0x10200000','-a','android.intent.action.MAIN','-c','android.intent.category.LAUNCHER','-n',hits[0].strip().decode('ascii'))
        ticks=0
        for _ in range(32):
            require(not dev.cancelled(),'已取消恢复。')
            time.sleep(.75)
            ticks=ticks+1 if focus(dev)==PKG else 0
            if ticks>=5:return
    raise RuntimeError('两次启动后仍未进入国服 FGO。')

# 国服 720p 标题页会随通关进度换背景，中央文字还会闪烁。两侧系统按钮始终保留。
TITLE_LABELS=((42,549,198,605),(1092,549,1234,605),(523,505,761,572))
TITLE_POINT=(640,542)

def title_layout(a):
    """对称按钮轮廓仅用于触发小区域 OCR，不能用来直接点击。"""
    if getattr(a,'shape',())!=(720,1280,3):return False
    for x in (58,1101):
        box=a[548:611,x:x+120].min(axis=2)
        if any((strip.max(axis=0)>180).mean()<.83 for strip in (box[:11],box[-12:])):
            return False
        if (box[17:47]<185).mean()<.15:return False
    return True

def title_identity(a,*,assisted=False):
    if not title_layout(a):return False
    import lantern
    try:
        labels=lantern.read(a,[list(r) for r in TITLE_LABELS])
    except (OSError,RuntimeError,subprocess.SubprocessError,cv2.error):
        return False
    if len(labels)!=3:return False
    def matches(i,word):
        text,score=labels[i]
        return ''.join(text.split())==word and score>=(.72 if assisted else .83)
    left,right=matches(0,'清除缓存'),matches(1,'区服选择')
    return (left and right) or ((left or right) and matches(2,'点击屏幕'))

def loading(a):
    """只观察重登加载态。淡出时跑动图标和文字会同时消失，只剩底部进度线。"""
    import watch
    if getattr(a,'shape',())!=(720,1280,3):return False
    if watch._loading_frame(a):return True
    # 白底“健康游戏忠告”页只等待，不点屏幕。仅检验白边、灰色标题和四排文字。
    if (a[:90:6,::8].min()>239 and a[::8,:200:6].min()>239 and a[::8,1080::6].min()>239
            and (a[148:193,510:770].max(axis=2)<220).mean()>.08
            and all((a[y:y+36,413:862].max(axis=2)<220).mean()>.07 for y in (249,310,371,433))):
        return True
    line=a[703:710,16:1264:6].min(axis=2)
    return bool((line>148).mean(axis=1).max()>.94 and (a[:600:8,::8].max(axis=2)<25).mean()>.98)

def daily_entry(a,quest):
    """根据任务类型寻找可见的导航文字，不依赖当前剧情章节、人物和活动顺序。"""
    import navigation as nav, questguard
    target=questguard.card_name(quest.get('name'))
    if not any(s in target for s in ('搜集种火<','修炼场','打开宝物库之门')):return None
    home=nav.title_hit(a,(1145,0,1280,78),nav.REF['reboot_home'],.84)
    label,icon=('迦勒底之门','主界面页签-迦勒底之门') if home else ('每日任务','日常副本')
    try:
        t=nav.image(nav.CN/'chaldea_gate'/(icon+'.png'))
    except (OSError,ValueError,RuntimeError,cv2.error):
        return None
    point=nav.title_position(a,(564,90,1214,631),t,.90)
    if point is None:return None
    x,y=point
    h,w=t.shape[:2]
    if not home:
        import lantern
        try:
            gate=lantern.read(a,[[917,0,1279,65]])
        except (RuntimeError,OSError):return None
        if len(gate)!=1 or ''.join(gate[0][0].split())!='迦勒底之门' or gate[0][1]<.83:return None
    return label,(x+w//2,y+h//2)

def known(a,quest):
    import navigation as nav,ds_recovery as ds
    if a.shape!=(720,1280,3):return None
    def hit(name,rect,score=.89):
        if name in ('notice','friend','home','world','help','start'):
            return nav.title_hit(a,rect,nav.REF['reboot_'+name],score)
        return nav.search(a,rect,nav.REF['reboot_'+name])[0]>=score
    if (hit('title',(239,282,1042,392)) and hit('servers',(1060,534,1275,609),.83)) or title_identity(a):
        if not loading(a):return '标题页',TITLE_POINT
        return None
    if hit('start',(466,631,820,710),.83):
        return '加载完成',(640,670)
    if hit('notice',(517,0,762,74)) and hit('noticeX',(1203,0,1280,85)):
        return '游戏公告',(1246,35)
    if hit('friend',(511,0,760,85)) and hit('friendClose',(191,575,360,657)):
        return '友情点数',(272,619)
    if hit('help',(1,131,186,226)) and hit('helpX',(1190,0,1280,88)):
        return '游玩指引',(1241,39)
    if step:=daily_entry(a,quest):return step
    if ds.norm(quest.get('name',''))==ds.norm('M·光谱 追忆战α'):
        if hit('home',(1145,0,1280,78),.82) and hit('arc',(724,286,1000,413),.83):
            return '终端中的终章',(865,345)
        if hit('world',(666,0,1280,62),.79):
            rate,left,top=nav.search(a,(58,155,1260,635),nav.REF['reboot_node'])
            if rate>.84:
                x,y=left+121,top-68
                b,g,r=cv2.split(a[y-52:y+53,x-56:x+57].astype(np.int16))
                if ((g>152)&(g>r+26)&(g>b+20)).sum()>260:return '终章光谱节点',(x,y)
    return None

def stable(dev):
    # Android may display an SDK overlay for a few seconds on login. Never tap through it.
    try: dev.guard()
    except RuntimeError as e:
        if '前台不是国服 FGO' not in str(e):raise
        dev.log('登录切换窗口，等待国服重新回到前台。')
        time.sleep(.8)
        return False
    return True

def click_known(dev,quest,a):
    action=known(a,quest)
    if not action:return False
    time.sleep(.42)
    if not stable(dev):return True
    b=dev.snap()[1]
    if known(b,quest)!=action:return True
    label,(x,y)=action
    if not stable(dev):return True
    require(dev.bbc_active is not True and not dev.cancelled(),'已取消恢复或 BBC 已接管。')
    dev.log(f'游戏恢复 · {label} ({x},{y})')
    dev.run('shell','input','tap',x,y)
    time.sleep(2 if label=='标题页' else 1.65)
    return True

def battle_prompt(a):
    """国服仅限「尚在战斗中」原战续接，绝不点击不进入或付费复活。"""
    import navigation as nav
    if a.shape!=(720,1280,3):return False
    return (nav.title_hit(a,(380,272,900,403),nav.REF['reboot_continueText'],.94)
            and all(nav.search(a,box,nav.REF['reboot_continue'+part])[0]>.94 for part,box in [
                ('Yes',(740,511,940,595)),('No',(340,510,537,595))]))

def can_resume(info,number,last=None):
    if info and info.get('unsettledBattle') is True:
        return (info.get('next')==number and info.get('state')=='uncertain'
                and info.get('pending') is True and info.get('resumeLogin') is True
                and info.get('battlePaused') is True and bool(info.get('pauseDevice')))
    return bool(info and info.get('next')==number and info.get('state')=='paused'
                and info.get('pending') is False and (
                info.get('resumeLogin') is True or info.get('reason','').startswith(
                    ('游戏退出，准备恢复','重登超时，可能需要登录','战斗中断，等待续接'))
                # 旧版只保存回关超时文字。仅接受已从同一方案读出的相同范围断点。
                or ('resumeLogin' not in info and type(last) is int and info.get('last')==last and info.get('plan')
                    and info.get('reason')=='DeepSeek 回关超时，已保留进度。')))

@widget_events.scoped(None)
def enter_battle(dev):
    import ds_recovery as ds,resultvision as rv
    def check():
        require(not dev.cancelled() and ds.enabled() and not dev.bbc_active,'已暂停恢复或 BBC 已接管。')

    def battle(frame):
        return rv.detect_frame(frame[1])['kind']=='battle'

    # 让游戏先自行跳转；只有持续停在同一续战页才向 DS 请求操作。
    until=time.monotonic()+5
    while time.monotonic()<until:
        check()
        time.sleep(.5)
    dev.guard()
    a=dev.snap()[1]
    require(battle_prompt(a),'战斗提示已变化，请核实。')
    answer=ds.advise(dev,a,'中断战斗',dev.ds_quest)
    check()
    x,y=answer.get('x'),answer.get('y')
    require(answer.get('action')=='resume' and type(x)==type(y)==int and 743<=x<=933 and 531<=y<=573,
            'DeepSeek 未能确定继续原战斗的入口，保留现场。')
    for i in range(2):
        check()
        dev.guard()
        require(ds.enabled() and not dev.cancelled() and battle_prompt(dev.snap()[1]),'续战提示已变化，未点击。')
        if not i:time.sleep(.42)
    dev.guard()
    check()
    dev.log(f'DeepSeek 执行 · 进入未结算战斗 ({x},{y})，不重新出击。')
    dev.run('shell','input','tap',x,y)
    until=time.monotonic()+125
    disconnected=0
    asked=False
    current=None
    import resume_retry
    initial=None
    entered=None
    while time.monotonic()<until:
        check()
        time.sleep(.7)
        if focus(dev)!=PKG:
            disconnected=0
            continue
        current=dev.snap()[1]
        seen=rv.detect_frame(current)
        kind=seen['kind']
        if kind=='battle':
            # 进场动画中菜单会先出现。等待实际的技能、攻击按钮稳定后再交还 BBC。
            anchor=resume_retry.panel(current)
            if entered is None:entered=time.monotonic()
            if not resume_retry.same(initial,anchor) and time.monotonic()-entered<6:
                initial=anchor
                continue
            dev.guard()
            check()
            ds.incident(dev,current,'续战 · 已返回原战斗')
            dev.log('已返回战斗，交还原 BBC 脚本。')
            return dict(seen,_panel=anchor)
        initial=None
        entered=None
        disconnected=disconnected+1 if kind=='disconnect' else 0
        if disconnected>=4 and not asked:
            asked=True
            if not ds.fallback(dev,current,'续战等待',ready=battle,
                               cause='续战已确认，连续多帧提示断线，不能重复进入'):break
    if current is not None:
        ds.incident(dev,current,'续战 · 未看到原战斗界面')
    raise RuntimeError('未看到原战斗界面，未重新开战。')

def lobby(dev,quest):
    import navigation as nav,ds_recovery as ds
    deadline=time.monotonic()+210
    seen={};unknown=0;waiting=False
    check_at=time.monotonic()+12
    while time.monotonic()<deadline:
        require(ds.enabled() and not dev.cancelled() and dev.bbc_active is not True,'已取消游戏恢复或 BBC 已接管。')
        if focus(dev)!=PKG:
            time.sleep(.7);continue
        a=dev.snap()[1]
        blank=a.std()<10
        if not blank and battle_prompt(a):return 'battle'
        if not blank and interrupted_page(dev,a)=='live':return 'live'
        action=None if blank else known(a,quest)
        if action:
            waiting=False
            step=action[0]
            require(seen.get(step,0)<3,'登录页面反复出现，请核对游戏。')
            if click_known(dev,quest,a) and focus(dev)==PKG:
                seen[step]=seen.get(step,0)+1
            unknown=0
            check_at=time.monotonic()+(30 if step=='标题页' else 12)
            continue
        if blank or loading(a):
            if not waiting:dev.log('游戏恢复 · 等待加载，不占用 DeepSeek 回关次数。')
            waiting=True
            unknown=0
            check_at=max(check_at,time.monotonic()+4)
            time.sleep(.7)
            continue
        waiting=False
        if nav.last_quest(a,quest) or nav.title_hit(a,(1145,0,1280,78),nav.REF['reboot_home'],.84):
            return
        if '终端中的终章' in seen or '游戏公告' in seen or '游玩指引' in seen:
            unknown+=1
            if unknown>=6:return
        if time.monotonic()>=check_at:
            dev.log('重登等待超时，交给 DeepSeek 识别当前画面。')
            return
        time.sleep(.7)
    require(focus(dev)==PKG,'重登时游戏未回前台，未操作其他应用。')
    return

def resume(dev,quest,*,allow_battle=False):
    import ds_recovery as ds
    open_game(dev)
    page=lobby(dev,quest)
    if page not in ('battle','live'):
        page=ds.recover(dev,quest,stage='闪退重登回关')
    if page in ('battle','live'):
        require(allow_battle,'有未完成的战斗，无法对应本次方案，已保留原战斗。')
        dev.resumed_live=page=='live'
        return True
    dev.log('已重登并找回原关卡，按已核实结算继续。')
    return False
