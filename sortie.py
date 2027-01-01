"""公用出击入口。普通批次和梦火补刷共用编队、临时站位、道具核对与 BBC 交接。"""
from dataclasses import dataclass, field
from typing import Callable, Any

import admission
import bridge
import diagnostics
import ds_recovery as ds
import overflow
import relaunch
import runner
import stagegoals
import watch
import stalled_game
import teapot
import widget_events
from device import require
from runstate import Interrupt, Run


@dataclass
class Batch:
    team: dict
    count: int
    order: list
    commit: Callable
    detector: Any = None
    flags: dict = field(default_factory=dict)
    prior: dict = field(default_factory=dict)
    extra: bool = False
    update_scores: Callable | None = None
    resume_frame: dict | None = field(default=None, init=False)


@dataclass(frozen=True)
class Report:
    count: int
    tracker: Any = None
    interruption: Interrupt | None = None
    stalled: stalled_game.Interrupted | None = None


def arrange(dev, bundle, step, cfg, log, cancelled, *, check=False, extra=False):
    """只读检查、只换队和实际出击都调用此入口。"""
    if not check:
        widget_events.phase('team')
    team = runner.prepare(step, cfg, log, cancelled, apply=not check)
    if not check:
        require(team['same'], '补刷队伍或礼装不符。' if extra else '队伍或礼装不符。')
        if bundle.get('_auto_master'):
            diagnostics.phase('御主装备')
            dev.expected = cfg
            runner.gear.master(dev, cfg)
    return team


def prepare(run: Run, *, extra=False):
    if run.in_battle:
        require(not extra, '续接原战斗时不能补刷。')
        # 已出击的战斗只能续接，不能重新调位或更换装备。
        slots, _, support = runner.targets(run.step, run.cfg)
        return run.last_team or dict(slots=slots, support=support, target_ids=[s['id'] for s in slots])
    return arrange(run.dev, run.bundle, run.step, run.cfg, run.log, run.cancelled, extra=extra)


def _preflight(run: Run, batch: Batch, count: int):
    dev, team = run.dev, batch.team
    batch.resume_frame = None
    team.update(teapot.directive(run.step, count, extra=batch.extra,
                                allowed=run.bundle.get('_allow_items', False)))
    run.log(bridge.set_count(count))
    if run.in_battle:
        run.services.refresh_apple(dev)
        if run.live_battle:
            import resume_retry
            game=dev.snap()[1]
            frame = watch.rv.detect_frame(game)
            require(frame['kind']=='battle', '战斗状态已变化，未重新出击。')
            batch.resume_frame = dict(frame,_panel=resume_retry.panel(game))
        else:
            run.checkpoint('paused', '战斗中断，等待续接。')
            seen=relaunch.enter_battle(dev)
            if isinstance(seen,dict) and seen.get('kind')=='battle':
                batch.resume_frame=seen
        run.in_battle = False
        run.bundle.pop('_resume_login',None)
    else:
        run.services.verify_launch(dev, team)
    run.services.refresh_apple(dev)
    require(not run.cancelled(), '已暂停。' if batch.extra else '已取消。')


