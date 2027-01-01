"""按战斗、结算的先后顺序记账。BBC 运行期间只在指定的停滞场景接管。"""
import time
import admission
import bridge
import frameio
import task_wake
import stalled_game
import overflow
import resultvision as rv
import resume_retry
import widget_events
from widget_control import RoundPause
from device import require
from battle_rewards import BattleRewards, RewardResult
# Evidence、Handoff 和 confirms_gap 仍从 watch 导出，便于旧流程和回放复用。
from settlement import Evidence, Handoff, Settlement, confirms_gap, overflow_clear as _overflow_clear


class SupportLost(RuntimeError):
    """游戏明确拒绝本次助战。保留游戏原提示，不在此处做点击或启动重试。"""
    def __init__(self,clear):
        self.clear=clear
        super().__init__('该支援角色不存在，周回已暂停。请手动选择新助战后再继续。')

def stop_owned(log):
    try:
        bridge.stop()
        for i in range(15):
            if not bridge.state()['device_running']:return
            time.sleep(.24)
    except Exception as exc:
        log(f'BBC 停止指令返回异常，{exc}')
    raise RuntimeError('未能确认 BBC 已停止！请立即查看 BBC 并手动停止。')

@task_wake.battle()
def observe(read, cancelled, log, label, *, wake=None):
    """只重试独立的读取操作。发送启动、补给、提交和记账永不重放。"""
    for attempt in range(6):
        try:
            value=read()
        except (bridge.ReadInterrupted,frameio.CaptureError,bridge.DeviceUnavailable) as exc:
            if isinstance(exc,bridge.DeviceUnavailable) and (not wake or not wake.binding):
                raise
            if isinstance(exc,frameio.CaptureError):widget_events.observe(device='截图异常')
            else:widget_events.observe(bbc='通信异常')
            if (attempt==5 or cancelled() or
                    isinstance(exc,frameio.CaptureError) and exc.attempts[-1].outcome=='尺寸不符'):
                raise
            if not attempt:log(f'{label}短暂中断，正在重新读取，BBC 继续执行。')
            if wake and (attempt or isinstance(exc,frameio.CaptureError)):
                wake.probe()
            time.sleep(min(2,.35*(attempt+1)))
            require(not cancelled(),'已请求暂停。')
        else:
            if attempt:log(f'{label}已恢复，继续本批。')
            return value


class EmulatorWatch:
    """仅在自己持有的周回批次观察预绑定实例，不按旧画面重放操作。"""
    def __init__(self, eligible, log):
        import device, mumu_wake
        self.serial=device.SERIAL
        self.bbc_serial=bridge._SERIAL
        session=task_wake.session()
        if session is not None:
            self.binding=session.binding if session.matches() else None
        else:
            self.binding=mumu_wake.bind(self.serial) if self.serial else None
        self.eligible=eligible
        self.log=log
        self.pending=False
        self.next_probe=0

    def matches(self):
        import device
        return bool(self.binding and self.serial==device.SERIAL and self.bbc_serial==bridge._SERIAL)

    def allowed(self):
        return self.matches() and self.eligible()

    def probe(self):
        if self.pending or not self.allowed():return False
        import mumu_wake
        self.pending=mumu_wake.try_resume(self.binding,eligible=self.allowed,log=self.log)
        if self.pending:
            widget_events.observe(device='已请求恢复，等待读取')
        return self.pending

    def stale(self, now, stalls):
        if (not self.binding or now<self.next_probe or getattr(stalls,'reported',False) is not True):
            return False
        self.next_probe=now+10
        return self.probe()

    def verified(self, *, stopped=False):
        if not self.pending:return
        import mumu_wake
        if not self.matches() or (not stopped and not self.eligible()) or mumu_wake.is_suspended(self.binding) is not False:return
        self.pending=False
        self.log('MuMu 已恢复响应，已重新读取 BBC 状态和游戏画面，继续原批次。')
        widget_events.observe(device='已恢复')


