"""把确认过的中断转成具体恢复任务。未知异常只落盘，不重发可能已执行的操作。"""
import bridge
import diagnostics
import ds_recovery as ds
import embers
import overflow
import relaunch
import watch
from device import require
import widget_events
from runstate import Interrupt, Run, Result, Action, NEXT, RETRY, SKIP


def cleanup(run: Run) -> Result:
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
    with widget_events.scoped('ember'):
        embers.handle(run.dev, run.bundle, run.step, run.cfg)
    if not run.feeding:
        run.checkpoint('ready')
    return NEXT


def if_full(run: Run) -> Result:
    if run.manage and overflow.detect(run.dev.snap()[1]):
        return cleanup(run)
    return SKIP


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
    run.checkpoint('paused', '游戏退出，准备恢复。' if crash else '支援已失效，正在恢复未结算局。')
    tries = run.recoveries.get(run.number, 0) + 1
    run.recoveries[run.number] = tries
    require(tries <= 3, '同一局反复闪退，保留进度。' if crash else '同一局支援已连续失效，暂停重试。')
    if crash:
        require(not run.meter or not run.meter.pending, '闪退前的补给结果待核实，未重复操作。')
        run.in_battle = relaunch.resume(run.dev, run.quest, allow_battle=True)
        run.last_team = team if run.in_battle else None
    else:
        run.log(f'第 {run.number} 局支援失效，DeepSeek 回关 {tries}/3。')
        ds.recover(run.dev, run.quest)
    run.checkpoint('ready')
    run.initial_assist = False
    run.returned = True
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
