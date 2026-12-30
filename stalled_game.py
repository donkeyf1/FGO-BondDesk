"""本机周回超时检测。静止画面不等于安卓 ANR，所有权限默认为关闭。"""
from dataclasses import dataclass
import re
import time
import cv2
import bridge
import device
import diagnostics
import ds_recovery as ds
import relaunch
import resume_retry
import supply
import task_wake
from device import require


@dataclass(frozen=True)
class Policy:
    serial: str
    bbc: bool=False
    restart: bool=False
    minutes: int=8

    @classmethod
    def load(cls):
        opts=ds.recovery_options(ds.settings())
        return cls(bridge._SERIAL,opts['bbcTakeover'],opts['restartGame'],opts['stallMinutes'])

    def same_device(self):
        if not self.serial or self.serial!=bridge._SERIAL or self.serial!=bridge.em.serial(device.SERIAL):
            return False
        session=task_wake.session()
        if session is not None and session.binding:
            import mumu_wake
            return session.matches() and mumu_wake.is_suspended(session.binding) is False
        return True


@dataclass(frozen=True)
class Process:
    pid: int
    anr: bool


@dataclass(frozen=True)
class Ticket:
    process: Process
    fighting: bool
    won: int
    scene: str


class Interrupted(RuntimeError):
    def __init__(self,ticket,route):
        self.ticket=ticket
        self.won=ticket.won
        self.route=route
        super().__init__('本批已停止，等待续接已核实的原任务。')


def process_info(windows,processes):
    """只接受当前焦点和活动的主进程记录。不使用 lastanr、历史事件或同名前缀进程。"""
    pkg=re.escape(relaunch.PKG)
    focus=[line for line in windows.decode('utf-8','ignore').splitlines() if 'mCurrentFocus=' in line]
    if len(focus)!=1:return None
    dialog=bool(re.search(r'(?:Application|App) Not Responding:\s*'+pkg+r'(?=[\s}])',focus[0],re.I))
    if not dialog and not re.search(r'\s'+pkg+r'/',focus[0]):return None
    text=processes.decode('utf-8','ignore')
    # 每个 *APP* 块单独处理。不要从下一个进程、历史记录或系统应用借用无响应标志。
    parts=re.split(r'(?m)^\s*\*APP\*\s+',text)[1:]
    found=[]
    for part in parts:
        header,_,body=part.partition('\n')
        m=re.search(r'ProcessRecord\{[^{}\s]+\s+([1-9]\d{0,8}):'+pkg+r'/(?:u0a\d+|\d+)\}',header)
        if not m:continue
        body=re.split(r'(?mi)^\s*(?:ProcessRecord\{|Last ANR|ANR history|History #|\*PERS\*|\*CRASH\*)',body)[0]
        flags=re.findall(r'(?im)^\s*(?:[\w.]+=(?:true|false)\s+)*(?:m?notResponding)\s*=\s*(true|false)\b',body)
        if len(flags)>1 or (dialog and flags and flags[0].lower()=='false'):return None
        found.append(Process(int(m[1]),dialog or bool(flags and flags[0].lower()=='true')))
    return found[0] if len(found)==1 else None


def probe(dev):
    try:
        windows=dev.run('shell','dumpsys','window')
        processes=dev.run('shell','dumpsys','activity','processes',relaunch.PKG)
        return process_info(windows,processes)
    except (RuntimeError,OSError):
        if dev.cancelled():raise
        return None


def permitted(dev,control=None):
    meter=supply.meter(dev)
    return (not dev.cancelled() and not (control and control.mode)
            and not (meter and (meter.pending or meter.frame is not None)))


def same_status(status,need):
    settings=status.get('battle_settings') or {}
    return (status.get('device_running') is True and status.get('popup_queue_size')==0
            and settings.get('battle_type_index')==0 and str(settings.get('run_times'))==str(need))