def _resume_proof(dev, frame, before, after, tracker, cancelled, log):
    """中断后的首帧只作战果证据。重读的状态有否决权，次数本身不能产生结算。"""
    if (not tracker.fighting or cancelled() or not frame.get('proof') or
            frame.get('kind') not in ('victory','loot','repeat')):
        return False
    need=tracker.limit-tracker.won
    old=str(before.get('run_times'))
    left=str(after.get('run_times'))
    if not (before.get('battle_type_index')==after.get('battle_type_index')==0
            and old.isdigit() and left.isdigit()
            and need-1<=int(left)<=int(old)<=min(need+1,tracker.limit)):
        return False
    if dev.expected is not None:
        cfg=observe(lambda:bridge._request('get_config'),cancelled,log,'恢复后的 BBC 编成').get('config')
        require(isinstance(cfg,dict) and bridge.same_config(cfg,dev.expected),
                '恢复后 BBC 编成已变化，保留原结算断点，未操作新脚本。')
    return not cancelled()


def _count_fell_once(before,after,tracker):
    need=tracker.limit-tracker.won
    return (not tracker.candidate and tracker.late_loot is None and need>0
            and str(before.get('run_times'))==str(need)
            and str(after.get('run_times'))==str(need-1))

def _same_batch(dev,tracker,previous,status,cancelled,log):
    """Reattach only while we are tracking this batch, without sending a new start."""
    settings=status.get('battle_settings') or {}
    left=str(settings.get('run_times'))
    prior=str(previous.get('run_times'))
    need=tracker.limit-tracker.won
    if (settings.get('battle_type_index')!=0 or previous.get('battle_type_index')!=0
            or not left.isdigit() or not prior.isdigit() or need<=0
            or not max(0,need-1)<=int(left)<=min(int(prior),need+1,tracker.limit)):
        return False
    current=observe(lambda:bridge._request('get_config'),cancelled,log,'BBC 当前编成').get('config')
    return isinstance(current,dict) and isinstance(dev.expected,dict) and bridge.same_config(current,dev.expected)


def _loading_frame(image):
    """仅识别底部加载条、文字和跑动的芙芙，复用现有帧，不依赖章节底图。"""
    if getattr(image, 'shape', ()) != (720,1280,3):
        return False
    try:
        rule = image[703:710, 16:1264:6].min(axis=2)
        if (rule > 148).mean(axis=1).max() < .94:
            return False
        text = image[677:704, 925:1026].min(axis=2)
        mascot = image[620:704, 1136:1279].min(axis=2)
        return bool(180 < (text > 160).sum() < 1300 and
                    (text < 115).mean() > .38 and (mascot > 172).sum() > 450)
    except (TypeError, ValueError, AttributeError, IndexError):
        return False


def _watch_scene(kind, image):
    # 只改变小窗和静止诊断的计时，不改变战斗、结算和闪退处理收到的 kind。
    if kind == 'unknown' and _loading_frame(image):
        return 'loading'
    return kind


_STALL_DELAYS = {'disconnect':12, 'ap':25, 'battle':145, 'loading':150}


