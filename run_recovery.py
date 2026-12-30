"""把确认过的中断转成具体恢复任务。未知异常只落盘，不重发可能已执行的操作。"""
import time
import bridge
import diagnostics
import ds_recovery as ds
import embers
import overflow
import relaunch
import stalled_game
import watch
from device import require
import widget_events
from runstate import Interrupt, Run, Result, Action, NEXT, RETRY, SKIP


def cleanup(run: Run) -> Result:
    run.preparing=False
    diagnostics.phase('满仓处理')
    require(run.manage, '检测到从者满仓。请手动清理，或配置种火处理后继续。')
    mark = (run.number, run.extra_count)
    require(run.cleaned_at != mark, '同一局再次出现满仓，已停止重复处理，请人工核对容量。')
    require(not run.cancelled() and not bridge.state()['device_running'], 'BBC 尚未停止或已请求暂停。')
    if run.feeding:
        run.checkpoint('feeds', '补刷时满仓，正在清理种火。', True)
    else:
        run.checkpoint('paused', '准备处理种火，请核对容量后从未结算局继续。')
    run.cleaned_at = mark
    with widget_events.scoped('ember',keep_on_error=True):
        embers.handle(run.dev, run.bundle, run.step, run.cfg)
    if not run.feeding:
        run.checkpoint('ready')
    return NEXT


def if_full(run: Run) -> Result:
    if run.manage and overflow.detect(run.dev.snap()[1]):
        return cleanup(run)
    return SKIP


def _attempt(run):
    count=run.recoveries.get(run.number,0)+1
    require(count<=3,'同一局已恢复 3 次，保留原断点，未反复重启。')
    run.recoveries[run.number]=count
    return count


def resume_game(run,*,allow_battle,acknowledged=False):
    """保留原战斗的所有权，仅原批次允许将重登中的结算交回分段处理。"""
    dev=run.dev
    fighting=run.bundle.get('_resume_fight')==run.number
    dev.watch_interrupted_fight=bool(allow_battle and fighting)
    dev.resumed_live=False
    try:
        run.in_battle=relaunch.resume(dev,run.quest,allow_battle=allow_battle)
    finally:
        dev.watch_interrupted_fight=False
    run.live_battle=bool(run.in_battle and dev.resumed_live is True)
    if run.in_battle:
        run.bundle['_resume_fight']=run.number
        return
    require(not fighting or acknowledged,
            f'第 {run.number} 局已进入战斗，重登后未见原战斗续接提示或结算。已保留断点，未再次出击。请核对本局进度后恢复。')
    run.bundle.pop('_resume_login',None)


def _restart(run,identity,*,during_bbc,fighting):
    dev=run.dev
    control=run.bundle.get('_pause_control')
    diagnostics.phase('游戏无响应恢复')
    if during_bbc:run.bundle['_resume_login']=run.number
    if fighting:run.bundle['_resume_fight']=run.number
    run.checkpoint('paused','战斗中断，等待续接。' if fighting else '游戏退出，准备恢复。')
    stalled_game.restart(dev,identity,control,during_bbc=during_bbc)
    require(stalled_game.permitted(dev,control) and not bridge.state()['device_running'],
            'BBC 已接管或玩家已请求暂停，未重登。')
    run.ce_session.clear()
    resume_game(run,allow_battle=during_bbc)


def preflight_anr(run,before):
    """只恢复本局出击前的导航、换队或装备。消费、提交及结算中断有各自的断点。"""
    if (not run.preparing or run.sent or run.feeding or run.live_battle or run.in_battle
            or run.number!=before or run.cleaned_at==(run.number,run.extra_count)
            or run.cancelled() or run.dev.bbc_active):
        return False
    identity=stalled_game.idle_process(run.dev,run.bundle.get('_pause_control'),during_bbc=False)
    if not identity:return False
    run.preparing=False
    attempt=_attempt(run)
    run.log(f'第 {run.number} 局准备时安卓报告游戏无响应，恢复 {attempt}/3。')
    _restart(run,identity,during_bbc=False,fighting=False)
    run.initial_assist=False
    run.returned=True
    run.last_team=None
    run.checkpoint('ready')
    widget_events.pulse(recovered=True)
    return True


