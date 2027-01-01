"""周回统一调度。旧版存档、只读检查、只换队和一键周回沿用相同的对外 API。"""
import contextlib
import hashlib
import json
import os
import time

import admission
import batchcfg
import bridge
import device
import diagnostics
import ds_recovery as ds
import feed_task
import launch_check
import navigation
import relaunch
import runner
import run_entry
import run_recovery
import stage_task
import stagegoals
import sortie
import task_wake
import stalled_game
from deskcfg import STATE as STORE
from device import require
from widget_control import RoundPause
from runstate import Action, Result, Run, Services, feed_message, segment

# 旧入口仍可独立调用，桌面端、诊断工具与已有用例不用改调用方式。
from run_entry import _entry_frame, can_claim
from feed_task import extra_count_for, require_extra_progress
from launch_check import _ZERO_MARKS, _off_nearby, empty_item


def verify_launch(dev, team):
    return launch_check.verify_launch(dev, team, clock=time)


def key(bundle):
    data=[bundle[k] for k in ('quest','steps','feeds')]
    if bundle.get('_session'):data.append(bundle['_session'])
    return hashlib.sha256(json.dumps(data,sort_keys=True,ensure_ascii=False,
                            separators=(',',':')).encode()).hexdigest()[:24]

def resume_info(bundle):
    path=STORE/(key(bundle)+'.json')
    if not path.exists():return {}
    row=json.loads(path.read_text('utf-8'))
    require(isinstance(row,dict) and row.get('plan')==key(bundle)
            and type(row.get('next')) is int and 1<=row['next']<=bundle['runs']+1
            and type(row.get('last')) is int and 1<=row['last']<=bundle['runs']
            and type(row.get('pending')) is bool
            and row.get('state') in ('ready','paused','running','uncertain','feeds','done'),
            '本地进度数据无效，请核对备份和游戏实际进度。')
    return row

def save(bundle,number,last,status,reason='',pending=False):
    STORE.mkdir(parents=True,exist_ok=True)
    plan=key(bundle)
    path=STORE/(plan+'.json')
    tmp=path.with_suffix('.tmp')
    row=dict(plan=plan,next=number,last=last,state=status,reason=reason,pending=pending,
             updated=time.strftime('%Y-%m-%d %H:%M:%S'))
    control=bundle.get('_pause_control')
    if status in ('paused','ready','uncertain') and bundle.get('_resume_fight')==number:
        # 包括重登中途关闭手帐，以及二次接管失败。不能把这一局当成未出击。
        status,pending='uncertain',True
        row.update(state=status,pending=True,battlePaused=True,unsettledBattle=True,resumeLogin=True)
    if status=='uncertain' and pending and control and control.battle_paused:
        row['battlePaused']=True
    if status=='uncertain' and pending and run_entry.can_claim(row,number):
        row['pauseDevice']=run_entry.pause_device(device.SERIAL)
    if status=='paused' and not pending and control and control.stopped and control.ap_list_paused:
        row['apListPaused']=True
    if status=='paused' and not pending and bundle.get('_resume_login')==number:
        row['resumeLogin']=True
    elif reason=='DeepSeek 回关超时，已保留进度。' and not row.get('unsettledBattle'):
        row['resumeLogin']=False
    if row.get('apListPaused') or row.get('battlePaused') or row.get('resumeLogin'):
        row['pauseDevice']=run_entry.pause_device(device.SERIAL)
    columns=bundle.get('_battle_columns')
    if pending and status=='uncertain' and columns and columns[0]<=number<=columns[1]:
        row['scoreOrder']=columns[2]
    with tmp.open('w',encoding='utf-8') as f:
        json.dump(row,f,ensure_ascii=False,indent=2)
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(path)

@contextlib.contextmanager
def exclusive():
    import msvcrt
    STORE.mkdir(parents=True,exist_ok=True)
    with (STORE/'task.lock').open('a+b') as f:
        if f.tell()==0:
            f.write(b'0')
            f.flush()
        f.seek(0)
        try:msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
        except OSError as exc:raise RuntimeError('另一窗口正在执行，请勿重复启动。') from exc
        try:yield
        finally:
            f.seek(0)
            msvcrt.locking(f.fileno(),msvcrt.LK_UNLCK,1)


def validate_config(cfg,*,allow_clear=False):
    import diagnostics
    diagnostics.detail('config',ap=bool(cfg.get('clearAP')),restart=bool(cfg.get('gameCrushRestart') or cfg.get('stuckRestart')))
    require(cfg.get('clearAP') in ((0,1) if allow_clear else (0,)),'无法确认 BBC 清空 AP 已关闭。')
    require(not cfg.get('gameCrushRestart') and not cfg.get('stuckRestart'),
            '请先在 BBC 关闭异常自动重启，避免识别失败后重复开战。')
    require(cfg.get('addFriend',0) in (0,1),'无法识别 BBC 的自动申请好友设置。')

def validate(cfg,*,initial=None):
    validate_config(cfg)
    settings=bridge.initial_settings(cfg,*initial) if initial else bridge.settings()
    apple=settings.get('apple_type')
    require(apple in ('gold','silver','blue','copper'),
            'BBC 补给未识别或选择了圣晶石，本次不会启动。')
    return apple