class WatchTimers:
    """本批的慢响应提示。计时器只能记录和提醒，不能结算或停止战斗。"""

    def __init__(self, start, log):
        self.log = log
        self.last = start
        self.next_deadline = start + 480
        self.next_disk_check = start + 300
        self.widget_phase = 'running'
        self.widget_probe = 0
        self.completed_at = self.popup_since = self.ap_since = None
        self.popup_reported = self.ap_warned = self.slow = self.overdue = self.waiting_finish = False

    def display(self, now, image, kind, active, fighting):
        # 仅复用现有画面，识别失败不影响 BBC、结算和接管判断。
        if not widget_events.enabled():
            return
        state = kind if active and kind in ('ap', 'loading') else 'running'
        if active and kind == 'unknown' and not fighting and getattr(image, 'shape', ()) == (720, 1280, 3):
            if now < self.widget_probe and self.widget_phase not in ('ap', 'loading'):
                return
            self.widget_probe = now + .7
            try:
                import navigation
                if navigation.assist_page(image):
                    state = 'support'
            except Exception:
                pass
        if state != self.widget_phase:
            widget_events.phase(state)
            self.widget_phase = state

    def popup(self, now, pending, active):
        if not (active and type(pending) is int and pending > 0):
            self.popup_since = None
            self.popup_reported = False
            return
        if self.popup_since is None:
            self.popup_since = now
        if not self.popup_reported and now - self.popup_since >= 10:
            import diagnostics
            self.log('BBC 有待处理弹窗已超过 10 秒，请展开 BBC 查看提示。手帐继续观察，不代点确认。')
            diagnostics.stall('BBC 有待处理弹窗', now - self.popup_since)
            self.popup_reported = True

    def ap(self, now, pending, active):
        if not pending:
            self.ap_since = None
            self.ap_warned = False
            return
        if self.ap_since is None:
            self.ap_since = now
        if active and now - self.ap_since >= 25 and not self.ap_warned:
            self.log('BBC 正在处理行动力回复，已等待 25 秒。手帐仅观察，不操作补给。')
            self.ap_warned = True

    def settled(self, now, complete):
        self.last = now
        self.next_deadline = now + 480
        self.overdue = False
        if complete:
            self.completed_at = now

    def progress(self, now, kind, active):
        if (active and self.completed_at is not None and now - self.completed_at >= 45
                and not self.waiting_finish):
            import diagnostics
            self.log('BBC 仍在执行收尾，等待其自行停止。')
            diagnostics.stall('BBC 等待收尾', now - self.completed_at)
            self.waiting_finish = True
        if kind in ('battle', 'victory', 'loot', 'repeat', 'friend'):
            self.last = now
            self.slow = False

    def warn(self, now, image):
        if now >= self.next_disk_check:
            self.next_disk_check = now + 300
            import disk_health
            for note in disk_health.warnings():self.log(note)
        if self.completed_at is not None:
            return  # 已完成全部结算，progress 单独报告 BBC 等待收尾。
        if now - self.last >= 145 and not self.slow:
            import navigation
            try:
                assist = getattr(image, 'shape', ()) == (720, 1280, 3) and navigation.assist_page(image)
            except (OSError, ValueError, RuntimeError):
                assist = False
            where = '当前在助战选择页，未识别战斗或结算' if assist else '未识别战斗或结算'
            self.log(f'BBC 仍在运行，{where}已达 145 秒。手帐继续观察，不停止脚本。')
            self.slow = True
        if now >= self.next_deadline and not self.overdue:
            import diagnostics
            self.log('BBC 仍在运行，本局超过 8 分钟未见结算。请留意 BBC 状态，手帐继续观察。')
            diagnostics.stall('BBC 仍在运行，超过 8 分钟未见结算', now - self.next_deadline + 480)
            self.overdue = True