class Detector:
    """每秒比较一次，同步检查图像、场景、局数和 BBC，长采样空白重新计时。"""
    def __init__(self,dev):
        policy=getattr(dev,'recovery_policy',None)
        self.policy=policy if isinstance(policy,Policy) and policy.bbc else None
        self.key=self.view=self.probe=self.battle=None
        self.last=self.since=0

    def review(self,dev,a,scene,now,status,batch,control):
        p=self.policy
        if not p or getattr(dev,'ds_batch',False) is not True:return
        tracker=batch.tracker
        need=tracker.limit-tracker.won
        if (scene not in ('battle','unknown','loading','disconnect') or need<=0 or
                not permitted(dev,control) or not same_status(status,need) or not dev.bbc_active
                or not isinstance(dev.expected,dict) or not dev.expected
                or tracker.hits or tracker.candidate or tracker.late_loot is not None
                or tracker.capped or batch.mismatch is not None or batch.reading
                or getattr(a,'shape',())!=(720,1280,3)):
            self.key=self.probe=None
            return
        key=(scene,tracker.won,tracker.fighting)
        if self.key==key and 0<=now-self.last<1:return
        gap=now-self.last
        self.last=now
        # 战斗动画持续变化时，不让待机动作和场景特效重置超时。
        # 进攻、选卡和宝具动画无可操作面板，回退到全画面检测，不能将它们误判为待机。
        battle=resume_retry.progress(a) if scene=='battle' else None
        view=None if battle is not None else cv2.resize(a[30:700,24:1256],(120,64),interpolation=cv2.INTER_AREA)
        if battle is not None:
            changed=not resume_retry.same_progress(self.battle,battle)
        else:
            changed=self.view is None or cv2.absdiff(view,self.view).mean()>3.5
        if self.key!=key or gap>15 or gap<0 or changed:
            self.key,self.view,self.battle,self.since,self.probe=key,view,battle,now,None
            return
        if now-self.since<60*p.minutes:return
        # 不从进程名或静止时间推断故障。连续两次本机检查，期间不发送截图。
        if not p.same_device() or Policy.load()!=p:
            self.key=None
            return
        process=probe(dev)
        if not process or (process.anr and not p.restart):
            self.key=None
            dev.log('BBC 长时间无进展，无法核实前台游戏或未允许重启，继续本机观察。')
            return
        if self.probe!=process:
            self.probe=process
            return
        try:
            cfg=bridge._request('get_config').get('config')
            fresh=bridge.state()
        except (RuntimeError,OSError):
            self.key=None
            return
        if (not isinstance(cfg,dict) or not bridge.same_config(cfg,dev.expected)
                or not same_status(fresh,need) or not permitted(dev,control) or not p.same_device()):
            self.key=None
            return
        return Ticket(process,tracker.fighting or scene=='battle',tracker.won,scene)


def handoff(dev,ticket,a,page,kind,control,attempt):
    """BBC 已经停止。所有后续判断都使用停止后读取的画面。"""
    import navigation,apguard
    p=dev.recovery_policy
    require(not dev.bbc_active and permitted(dev,control) and p.same_device() and Policy.load()==p,
            '超时后设备、补给或暂停状态变化，未继续操作。')
    idle=bridge.bbc_idle()
    require(isinstance(idle,dict) and bridge.same_config(idle,dev.expected),
            '停止后 BBC 编成已变化，未接管新脚本。')
    require(not apguard.panel(a),'超时后正在补给，未重复提交。')
    current=probe(dev)
    require(current and current.pid==ticket.process.pid,'前台进程已变化，未接管其他应用。')
    if current.anr:
        require(ticket.process==current and p.restart,'尚未连续确认游戏无响应，未强制重启。')
        raise Interrupted(ticket,'anr')
    if kind=='battle':raise Interrupted(ticket,'battle')
    if not ticket.fighting and kind=='unknown' and ticket.scene!='loading':
        if page=='confirm' or navigation.assist_page(a) or navigation.last_quest(a,dev.ds_quest):
            raise Interrupted(ticket,'route')
    require(attempt<3,'BBC 已停，暂未找回原画面，未重新出击。')
    if ticket.scene=='loading' and attempt==0:
        time.sleep(1)
        return
    require(ds.fallback(dev,a,'网络重连',cause='BBC 持续无进展，已核实停止，等待原战斗或关卡页面'),
            'BBC 已停，未确认可以继续原任务，未重新出击。')
    time.sleep(.65)


def idle_process(dev,control,*,during_bbc):
    p=getattr(dev,'recovery_policy',None)
    if (not isinstance(p,Policy) or not p.restart or (during_bbc and not p.bbc)
            or not permitted(dev,control) or dev.bbc_active or not p.same_device() or Policy.load()!=p):
        return
    check=probe(dev)
    if not check or not check.anr:return
    try:cfg=bridge.bbc_idle()
    except RuntimeError:return
    if (isinstance(dev.expected,dict) and dev.expected and isinstance(cfg,dict)
            and bridge.same_config(cfg,dev.expected) and permitted(dev,control) and not dev.bbc_active):
        return check


def restart(dev,identity,control,*,during_bbc):
    """仅处理当前实例持续报告的国服主进程 ANR，绝不重启模拟器或重发关闭命令。"""
    require(identity and identity.anr,'未确认安卓无响应，未重启游戏。')
    for step in range(2):
        if step:time.sleep(1.25)
        require(idle_process(dev,control,during_bbc=during_bbc)==identity,
                '游戏已恢复响应，或设备、权限和任务状态变化，未重启。')
    require(permitted(dev,control) and not dev.bbc_active,'已暂停或 BBC 重新接管。')
    dev.log('安卓连续确认国服 FGO 无响应，已保存断点，正在重启游戏。')
    diagnostics.detail('bbc',restart=True,working=False)
    dev.run('shell','am','force-stop',relaunch.PKG)
    for _ in range(20):
        require(permitted(dev,control) and not dev.bbc_active,'已暂停重启流程。')
        time.sleep(.5)
        if relaunch.on_launcher(dev):return
    raise RuntimeError('游戏关闭后未确认安卓桌面，未再次关闭或启动应用。')