# 仅由出击前导航、助战和编队的短时画面异常进入。配置错误、库存、提交回执均不在此处重试。
_PREP_TIMING=('卡面或列表仍在移动','卡片列表仍在移动','礼装预览仍在移动',
              '未识别预期界面','未返回队伍确认页','未识别队伍确认页',
              '已看到牵绊徽章，未采到稳定','BBC 选择助战后未能确认队伍页',
              '换段时未能确认结算','模拟器前台不是国服 FGO')


def prep_page(run,frame):
    import navigation
    _,image,page=frame
    if page=='confirm':return 'confirm'
    if page or getattr(image,'shape',None)!=(720,1280,3):return ''
    if navigation.apguard.panel(image) or watch.rv.detect_frame(image)['kind']!='unknown':return ''
    if navigation.assist_page(image):return 'assist'
    if navigation.last_quest(image,run.quest):return 'list'
    return ''


def prepare_retry(run,before,exc):
    """先检查原游戏进程和本地页面，场景不明时只允许 AI 做非消费导航。"""
    control=run.bundle.get('_pause_control')
    dev=run.dev
    def eligible():
        return (run.preparing and not run.sent and not run.feeding and not run.in_battle
                and not run.live_battle and not dev.bbc_active and before==run.number
                and run.bundle.get('_resume_fight')!=before and run.cleaned_at!=(before,run.extra_count)
                and stalled_game.permitted(dev,control))
    if not eligible() or run.recoveries.get(before,0)>=3:return False
    text=str(exc)
    if not (text.startswith(_PREP_TIMING) or (text.startswith('第 ') and '位从者卡面持续变化' in text)
            or ('秒未稳定，已检查' in text and text.startswith(('御主','服装','目标御主服')))):
        return preflight_anr(run,before) if text.startswith(('截图失败','游戏前台无响应','无法访问 模拟器设备')) else False
    if preflight_anr(run,before):return True
    def available():
        if not eligible():return False
        status=bridge.state()
        return status.get('device_running') is False and not status.get('popup_queue_size')
    if not available():return False
    def read():
        if not available():return None
        dev.guard()
        frame=dev.snap()
        return frame if eligible() else None
    if ds.enabled() and relaunch.missing(dev):
        attempt=_attempt(run)
        run.log(f'第 {before} 局准备期间游戏退出，重登原关卡 {attempt}/3。')
        run.checkpoint('paused','出击前游戏退出，准备回关。')
        resume_game(run,allow_battle=False)
    else:
        attempt=_attempt(run)
    current=read()
    if not current:return False
    diagnostics.incident('出击前恢复 · '+text,current[1])
    run.log(f'第 {before} 局出击前画面中断，重新定位 {attempt}/3。原因 · {text}')
    page=prep_page(run,current)
    for _ in range(2):
        if page:break
        time.sleep(.32)
        current=read()
        if not current:return False
        page=prep_page(run,current)
    if not page:
        if not ds.enabled() or not available() or text.startswith(('未识别预期界面','换段时未能确认结算')):return False
        if not ds.fallback(dev,current[1],'出击前恢复',ready=lambda f:bool(prep_page(run,f)),cause=text):
            return False
        current=read()
        if not current:return False
        page=prep_page(run,current)
    if not page:return False
    time.sleep(.22)
    checked=read()
    if not checked or prep_page(run,checked)!=page or not available():return False
    run.prepared_route=page
    run.initial_assist=run.returned=False
    run.last_team=None
    run.ce_session.clear()
    run.checkpoint('ready')
    title={'confirm':'队伍确认页','assist':'助战页','list':'原关卡列表'}[page]
    diagnostics.incident('出击前已恢复 · '+title,checked[1])
    diagnostics.ds_end('resolved','已回到'+title)
    run.log(f'已回到{title}，从第 {before} 局重新核对编队，不增加局数。')
    widget_events.pulse(recovered=True)
    return True


