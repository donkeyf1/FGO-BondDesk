"""自动任务的只读恢复边界。以一次运行和一个本地模拟器实例为限。"""
from contextlib import contextmanager
from contextvars import ContextVar
import subprocess
import time


_session=ContextVar('bond_desk_wake',default=None)
_battle=ContextVar('bond_desk_battle_reader',default=False)

_BBC_READ=frozenset(('get_status','get_config','get_popups','get_ui_status','get_settings',
                     'bond_devices','bond_compat','bond_ember_status','bond_assist_status',
                     'bond_slots_status','bond_script_status'))


@contextmanager
def scope(cancelled,log,control=None):
    from watch import EmulatorWatch
    w=EmulatorWatch(lambda:not cancelled() and not (control and control.mode),log)
    w.generation=0
    token=_session.set(w)
    try:
        yield w
    finally:
        _session.reset(token)


@contextmanager
def battle():
    # 战斗观察循环需要保存恢复首帧，独占重读，不能在下层把此次恢复事件吃掉。
    token=_battle.set(True)
    try:yield
    finally:_battle.reset(token)


def session():
    return _session.get()


def current():
    w=session()
    if not _battle.get() and w is not None and w.binding:
        return w


def _read(fn,label,invalid):
    w=current()
    if not w:return fn()
    import bridge,frameio,mumu_wake
    for attempt in range(4):
        if attempt:
            if not w.allowed():raise RuntimeError('恢复已取消或设备变化，未重试操作。')
            time.sleep((.28,.6,1.2)[attempt-1])
            if not w.allowed():raise RuntimeError('恢复已取消或设备变化，未重试操作。')
        try:
            value=fn()
        except (OSError,subprocess.SubprocessError,bridge.ReadInterrupted,bridge.DeviceUnavailable,frameio.CaptureError) as exc:
            if isinstance(exc,frameio.CaptureError) and exc.attempts[-1].outcome=='尺寸不符':raise
            if attempt==3 or not (w.pending or w.probe()):raise
        else:
            if not invalid(value):
                if w.pending:
                    if not w.allowed() or mumu_wake.is_suspended(w.binding) is not False:
                        raise RuntimeError('模拟器恢复后无法确认原实例，未继续操作。')
                    w.pending=False
                    w.generation+=1
                    w.log(f'MuMu 已恢复，已重新读取{label}，继续原步骤。')
                    import widget_events
                    widget_events.observe(device='已恢复')
                return value
            if attempt==3 or not (w.pending or w.probe()):return value


def bbc(command,fn):
    if command not in _BBC_READ:
        w=current()
        # 仍允许停止本批、维持或归还临时配置，绝不在等待恢复时开始一项新操作。
        if w and w.pending and command not in ('stop_battle','bond_assist_stop','bond_ember_stop',
                'bond_slots_release','bond_slots_touch','bond_script_touch','bond_script_release'):
            raise RuntimeError('模拟器尚未恢复，未向 BBC 发送新操作。')
        return fn()
    def unavailable(r):
        return (command=='get_status' and isinstance(r,dict) and
                (r.get('ready') is False or r.get('device_available') is False))
    return _read(fn,'BBC 状态',unavailable)


def adb(args,fn):
    import frameio
    if args in frameio.COMMANDS.values():
        return _read(fn,'游戏画面',lambda b:not b)
    if (args in (frameio.FOCUS,('shell','ps','-A'),('shell','dumpsys','activity','processes','com.bilibili.fatego'))
            or args[:4]==('shell','cmd','package','resolve-activity')):
        return _read(fn,'模拟器状态',lambda b:not b)
    w=current()
    if w and w.pending:
        raise RuntimeError('模拟器尚未恢复，未发送操作。')
    return fn()


def frame(fn):
    return _read(fn,'游戏画面',lambda pair:False)


def before_input(dev,args):
    w=current()
    if not w:return
    if w.pending:
        raise RuntimeError('模拟器尚未恢复，未发送输入。')
    if not w.generation or w.generation==getattr(dev,'_seen_wake',0):return
    # 在前台或 BBC 查询期间解挂的，不能拿解挂前的图直接点。只复查，不补发旧指令。
    import cv2
    old=getattr(dev,'_seen_view',None)
    if old is None:raise RuntimeError('模拟器刚恢复，尚无该页面的参照画面，未发送输入。')
    fresh=dev.peek()[1]
    changed=cv2.absdiff(old,fresh)
    if changed.mean()>8:raise RuntimeError('模拟器恢复后页面已变化，未沿用旧坐标。')
    if len(args)>=5 and args[2] in ('tap','swipe'):
        x,y=map(int,args[3:5])
        area=changed[max(0,y-28):y+29,max(0,x-70):x+71]
        if not area.size or area.mean()>10:
            raise RuntimeError('模拟器恢复后按钮已变化，未沿用旧坐标。')
