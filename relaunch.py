"""国服 FGO 进程退出时的冷启动。只在自动任务、已启用异常恢复、安卓桌面时接管。"""
import re,time
import cv2,numpy as np
import widget_events
from device import require
PKG='com.bilibili.fatego'
class Exited(RuntimeError):
    def __init__(self,won):
        super().__init__('国服进程已退出，等待恢复。')
        self.won=won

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

def open_game(dev):
    import ds_recovery as ds
    for retry in range(2):
        require(ds.enabled() and not dev.cancelled(),'已取消闪退恢复。')
        if focus(dev)==PKG:return
        require(on_launcher(dev),'模拟器已切换应用或游戏仍在运行，未接管。')
        out=dev.run('shell','cmd','package','resolve-activity','--brief','-a','android.intent.action.MAIN','-c','android.intent.category.LAUNCHER',PKG)
        hits=re.findall(rb'(?m)^com\.bilibili\.fatego/[\w.$]+\s*$',out)
        require(len(hits)==1,'找不到国服 FGO 启动入口。')
        dev.log(f'检测到游戏退出，从安卓桌面重新启动国服 FGO（{retry+1}/2）。')
        dev.run('shell','am','start','-f','0x10200000','-a','android.intent.action.MAIN','-c','android.intent.category.LAUNCHER','-n',hits[0].strip().decode('ascii'))
        ticks=0
        for _ in range(32):
            require(not dev.cancelled(),'已取消恢复。')
            time.sleep(.75)
            ticks=ticks+1 if focus(dev)==PKG else 0
            if ticks>=5:return
    raise RuntimeError('两次启动后仍未进入国服 FGO。')

def known(a,quest):
    import navigation as nav,ds_recovery as ds
    if a.shape!=(720,1280,3):return None
    def hit(name,rect,score=.89):
        return nav.search(a,rect,nav.REF['reboot_'+name])[0]>=score
    if hit('start',(466,631,820,710),.83) and a[484:600,150:1070].mean()<70:
        return '加载完成',(640,670)
    if hit('title',(239,282,1042,392)) and hit('servers',(1060,534,1275,609),.83):
        return '标题页',(640,542)
    if hit('notice',(517,0,762,74)) and hit('noticeX',(1203,0,1280,85)):
        return '游戏公告',(1246,35)
    if hit('friend',(511,0,760,85)) and hit('friendClose',(191,575,360,657)):
        return '友情点数',(272,619)
    if hit('help',(1,131,186,226)) and hit('helpX',(1190,0,1280,88)):
        return '游玩指引',(1241,39)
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
    dev.log(f'游戏恢复 · {label} ({x},{y})')
    dev.run('shell','input','tap',x,y)
    time.sleep(8 if label=='标题页' else 1.65)
    return True

def battle_prompt(a):
    """国服仅限「尚在战斗中」原战续接，绝不点击不进入或付费复活。"""
    import navigation as nav
    if a.shape!=(720,1280,3):return False
    return all(nav.search(a,box,nav.REF['reboot_continue'+part])[0]>.94 for part,box in [
        ('Text',(380,272,900,403)),('Yes',(740,511,940,595)),('No',(340,510,537,595))])

def can_resume(info,number):
    return bool(info and info.get('next')==number and info.get('state')=='paused'
                and not info.get('pending') and info.get('reason','').startswith(
                    ('游戏退出，准备恢复','重登超时，可能需要登录','战斗中断，等待续接')))

@widget_events.scoped(None)
def enter_battle(dev):
    import ds_recovery as ds,resultvision as rv
    # 让游戏先自行跳转；只有持续停在同一续战页才向 DS 请求操作。
    until=time.monotonic()+5
    while time.monotonic()<until:
        require(not dev.cancelled() and ds.enabled(),'已暂停恢复。')
        time.sleep(.5)
    dev.guard()
    a=dev.snap()[1]
    require(battle_prompt(a),'战斗提示已变化，请核实。')
    answer=ds.advise(dev,a,'中断战斗',dev.ds_quest)
    x,y=answer.get('x'),answer.get('y')
    require(answer.get('action')=='resume' and type(x)==type(y)==int and 743<=x<=933 and 531<=y<=573,
            'DeepSeek 未能确定继续原战斗的入口，保留现场。')
    for i in range(2):
        dev.guard()
        require(ds.enabled() and not dev.cancelled() and battle_prompt(dev.snap()[1]),'续战提示已变化，未点击。')
        if not i:time.sleep(.42)
    dev.guard()
    require(not dev.cancelled(),'已取消恢复。')
    dev.log(f'DeepSeek 执行 · 进入未结算战斗 ({x},{y})，不重新出击。')
    dev.run('shell','input','tap',x,y)
    until=time.monotonic()+125
    while time.monotonic()<until:
        require(not dev.cancelled() and ds.enabled(),'已暂停恢复。')
        time.sleep(.7)
        if focus(dev)!=PKG:continue
        if rv.detect_frame(dev.snap()[1])['kind']=='battle':
            dev.guard()
            dev.log('已返回战斗，交还原 BBC 脚本。')
            return
    raise RuntimeError('未看到原战斗界面，未重新开战。')

def lobby(dev,quest):
    import navigation as nav,ds_recovery as ds
    deadline=time.monotonic()+210
    seen={};unknown=0
    check_at=time.monotonic()+12
    while time.monotonic()<deadline:
        require(ds.enabled() and not dev.cancelled(),'已取消游戏恢复。')
        if focus(dev)!=PKG:
            time.sleep(.7);continue
        a=dev.snap()[1]
        if a.std()<10:
            if time.monotonic()>=check_at+20:break
            time.sleep(.8);continue
        if battle_prompt(a):return 'battle'
        action=known(a,quest)
        if action:
            step=action[0]
            require(seen.get(step,0)<3,'登录页面反复出现，请核对游戏。')
            if click_known(dev,quest,a) and focus(dev)==PKG:
                seen[step]=seen.get(step,0)+1
            unknown=0
            check_at=time.monotonic()+(30 if step=='标题页' else 12)
            continue
        if nav.last_quest(a,quest) or nav.search(a,(1145,0,1280,78),nav.REF['reboot_home'])[0]>.84:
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
    if lobby(dev,quest)=='battle':
        require(allow_battle,'有未完成的战斗，无法对应本次方案，已保留原战斗。')
        return True
    if ds.recover(dev,quest,stage='闪退重登回关')=='battle':
        require(allow_battle,'有未完成的战斗，无法对应本次方案，已保留原战斗。')
        return True
    dev.log('已重登并找回原关卡，按已核实结算继续。')
    return False