@widget_events.scoped(None)
def launch(dev,n,log,commit,cancelled,record=None,score_base=None,prior=None,
           detector=None,order=None,manage_full=False,custom_runs=False,levels=None,control=None,
           on_resume=None,update_scores=None):
    """原战斗续接后明确停在同一回合才可重发一次。未知启动结果不重发。"""
    require(not cancelled(),'已取消启动。')
    owned=False
    retry=resume_retry.Retry()
    def sending():
        nonlocal owned
        require(not cancelled(),'已取消启动。')
        if on_resume is not None:
            # 仅续接经过设备绑定和出击前复核的战斗。首帧就可能已是结算页。
            resumed=on_resume()
            tracker.accept(resumed)
            if isinstance(resumed,dict):retry.anchor=resumed.get('_panel')
        elif control:
            control.boundary()
        owned=True
        dev.bbc_active=True
    import ds_recovery as ds
    import diagnostics
    stalls=diagnostics.BBCStallWatch()
    timeout=stalled_game.Detector(dev)
    tracker=Evidence(n,prior)
    batch = Settlement(tracker, commit, score_base=score_base, detector=detector, order=order,
                       update_scores=update_scores)
    rewards = BattleRewards(batch, custom_runs=custom_runs, levels=levels)

    def pause_on_result():
        nonlocal owned
        # 只在提交回调成功返回后调用。停止时不能用上一局的战果推断下一局。
        if not control or not tracker.won or tracker.fighting:
            return
        action=control.take_result()
        if not action:
            return
        if owned:
            owned=False  # 停止失败也不能在异常分支里重复发送。bbc_active 保留到确认停止。
            stop_owned(log)
            dev.bbc_active=False
        else:
            require(not bridge.state()['device_running'],'BBC 已重新运行，请核实当前局。')
        left=str(settings.get('run_times'))
        require(not tracker.hits and not tracker.candidate and tracker.late_loot is None
                and not (left.isdigit() and int(left)<n-tracker.won)
                and (batch.mismatch is None or left==str(n-tracker.won)),
                '暂停时仍有未核实的战果，已保留结算记录。')
        if k=='ap':
            import apguard
            import supply
            current=supply.meter(dev)
            require(apguard.panel(a)=='list' and not (current and (current.pending or current.frame is not None)),
                    '补给是否已提交待核实，未继续点击。'+apguard.STOP)
            control.ap_list_paused=True
        reason='已按预约结束本批' if action=='after' else '已立即暂停本批'
        log(f'{reason}，核实结算 {tracker.won}/{n} 局，BBC 已停止。')
        raise RoundPause(immediate=action=='now')

    def stop_reading():
        # 已确认结算后，不为多取几帧羁绊数字错过停止的时机。
        return cancelled() or bool(control and control.mode)

    def resend():
        # 由 start_batch 回读空闲、原脚本和剩余局数后调用。保留同一断点和结算器。
        nonlocal owned
        require(not stop_reading(),'已请求暂停，未重新发送续战指令。')
        owned=True
        dev.bbc_active=True

    armed=False
    def can_wake():
        watching=owned or (armed and not dev.bbc_active and task_wake.session() is not None)
        return watching and not cancelled() and not (control and control.mode)
    wake=EmulatorWatch(can_wake,log)
    def confirm_wake(active):
        # 进程状态可能比第一张画面晚恢复。只复读实例身份，保留这张画面和它对应的次数。
        for wait in (0,.25,.5,1):
            if wait:time.sleep(wait)
            require(not cancelled(),'已请求暂停。')
            wake.verified(stopped=armed and (not active or bool(control and control.mode=='after')))
            if not wake.pending:return
        raise RuntimeError('恢复后未能确认原 MuMu 实例，保留结算断点，未继续操作。')
    try:
        bridge.start_batch(n,dev.expected,sending)
        log(f'已向 BBC 请求连续出击 {n} 局，等待运行状态。')
        start = time.monotonic()
        timers = WatchTimers(start, log)
        prev=''
        grace=None
        last_settings={}
        check_full_at=check_exit_at=0
        idle_checks=0
        result_page=False
        first_after_wake=None
        recheck_frame=None
        hold=None
        hold_steps=0
        while True:
            # 用户可能在两帧之间按下立即暂停。此时上一帧的结算已经写完，
            # 不能先走通用的取消异常，把已完成局重新标成战果不明。
            if result_page:
                pause_on_result()
            require(not cancelled(),'已请求暂停。')
            prior_settings=last_settings
            s=observe(bridge.state,cancelled,log,'BBC 状态',wake=wake)
            active=s['device_running']
            if hold and active:
                dev.bbc_active=True
                raise RuntimeError('超时接管后 BBC 重新运行，未操作新任务。')
            if active and not armed:log('BBC 已接管连续出击。手帐仅观察结算，等待 BBC 自行停止。')
            if active and armed and not owned:
                # A transient idle sample can occur during BBC's internal transitions.
                # While the job is uncertain neither release its configuration nor stop it.
                dev.bbc_active=True
                require(_same_batch(dev,tracker,last_settings,s,cancelled,log),
                        'BBC 重新运行后编成或次数不符，未重复启动，请核对实际进度。')
                owned=True
                grace=None
                idle_checks=0
                log(f'BBC 短暂显示空闲，编成和剩余次数相符。接着观察本批，已核实 {tracker.won}/{n} 局，未重新启动。')
            armed=armed or active
            if not active and armed:
                owned=False
                dev.bbc_active=False
            settings=s.get('battle_settings') or last_settings
            if active:last_settings=settings
            if first_after_wake is not None:
                raw,a,before=first_after_wake
                first_after_wake=None
                confirm_wake(active)
                d=rv.detect_frame(a)
                if (armed and not wake.pending and wake.matches() and
                        _resume_proof(dev,d,before,s.get('battle_settings') or {},tracker,cancelled,log)):
                    k=d['kind']
                    if record:record(raw,d,s)
                    now=time.monotonic()
                    if batch.sample(dev,a,d,now,armed=armed,active=active,cancelled=stop_reading,log=log,
                                    wake_drop=_count_fell_once(before,settings,tracker)):
                        log(f'恢复首帧确认战斗结算 {tracker.won}/{n} 局，已按原局号记账。')
                        timers.settled(now,tracker.won==n)
                        result_page=True
                        pause_on_result()
            reading=batch.reading
            if result_page and control and cancelled():
                pause_on_result()
            waking=wake.pending
            if recheck_frame is not None:
                raw,a,page=recheck_frame
                recheck_frame=None
            else:
                raw,a,page=observe(dev.peek if reading and not record else dev.snap,cancelled,log,'模拟器截图',wake=wake)
            if waking:
                confirm_wake(active)
                if dev.expected is not None:
                    cfg=observe(lambda:bridge._request('get_config'),cancelled,log,'恢复后的 BBC 编成').get('config')
                    require(isinstance(cfg,dict) and bridge.same_config(cfg,dev.expected),
                            '恢复后 BBC 编成已变化，保留原结算断点，未操作新脚本。')
            elif wake.pending:
                # 保留可能唯一的战果帧。等本批的新状态确认后，只走结算，不用旧图决定点击。
                if armed and tracker.fighting:first_after_wake=(raw,a,dict(settings))
                continue
            d=rv.detect_frame(a)
            k=d['kind']
            wake_drop=((waking or hold and tracker.won==hold.won) and k=='victory'
                       and tracker.fighting and d.get('proof') and not cancelled()
                       and prior_settings.get('battle_type_index')==0
                       and (s.get('battle_settings') or {}).get('battle_type_index')==0
                       and _count_fell_once(prior_settings,settings,tracker))
            if hold and wake_drop:
                require(bridge.same_config(bridge.bbc_idle(),dev.expected),
                        '停止后 BBC 编成已变化，保留上次结算。')
            result_page=False
            if record:record(raw,d,s)
            now=time.monotonic()
            # BBC 可能在出击前阻塞于本机队伍校验对话框。只报状态，不代答。
            scene = _watch_scene(k, a) if active else k
            timers.display(now, a, scene, active, tracker.fighting)
            timers.popup(now, s.get('popup_queue_size'), active)
            if (armed and k=='unknown' and now>=check_exit_at and getattr(dev,'ds_batch',False) is True
                    and tracker.won<n and not cancelled()):
                import relaunch
                check_exit_at=now+5
                if relaunch.observe_missing(dev):
                    status=bridge.state()
                    if status['device_running']:
                        require(owned,'BBC 任务已改变，未接管。')
                        log('多次确认国服进程退出，停止本批 BBC，保留已核实的结算。')
                        stop_owned(log)
                    owned=False
                    dev.bbc_active=False
                    require(not tracker.hits and not tracker.candidate and not batch.mismatch,
                            '闪退发生在结算切换中，未重复记账。请核对当前局。')
                    raise relaunch.Exited(tracker.won,fighting=tracker.fighting)
            if active and owned:
                label={'ap':'行动力回复','victory':'战斗胜利','battle':'战斗','loot':'战利品',
                       'repeat':'连续出击','friend':'好友申请','disconnect':'连接提示',
                       'support_lost':'支援失效','defeat':'战斗失败','loading':'关卡加载'}.get(scene,'画面识别')
                stalls.observe(a,(scene,tracker.won,settings.get('run_times')),now,
                               'BBC 等待'+label+' · 已结算 '+str(tracker.won)+'/'+str(n),
                               _STALL_DELAYS.get(scene,35))
                if wake.stale(now,stalls):continue
                proposal=timeout.review(dev,a,scene,now,s,batch,control)
                if proposal:
                    diagnostics.incident('BBC 超时接管前 · '+label,a)
                    require(not cancelled(),'已请求暂停。')
                    if control and control.mode:continue
                    log(f'BBC 画面及局数持续 {timeout.policy.minutes} 分钟无进展，按本次设置停止本批并复查。')
                    owned=False
                    stop_owned(log)
                    dev.bbc_active=False
                    hold=proposal
                    continue
            if k=='ap' and armed:
                # 处理玩家的停机请求优先于补给恢复，不向 BBC 或 DS 提交任何补给。
                pause_on_result()
            if hold and k in ('unknown','disconnect','battle') and tracker.won==hold.won and not tracker.hits:
                confirmed=s.get('battle_settings') or {}
                require(s.get('popup_queue_size')==0 and confirmed.get('battle_type_index')==0
                        and str(confirmed.get('run_times'))==str(n-tracker.won),
                        '停止后 BBC 次数或弹窗发生变化，未重启本批。')
                stalled_game.handoff(dev,hold,a,page,k,control,hold_steps)
                hold_steps+=1
                continue
            if not active and armed and k in ('disconnect','ap') and idle_checks<3:
                if ds.fallback(dev,a,'网络重连' if k=='disconnect' else '补给后返回'):
                    idle_checks+=1
                    grace=time.monotonic()+12
                    time.sleep(1)
                    continue
            if active and k=='disconnect' and not cancelled():
                if prev!=k:log('观察到连接提示，等待 BBC 处理，暂不记账。')
                prev=k
                time.sleep(.5)
                continue
            import supply
            meter=supply.meter(dev)
            if meter:meter.observe(a,k)
            if k == 'ap' and armed and not active and tracker.won < n:
                raise RuntimeError(f'行动力回复时 BBC 已停止，本批已核实 {tracker.won}/{n} 局。请检查苹果库存和 BBC 补给设置。')
            timers.ap(now, k == 'ap', active)
            if k=='support_lost':
                import ds_recovery as ds
                if (armed and (owned or not active) and getattr(dev,'ds_batch',False) is True
                        and ds.enabled() and tracker.won<n and _overflow_clear(tracker,settings,batch.mismatch)):
                    time.sleep(.65)
                    if rv.detect_frame(dev.snap()[1])['kind']!='support_lost':continue
                    state=bridge.state()
                    require(not cancelled() and _overflow_clear(tracker,state.get('battle_settings') or {},batch.mismatch),
                            '支援失效时局数变化，保留现场。')
                    if state['device_running']:
                        require(owned,'BBC 任务已变化。')
                        log('连续确认支援失效，停止本批 BBC，未计入本局。')
                        stop_owned(log)
                    owned=False
                    dev.bbc_active=False
                    raise ds.Lost(tracker.won)
                settings=s.get('battle_settings') or {}
                clear=(not active and not tracker.fighting and batch.mismatch is None and tracker.won<n
                       and str(settings.get('run_times'))==str(n-tracker.won)
                       and settings.get('battle_type_index')==0)
                raise SupportLost(clear)
            # 仅已开启种火处理的本批次，且实测结算与 BBC 剩余次数一致才检查。
            if (manage_full and owned and active and k=='unknown' and now>=check_full_at
                    and _overflow_clear(tracker,settings,batch.mismatch) and overflow._buttons(a)):
                check_full_at=now+10
                if overflow.detect(a):
                    time.sleep(1.2)
                    _,second,_=dev.snap()
                    if not overflow.detect(second):continue
                    status=bridge.state()
                    if not status['device_running'] or not _overflow_clear(tracker,status.get('battle_settings') or {},batch.mismatch):
                        continue
                    if not overflow.unchanged(second,dev.peek()[1]):continue
                    require(not cancelled(),'已请求暂停。')
                    log('连续确认从者满仓，局数相符，正在请求 BBC 停止本批次。')
                    stop_owned(log)
                    dev.bbc_active=False
                    owned=False
                    active=False
                    a=dev.snap()[1]
                    require(overflow.detect(a),'BBC 停止后满仓提示已变化，请核对画面。')
            # 旧满仓弹窗也可能只有居中的「关闭」。先检查戴冠战的入场限制，
            # 不重复识别，也不让通用回关逻辑先关闭提示后重进。
            if (armed and not active and tracker.won<n and k=='unknown'
                    and admission.refused(dev,a,getattr(dev,'ds_quest',None))):
                if not _overflow_clear(tracker,s.get('battle_settings') or {},batch.mismatch):
                    raise admission.OutOfPasses(review=f'本批已核实 {tracker.won}/{n} 局，BBC 剩余次数或结算状态不一致。')
                raise admission.OutOfPasses(tracker.won)
            # 停机后再次复查局数和画面，停止本身不增加战果。
            if armed and not active and k in ('unknown','disconnect') and overflow._buttons(a) and overflow.detect(a):
                require(_overflow_clear(tracker,settings,batch.mismatch),
                        '检测到从者满仓，但无法核实实际结算次数，请手动核对进度。')
                require(not bridge.state()['device_running'] and not cancelled(),'BBC 状态已变化或已请求暂停。')
                require(overflow.detect(dev.snap()[1]),'满仓提示已变化，请核实 BBC 停止位置与实际进度。')
                require(not bridge.state()['device_running'] and not cancelled(),'BBC 状态已变化或已请求暂停。')
                log(f'已核实从者满仓，BBC 已停止，本批结算 {tracker.won}/{n} 局。')
                if tracker.won==n:return tracker
                raise overflow.Full(tracker.won)
            # 顺序固定：先确认结算，再处理奖励，最后用 BBC 剩余次数辅助对账。
            if batch.sample(dev, a, d, now, armed=armed, active=active, cancelled=stop_reading, log=log,
                            wake_drop=wake_drop):
                timers.settled(now, tracker.won == n)
                result_page=True
            elif ((k in ('victory','loot','repeat') and d.get('proof'))
                  or k in ('friend','ap') or d.get('bond_reward')):
                result_page=True
            if result_page:
                pause_on_result()
            action = rewards.step(dev, a, k, armed=armed, active=active, owned=owned, log=log)
            if rewards.last_action is not None:
                timers.last = rewards.last_action
            if action is RewardResult.RESCAN:
                continue
            if batch.reconcile(a, d, settings, now, armed=armed, active=active, log=log):
                timers.settled(now, tracker.won == n)
                result_page=True
                pause_on_result()
            timers.progress(now, k, active)
            if k!=prev and k in ('ap','repeat','loot','friend'):
                log('观察 BBC 画面  ·  '+d['evidence'])
            prev=k
            if armed and retry.anchor is not None and retry.observe(s,now-start,n,a,d,allow=(
                    tracker.fighting and not tracker.won and not tracker.hits
                    and not tracker.candidate and tracker.late_loot is None and batch.mismatch is None
                    and not result_page and not hold and not waking and not wake.pending and not stop_reading())):
                dev.guard()
                fresh=dev.snap()
                current=fresh[1]
                if rv.detect_frame(current)['kind']!='battle' or not resume_retry.same(retry.anchor,resume_retry.panel(current)):
                    # 若复拍恰好遇到唯一的战利品帧，下一轮仍交给原结算器处理。
                    recheck_frame=fresh
                    log('续战画面已有变化，保留本局观察，未重发。')
                    continue
                diagnostics.incident('续战 · BBC 启动后提前停止',current)
                bridge.start_batch(n,dev.expected,resend)
                log(f'续战时 BBC 提前停止，仍在原回合，已按原脚本和剩余 {n} 局重发一次。')
                start=time.monotonic()
                timers=WatchTimers(start,log)
                stalls=diagnostics.BBCStallWatch()
                timeout=stalled_game.Detector(dev)
                armed=False
                last_settings={}
                grace=None
                idle_checks=0
                check_full_at=check_exit_at=0
                prev=''
                continue
            if not active and armed:
                if grace is None:grace=now+10
                action = rewards.stopped(dev, a, d, settings, s.get('popups', []),
                                         grace=grace, now=now, cancelled=cancelled, log=log)
                if action is RewardResult.RESCAN:
                    continue
                if action is RewardResult.FINISHED:
                    return tracker
                if (hold and hold.won<tracker.won<n and not tracker.fighting and not tracker.hits
                        and not tracker.candidate and not tracker.capped and not batch.reading
                        and k in ('loot','repeat','friend') and not s.get('popup_queue_size')):
                    tracker.takeover_settled=True
                    return tracker
                if now>=grace and k in ('unknown','disconnect') and idle_checks<3 and getattr(dev,'ds_batch',False) is True:
                    import ds_recovery as ds
                    if ds.fallback(dev,a,'结算回关'):
                        idle_checks+=1
                        grace=time.monotonic()+12
                        continue
                require(now<grace,f'BBC 已停止，只核实到 {tracker.won}/{n} 次结算。请手动核实实际进度。')
            if not armed and now-start>=12:
                note=bridge._request('get_ui_status').get('top_label','')
                raise RuntimeError('BBC 未进入运行状态，请展开 BBC 窗口检查第一标签页和阵容。'+note)
            if active:
                timers.warn(now, a)
            if not batch.reading or (batch.pending_scores and now-batch.pending_scores[1]>8):time.sleep(.08)
    except BaseException:
        # 只有玩家明确要求暂停，才允许打断本次启动的 BBC。
        if owned and cancelled():
            stop_owned(log)
            dev.bbc_active=False
            if control and tracker.fighting and not tracker.hits and not tracker.candidate:
                control.battle_paused = True
        elif owned:
            log('手帐无法继续核验，未向 BBC 发送停止指令。请查看 BBC 运行状态和实际结算。')
        raise