def refresh_apple(dev):
    # Only reconcile at handoff boundaries. AP confirmation keeps its own pinned choice.
    current=bridge.settings().get('apple_type')
    fruits=navigation.apguard.FRUIT
    require(current in fruits,'BBC 首选补给不是可用的苹果，请检查设置。')
    if current!=dev.refill_apple:
        require(bridge.settings().get('apple_type')==current,'BBC 首选苹果仍在变化，请检查设置。')
        dev.log(f'BBC 首选苹果已更新，后续回关使用{fruits[current]}。')
        dev.refill_apple=current

def after_batch(cfg):
    # BBC 首次开战会把前三个固定站位追加到 usedServant。
    cur=bridge.bbc_idle()
    require(bridge.same_config(cur,cfg),'BBC 配置在运行过程中发生变化。')
    return cur


def _preview(mode, bundle, step, dev, log, cancelled):
    cfg = dev.guard()
    if bundle.get('_script') and bridge.config_id(cfg) != bundle['_script']:
        raise RuntimeError('BBC 脚本已变化，请重新核对固定站位。')
    log('已连接本机 BBC 和模拟器，核对当前队伍。')
    check = mode == 'check'
    ctx = (contextlib.nullcontext(batchcfg.active(bundle, step, cfg)) if check
           else batchcfg.temporary(dev, bundle, step, cfg))
    with ctx as current:
        step.update(batchcfg.options(bundle, step, current))
        if check:
            step['_guard_cfg'] = cfg
        res = sortie.arrange(dev, bundle, step, current, log, cancelled, check=check)
    if not res['same']:
        return '当前队伍和规划有差异。只读检查未作改动。'
    return '队伍及礼装与本段匹配。未启动 BBC。'


def _connect(task: Run, startup_exit):
    cfg = bridge.bbc_idle() if startup_exit else task.dev.guard()
    bundle = task.bundle
    if bundle.get('_script') and bridge.config_id(cfg) != bundle['_script']:
        raise RuntimeError('BBC 脚本在确认后发生变化，请重新核对固定站位。')
    if cfg.get('clearAP') == 1:
        validate_config(cfg, allow_clear=True)
        require(not task.cancelled(), '已取消启动。')
        cfg = bridge.disable_clear_ap(cfg)
        if bundle.get('_script'):
            bundle['_script'] = bridge.config_id(cfg)
        task.log('已关闭 BBC 当前标签页的清空 AP，按本次设定局数停止。')
    task.use_config(cfg)
    apple = task.services.validate(cfg, initial=(task.cancelled, task.log))
    task.dev.refill_apple = apple
    if bundle.get('_end_on_cap'):
        task.log('BBC 自行停止后核实满绊目标，运行中仅记录实际结算。')
    if task.meter and task.meter.limit:
        strategy = '直接碎石' if task.meter.strategy == 'direct' else '全部苹果用完后碎石'
        task.log(f'{strategy}，本次最多 {task.meter.limit} 个，含补刷。BBC 按可用 AP 分批。')
    else:
        fallback = '允许使用其他苹果。' if cfg.get('allowOtherApple') in (1, True, '1') else '首选不可用时暂停。'
        task.log(f'BBC 负责连续出击和段内补给。换段优先使用{navigation.apguard.FRUIT[apple]}。' + fallback)


def _dispatch(task: Run, due: str) -> Result:
    diagnostics.phase('启动核对')
    startup_exit = ds.enabled() and relaunch.missing(task.dev)
    _connect(task, startup_exit)
    entry = run_entry.inspect_entry(task, startup_exit, due)
    result = run_entry.claim(task, entry, due)
    if result.terminal:
        return result
    if task.initial_assist or task.returned or task.end < task.last or due or task.manage or task.number > task.first:
        bridge.assist_ready()
    if due:
        if task.bundle.get('_resume_extra'):
            # 重连期间下一段脚本可能已经改变，先检查再切回梦火前的原队。
            current = batchcfg.active(task.bundle, task.step, task.cfg)
            batchcfg.options(task.bundle, task.step, current)
            task.select(task.first - 1, task.first - 1)
        with task.script():
            run_recovery.if_full(task)
            result = feed_task.feed_at(task, task.first - 1, True)
            if result.terminal:
                return result

    while task.number <= task.last:
        require(not task.cancelled(), '已请求暂停。')
        # 已核对的原战斗已经开局。重接 BBC 的准备阶段不能提前兑现「本局后暂停」。
        if not task.live_battle and task.bundle.get('_pause_control'):
            task.bundle['_pause_control'].boundary()
        diagnostics.phase('编队脚本')
        task.select(task.number, task.last)
        task.step['_ds_quest'] = task.dev.ds_quest
        task.log(f'准备第 {task.number} 至 {task.end} 局。')
        if ds.enabled() and relaunch.missing(task.dev):
            require(not task.meter or not task.meter.pending, '补给待核实，不重复提交。')
            relaunch.resume(task.dev, task.quest)
            task.returned = True
        if task.number > task.first:
            task.refresh()
        before=task.number
        try:
            with task.script():
                runner.targets(task.step, task.cfg)
                diagnostics.phase('回关与助战')
                task.preparing=not (task.in_battle or task.live_battle)
                result = run_entry.to_team(task, entry, due)
                if result.action is Action.NEXT:
                    result = stage_task.execute(task)
        except admission.OutOfPasses:
            raise
        except RuntimeError as exc:
            if not run_recovery.prepare_retry(task,before,exc):raise
            continue
        finally:
            task.preparing=False
        if result.terminal:
            return result
        if result.action is Action.RETRY:
            continue
        require(result.action is Action.NEXT, '当前任务状态不明确，请核对进度。')
    return Result(Action.FINISH, task.summary())