def stalled(run,signal,team):
    """临时站位已释放。从原战斗、原续战提示或原关卡返回，不把接管算成结算。"""
    dev=run.dev
    ticket=signal.ticket
    control=run.bundle.get('_pause_control')
    require(stalled_game.permitted(dev,control) and not dev.bbc_active and not run.feeding
            and not bridge.state()['device_running'],'已暂停、补给待核实或 BBC 仍在运行。')
    attempt=_attempt(run)
    run.log(f'第 {run.number} 局超时恢复 {attempt}/3，未增加结算局数。')
    dev.expected=run.cfg
    diagnostics.phase('超时接管')
    if signal.route=='anr':
        _restart(run,ticket.process,during_bbc=True,fighting=ticket.fighting)
    else:
        dev.guard()
        _,image,page=dev.snap()
        if signal.route=='battle':
            require(watch.rv.detect_frame(image)['kind']=='battle','原战斗画面已变化，未重新出击。')
            run.in_battle=run.live_battle=True
        else:
            import navigation
            require(signal.route=='route' and not ticket.fighting and
                    (page=='confirm' or navigation.assist_page(image) or navigation.last_quest(image,run.quest)),
                    '无法重新确认原关卡，未重新出击。')
    run.last_team=team if run.in_battle else None
    run.initial_assist=False
    run.returned=not run.in_battle
    if run.in_battle:
        run.checkpoint('paused','战斗中断，等待续接。')
    else:
        run.checkpoint('ready')
    widget_events.pulse(recovered=True)
    return RETRY


def recover(run: Run, reason: Interrupt, team: dict) -> Result:
    """调用方已核对结算序号，且临时站位已释放。段末满仓仍需处理该段梦火。"""
    if reason is Interrupt.FULL:
        cleanup(run)
        run.returned = True
        return RETRY if run.number <= run.end else NEXT

    require(reason in (Interrupt.EXIT, Interrupt.SUPPORT), '无法确认恢复步骤。')
    require(not run.cancelled(), '已请求暂停。')
    run.dev.expected = run.cfg
    crash = reason is Interrupt.EXIT
    diagnostics.phase('闪退恢复' if crash else '支援恢复')
    if crash:run.bundle['_resume_login']=run.number
    run.checkpoint('paused', '游戏退出，准备恢复。' if crash else '支援已失效，正在恢复未结算局。')
    tries = run.recoveries.get(run.number, 0) + 1
    run.recoveries[run.number] = tries
    require(tries <= 3, '同一局反复闪退，保留进度。' if crash else '同一局支援已连续失效，暂停重试。')
    if crash:
        require(not run.meter or not run.meter.pending, '闪退前的补给结果待核实，未重复操作。')
        run.ce_session.clear()
        resume_game(run,allow_battle=True)
        run.last_team = team if run.in_battle else None
    else:
        run.log(f'第 {run.number} 局支援失效，DeepSeek 回关 {tries}/3。')
        run.ce_session.clear()
        ds.recover(run.dev, dict(run.quest, _pending_run=run.number))
    if run.in_battle:
        run.checkpoint('paused','战斗中断，等待续接。')
    else:
        run.checkpoint('ready')
    widget_events.pulse(recovered=True)
    run.initial_assist = False
    run.returned = not run.in_battle
    return RETRY


def pause(run: Run, exc: Exception) -> Result:
    """只在最外层转换异常，保留原始调用栈供报错日志使用。"""
    msg = str(exc) or '程序异常，请核对进度。'
    if isinstance(exc, watch.SupportLost) and exc.clear:
        run.sent = False
        msg += f'保留已核实的结算，第 {run.number} 局未计入。'
    if run.sent:
        msg += ' 请确认 BBC 已停止，并核实本次实际结算局数。'
    if run.feeding:
        msg += ' 请核实本时点已开放的等级。尚未提交时，可回到原关卡列表并开启自动梦火，从第 {0} 局恢复。已手动完成本时点全部开放时，请关闭自动梦火再恢复。'.format(run.number)
    status = 'feeds' if run.feeding else 'uncertain' if run.sent else 'paused'
    run.checkpoint(status, msg, run.sent or run.feeding)
    return Result(Action.PAUSE, msg)