def _observe(run: Run, batch: Batch, count: int):
    run.preparing=False
    if batch.team.get('target_ids'):
        widget_events.observe(team=tuple(batch.team['target_ids']))
    widget_events.phase('running')
    diagnostics.phase('梦火前补刷' if batch.extra else '战斗与结算')
    start = run.number
    extra_before = run.extra_count
    options = dict(order=batch.order, detector=batch.detector, manage_full=run.manage)
    if batch.update_scores is not None:
        options['update_scores'] = batch.update_scores
    if run.bundle.get('_pause_control'):
        options['control'] = run.bundle['_pause_control']
    base = run.quest.get('bond')
    if batch.extra:
        run.checkpoint('feeds', '正在补刷，请核实实际战果后继续。', True)
    else:
        slots = run.step['slots']
        if not (run.bundle.get('_scores') and sum(bool(s.get('id')) for s in slots) == 5
                and sum(s.get('name') == '助战' for s in slots) == 1):
            base = None
        # 补记时 BBC 可能已经还原脚本。保留出击时的五列顺序，不能按当前脚本猜。
        run.bundle['_battle_columns'] = (start, start + count - 1, batch.order) if run.bundle.get('_scores') else None
        options.update(prior=batch.prior, custom_runs=bool(run.bundle.get('_strict_slots')))
        if batch.resume_frame is not None:
            # 保留原断点，直到 BBC 已经核对脚本和次数、即将发送接管指令。
            def on_resume():
                run.checkpoint('running', '正在接续原战斗，请核对实际战果。', True)
                run.live_battle = False
                return batch.resume_frame
            options['on_resume'] = on_resume
        else:
            run.checkpoint('running', '已准备启动 BBC，请核对实际战果。', True)

    record = run.bundle.get('_record_level')
    levels = None
    if callable(record):
        levels = stagegoals.LevelRecorder(run.step, start, batch.extra, record, run.log)
        options['levels'] = levels
    run.sent = True
    if not batch.extra:
        run.dev.ds_batch = True
    try:
        tracker = watch.launch(run.dev, count, run.log, batch.commit, run.cancelled,
                               score_base=base, **options)
        result = Report(count, tracker)
    except admission.OutOfPasses as exc:
        recorded = run.extra_count - extra_before if batch.extra else run.number - start
        if exc.review:
            raise
        if exc.won != recorded or bridge.state()['device_running']:
            raise admission.OutOfPasses(review='本批结算或 BBC 状态不一致。') from exc
        run.sent = False
        raise
    except (overflow.Full, relaunch.Exited, ds.Lost, stalled_game.Interrupted) as exc:
        if batch.extra:
            if not isinstance(exc, overflow.Full):
                raise  # 补刷未完成时保留梦火断点，不启动新的普通批次
            require(exc.won == run.extra_count - extra_before, '补刷满仓时局数不符。')
            reason = Interrupt.FULL
        else:
            if isinstance(exc, stalled_game.Interrupted):
                reason,error=Interrupt.STALL,'超时接管时局数或 BBC 状态不明。'
            elif isinstance(exc, relaunch.Exited):
                reason, error = Interrupt.EXIT, '闪退时结算或 BBC 状态不明。'
            elif isinstance(exc, ds.Lost):
                reason, error = Interrupt.SUPPORT, '无法核对支援失效时的局数。'
            else:
                reason, error = Interrupt.FULL, '满仓时局数或 BBC 状态不确定。'
            require(start + exc.won == run.number and not bridge.state()['device_running'], error)
            if ((reason is Interrupt.EXIT and exc.fighting) or
                    (reason is Interrupt.STALL and exc.ticket.fighting)):
                run.bundle['_resume_fight']=run.number
            run.sent = False
        result = Report(count, interruption=reason,stalled=exc if reason is Interrupt.STALL else None)
    finally:
        if not batch.extra:
            run.dev.ds_batch = False
        if levels is not None:
            levels.close()

    if batch.extra:
        if result.interruption is None:
            require(0 < tracker.won <= count and run.extra_count - extra_before == tracker.won
                    and (tracker.won == count or tracker.capped or getattr(tracker, 'needs_cap_check', False)),
                    '补刷局没有完整结算。')
        require(not bridge.state()['device_running'], '补刷后 BBC 未停止。')
        run.sent = False
    return result


def launch(run: Run, batch: Batch) -> Report:
    """仅在临时站位生效时启动。退出作用域、还原 BBC 后，调度器才能处理异常。"""
    diagnostics.phase('出击准备')
    changes = runner.sync_names(run.step, run.cfg, batch.team.get('slots'))
    with bridge.temporary_team(run.dev, run.cfg, changes, **batch.flags):
        run.services.validate(run.dev.guard())
        count = batch.count
        # 补刷需先按 NEXT 和预算算出批次，避免重复扣减可用 AP。
        if not batch.extra and run.meter:
            count = run.meter.batch(count)
        require(1 <= count <= batch.count, '本批可执行局数无效。')
        _preflight(run, batch, count)
        return _observe(run, batch, count)