def run(mode, bundle, first, last, serial, log, cancelled, progress, ack=False, lanterns=None):
    """对外保持原入口。只读和只换队不进入自动执行、补给或梦火流程。"""
    from questguard import QuestRoute

    require(mode in ('auto', 'team', 'check') and type(first) is int and type(last) is int
            and 1 <= first <= last <= bundle['runs'], '请选择合法的局号范围。')
    require(bool(bridge.em.serial(serial)), '仅接受本机 ADB 地址或 emulator- 编号。')
    with exclusive():
        device.SERIAL = serial
        bridge.select_device(serial)
        dev = device.Device(log, cancelled)
        dev.save_training_level = bundle.get('_save_training_level') if mode=='auto' else None
        dev.supply = bundle.get('_supply')
        dev.ds_quest = bundle['quest'] if mode == 'auto' else None
        dev.route = QuestRoute(log)
        if mode != 'auto':
            step, _ = segment(bundle, first, last)
            step['_ce_session'] = {}
            with task_wake.scope(cancelled,log) if mode=='team' else contextlib.nullcontext():
                return _preview(mode, bundle, step, dev, log, cancelled)

        info = resume_info(bundle)
        if info and info.get('next')==first:dev._resume_number=first
        if info and (info['pending'] or info['state'] == 'running' or info['next'] != first):
            require(ack, '请核实存档、实际进度和梦火后使用「恢复」。')
        services = Services(save, after_batch, validate, verify_launch, refresh_apple)
        dev.recovery_policy=stalled_game.Policy.load()
        task = Run(bundle, first, last, dev, log, cancelled, progress, services, info, ack, lanterns)
        due = feed_task.due_on_start(task)
        if due and not lanterns:
            return feed_task.manual(task, due).message
        try:
            with task_wake.scope(cancelled,log,bundle.get('_pause_control')):
                return _dispatch(task, due).message
        except RoundPause as pause:
            # 已在发出开战指令前拦下，或已提交结算并确认 BBC 停止。
            # 保留主计划序号，补刷只算进 extras，不消耗下一段的局号。
            if task.number > task.last and not feed_message(bundle, task.number - 1):
                task.checkpoint('done')
                return task.summary()
            bundle['_pause_control'].stopped = True
            label = '已立即暂停' if pause.immediate else '已按预约暂停'
            msg = (f'{label}，下一局为第 {task.number} 局。' if task.number <= task.last
                   else '已到本次结束局，暂停后续梦火处理。')
            if bundle['_pause_control'].ap_list_paused:
                msg += '已保留行动力回复列表，继续时仅关闭列表，不确认补给。'
            task.checkpoint('paused', msg)
            return msg
        except run_entry.PauseDeviceMismatch:
            # 本次没有接管战斗、补给或推进局数，保留旧断点供切回原设备后继续。
            raise
        except Exception as exc:
            if (isinstance(exc, admission.OutOfPasses) and exc.won is None and not task.sent
                    and task.info.get('pending') and task.number == task.first):
                raise RuntimeError('风暴罐不足。已保留上次待核实的进度，请补充后再核对。') from exc
            if (isinstance(exc, admission.OutOfPasses) and not exc.review and not task.sent and not task.feeding
                    and not task.live_battle and not task.in_battle and not task.dev.bbc_active
                    and not (task.meter and task.meter.pending)
                    and task.bundle.get('_resume_fight') != task.number):
                msg = f'风暴罐不足，已暂停。第 {task.number} 局未出击，补充后请关闭游戏提示，从第 {task.number} 局继续。'
                task.checkpoint('paused', msg)
                return msg
            if task.bundle.get('_claim_bond') is True and task.number==task.first and not task.sent:
                # 补记核验失败时保留原始战斗断点，允许画面稳定后重试。
                raise
            # 接管前的取消没有改变原战斗。特别是刚点继续就又暂停时，
            # 入口可能还没有读到战斗画面，不能用普通 paused 覆盖原设备和未结算标记。
            if task.live_battle or (
                    not task.sent and not task.feeding and ack and not due
                    and info.get('battlePaused') is True and info.get('state') == 'uncertain'
                    and info.get('pending') and info.get('next') == first == task.number and task.cancelled()):
                raise RuntimeError(f'{exc} 未接管原战斗，原断点已保留。') from exc
            result = run_recovery.pause(task, exc)
            raise RuntimeError(result.message) from exc
