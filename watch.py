"""按战斗、结算的先后顺序记账。BBC 运行期间只在指定的停滞场景接管。"""
import time
import bridge
import frameio
import overflow
import resultvision as rv
import widget_events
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

def observe(read, cancelled, log, label):
    """只重试独立的读取操作。发送启动、补给、提交和记账永不重放。"""
    for attempt in range(6):
        try:
            value=read()
        except (bridge.ReadInterrupted,frameio.CaptureError) as exc:
            if (attempt==5 or cancelled() or
                    isinstance(exc,frameio.CaptureError) and exc.attempts[-1].outcome=='尺寸不符'):
                raise
            if not attempt:log(f'{label}短暂中断，正在重新读取，BBC 继续执行。')
            time.sleep(min(2,.35*(attempt+1)))
            require(not cancelled(),'已请求暂停。')
        else:
            if attempt:log(f'{label}已恢复，继续本批。')
            return value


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


class WatchTimers:
    """本批的慢响应提示。计时器只能记录和提醒，不能结算或停止战斗。"""

    def __init__(self, start, log):
        self.log = log
        self.last = start
        self.next_deadline = start + 480
        self.widget_phase = 'running'
        self.widget_probe = 0
        self.completed_at = self.popup_since = self.ap_since = None
        self.popup_reported = self.ap_warned = self.slow = self.overdue = self.waiting_finish = False

    def display(self, now, image, kind, active, fighting):
        # 仅复用现有画面，识别失败不影响 BBC、结算和接管判断。
        if not widget_events.enabled():
            return
        state = 'ap' if active and kind == 'ap' else 'running'
        if active and kind == 'unknown' and not fighting and getattr(image, 'shape', ()) == (720, 1280, 3):
            if now < self.widget_probe and self.widget_phase != 'ap':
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
           detector=None,order=None,manage_full=False,custom_runs=False,levels=None):
    """只启动一次。未知启动结果时不重复发送。"""
    require(not cancelled(),'已取消启动。')
    owned=False
    def sending():
        nonlocal owned
        require(not cancelled(),'已取消启动。')
        owned=True
        dev.bbc_active=True
    import ds_recovery as ds
    import diagnostics
    stalls=diagnostics.BBCStallWatch()
    tracker=Evidence(n,prior)
    batch = Settlement(tracker, commit, score_base=score_base, detector=detector, order=order)
    rewards = BattleRewards(batch, custom_runs=custom_runs, levels=levels)
    try:
        bridge.start_batch(n,dev.expected,sending)
        log(f'已向 BBC 请求连续出击 {n} 局，等待运行状态。')
        start = time.monotonic()
        timers = WatchTimers(start, log)
        armed=False
        prev=''
        grace=None
        last_settings={}
        check_full_at=check_exit_at=0
        idle_checks=0
        while True:
            require(not cancelled(),'已请求暂停。')
            s=observe(bridge.state,cancelled,log,'BBC 状态')
            active=s['device_running']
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
            reading=batch.reading
            raw,a,page=observe(dev.peek if reading and not record else dev.snap,cancelled,log,'模拟器截图')
            d=rv.detect_frame(a)
            k=d['kind']
            if record:record(raw,d,s)
            now=time.monotonic()
            # BBC 可能在出击前阻塞于本机队伍校验对话框。只报状态，不代答。
            timers.display(now, a, k, active, tracker.fighting)
            timers.popup(now, s.get('popup_queue_size'), active)
            if (armed and k=='unknown' and now>=check_exit_at and getattr(dev,'ds_batch',False) is True
                    and tracker.won<n and not cancelled()):
                import relaunch
                check_exit_at=now+5
                if relaunch.missing(dev):
                    status=bridge.state()
                    if status['device_running']:
                        require(owned,'BBC 任务已改变，未接管。')
                        log('多次确认国服进程退出，停止本批 BBC，保留已核实的结算。')
                        stop_owned(log)
                    owned=False
                    dev.bbc_active=False
                    require(not tracker.hits and not tracker.candidate and not batch.mismatch,
                            '闪退发生在结算切换中，未重复记账。请核对当前局。')
                    raise relaunch.Exited(tracker.won)
            if active and owned:
                stalls.observe(a,(k,tracker.won,settings.get('run_times')),now,
                               'BBC 运行停滞 · '+k+' · 已结算 '+str(tracker.won)+'/'+str(n),
                               {'disconnect':12,'ap':25,'battle':145}.get(k,35))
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
            if batch.sample(dev, a, d, now, armed=armed, active=active, cancelled=cancelled, log=log):
                timers.settled(now, tracker.won == n)
            action = rewards.step(dev, a, k, armed=armed, active=active, owned=owned, log=log)
            if rewards.last_action is not None:
                timers.last = rewards.last_action
            if action is RewardResult.RESCAN:
                continue
            if batch.reconcile(a, d, settings, now, armed=armed, active=active, log=log):
                timers.settled(now, tracker.won == n)
            timers.progress(now, k, active)
            if k!=prev and k in ('ap','repeat','loot','friend'):
                log('观察 BBC 画面  ·  '+d['evidence'])
            prev=k
            if not active and armed:
                if grace is None:grace=now+10
                action = rewards.stopped(dev, a, d, settings, s.get('popups', []),
                                         grace=grace, now=now, cancelled=cancelled, log=log)
                if action is RewardResult.RESCAN:
                    continue
                if action is RewardResult.FINISHED:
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
            if not (score_base and tracker.hits and tracker.fighting):time.sleep(.08)
    except BaseException:
        # 只有玩家明确要求暂停，才允许打断本次启动的 BBC。
        if owned and cancelled():
            stop_owned(log)
            dev.bbc_active=False
        elif owned:
            log('手帐无法继续核验，未向 BBC 发送停止指令。请查看 BBC 运行状态和实际结算。')
        raise
