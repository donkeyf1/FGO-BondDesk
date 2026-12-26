"""按战斗、结算的先后顺序记账。BBC 运行期间仅读取画面与运行状态。"""
import time
import bridge
import frameio
import overflow
import resultvision as rv
from device import require

class SupportLost(RuntimeError):
    """游戏明确拒绝本次助战。保留游戏原提示，不在此处做点击或启动重试。"""
    def __init__(self,clear):
        self.clear=clear
        super().__init__('该支援角色不存在，周回已暂停。请手动选择新助战后再继续。')

def confirms_gap(history,won,rows):
    """Only compare the nearest readable NEXT for each own slot in this formation."""
    if not rows or len(rows)!=5:return False
    matched=0
    for i,current in enumerate(rows):
        if not current:continue
        gain,need=current
        for offset in range(1,6):
            prev=history.get(won-offset)
            if not prev or len(prev)!=5 or not prev[i]:continue
            old_gain,old_need=prev[i]
            # A rank-up resets NEXT and cannot supply evidence for a missing battle.
            if old_need>need:
                if gain<=0 or gain!=old_gain or old_need-need!=gain*(offset+1):return False
                matched+=1
            break
    return matched>=2

class Evidence:
    def __init__(self,limit,prior=None):
        self.limit=limit
        self.won=0
        self.fighting=False
        self.hits=0
        self.saw_start=False
        self.last_result=None
        self.scores=dict(prior or {})
        self.victory_at=None
        self.late_loot=None
        self.candidate=False
        self.capped=False
        self.needs_cap_check=False

    def account(self,rows,commit):
        # A second result without a visible battle is provisional until the next
        # normal victory. Neither elapsed time nor BBC's counter earns a credit.
        if self.candidate and self.won<self.limit and confirms_gap(self.scores,self.won,rows):
            commit(self.won,'战利品、连续出击及至少两位从者的 NEXT 变化一致，补记遗漏结算')
            self.won+=1
        self.candidate=False
        if rows:self.scores[self.won]=rows
        self.scores.pop(self.won-5,None)
        commit(self.won,self.last_result,rows)

    def accept(self,d,now=None):
        if now is None:now=time.monotonic()
        kind=d['kind']
        if kind in ('defeat','disconnect','support_lost'):
            raise RuntimeError(d['evidence'])
        if kind=='battle':
            require(self.won < self.limit,'已达到计划局数，BBC 仍在战斗。手帐不再推进，请核实 BBC。')
            self.victory_at=self.late_loot=None
            self.fighting=True
            self.saw_start=True
            self.hits=0
        if not self.fighting:
            if d['proof'] and self.won+1<self.limit:
                if kind=='loot' and self.victory_at is not None:
                    if now-self.victory_at>=60:self.late_loot=now
                    self.victory_at=None
                elif kind=='repeat':
                    if self.late_loot is not None and 0<=now-self.late_loot<=15:
                        self.candidate=True
                    self.victory_at=self.late_loot=None
            return False
        if d['proof'] and kind in ('victory','loot','repeat'):
            self.hits+=1
            if kind!='victory' or self.hits>=2:
                self.fighting=False
                self.won+=1
                self.last_result=d['evidence']
                if kind=='victory':self.victory_at=now
                self.hits=0
                return True
        return False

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


class Handoff:
    """漏掉结算页时，以当前批次计数变化和战后画面一起确认。"""
    def __init__(self):
        self.last_left=None
        self.stable=0
        self.drop=None
        self.since=None
        self.post=False

    def sample(self, tracker, settings, d, now, assist=False):
        left=settings.get('run_times')
        if (settings.get('battle_type_index')!=0 or not str(left).isdigit()
                or int(left)>tracker.limit):
            self.stable=0
            return False
        left=int(left)
        if self.last_left!=left:
            self.drop=left if self.last_left==left+1 else None
            self.stable=0
            self.last_left=left
        self.stable+=1
        if left!=tracker.limit-tracker.won-1 or self.drop!=left:
            self.since=None
            self.post=False
            return False
        if self.since is None:self.since=now
        # 单独出现的好友页、补给弹窗或倒计时都不能证明已完成一局。
        if tracker.fighting and (d['kind']=='friend' or assist):
            self.post=True
        if tracker.candidate and d['kind'] in ('repeat','ap','friend','battle'):
            self.post=True
        if not self.post or self.stable<2 or now-self.since<.3:return False
        if d['kind'] not in ('friend','ap','repeat','unknown','battle'):return False
        self.post=False
        self.drop=None
        tracker.candidate=False
        tracker.victory_at=tracker.late_loot=None
        tracker.fighting=d['kind']=='battle'
        tracker.hits=0
        tracker.won+=1
        tracker.last_result='战后画面与 BBC 剩余次数一致，补记一局，羁绊按规划估算'
        return True


def _overflow_clear(tracker,settings,mismatch):
    # The counter may veto a handoff, but can never prove a victory itself.
    return (not tracker.fighting and not tracker.hits and not tracker.candidate
            and tracker.late_loot is None and mismatch is None
            and settings.get('battle_type_index')==0
            and str(settings.get('run_times'))==str(tracker.limit-tracker.won))

def launch(dev,n,log,commit,cancelled,record=None,score_base=None,prior=None,
           detector=None,order=None,manage_full=False):
    """只启动一次。未知启动结果时不重复发送。"""
    require(not cancelled(),'已取消启动。')
    owned=False
    def sending():
        nonlocal owned
        require(not cancelled(),'已取消启动。')
        owned=True
        dev.bbc_active=True
    tracker=Evidence(n,prior)
    cap_seen=False
    settled_victory=False
    if score_base:
        from bondscore import Observations
        obs=Observations(score_base)
    try:
        bridge.start_batch(n,dev.expected,sending)
        log(f'已向 BBC 请求连续出击 {n} 局，等待运行状态。')
        start=last=time.monotonic()
        armed=False
        prev=''
        grace=None
        mismatch=None
        handoff=Handoff()
        completed_at=None
        last_settings={}
        ap_since=None
        check_full_at=0
        next_deadline=start+480
        slow=ap_warned=overdue=waiting_finish=False
        while True:
            require(not cancelled(),'已请求暂停。')
            s=observe(bridge.state,cancelled,log,'BBC 状态')
            active=s['device_running']
            if active and not armed:log('BBC 已接管连续出击。手帐仅观察结算，等待 BBC 自行停止。')
            require(not (active and grace is not None),'BBC 已重新运行，手帐停止记账，请核对实际进度。')
            armed=armed or active
            if not active and armed:
                owned=False
                dev.bbc_active=False
            settings=s.get('battle_settings') or last_settings
            if active:last_settings=settings
            reading=bool((score_base or detector) and tracker.hits and tracker.fighting)
            raw,a,page=observe(dev.peek if reading and not record else dev.snap,cancelled,log,'模拟器截图')
            d=rv.detect_frame(a)
            k=d['kind']
            if record:record(raw,d,s)
            now=time.monotonic()
            if active and k=='disconnect' and not cancelled():
                if prev!=k:log('观察到连接提示，等待 BBC 处理，暂不记账。')
                prev=k
                time.sleep(.5)
                continue
            if k=='ap':
                if ap_since is None:ap_since=now
                if armed and not active and tracker.won<n:
                    raise RuntimeError(f'行动力回复时 BBC 已停止，本批已核实 {tracker.won}/{n} 局。请检查苹果库存和 BBC 补给设置。')
                if active and now-ap_since>=25 and not ap_warned:
                    log('BBC 正在处理行动力回复，已等待 25 秒。手帐仅观察，不操作补给。')
                    ap_warned=True
            else:
                ap_since=None
                ap_warned=False
            if k=='support_lost':
                settings=s.get('battle_settings') or {}
                clear=(not active and not tracker.fighting and mismatch is None and tracker.won<n
                       and str(settings.get('run_times'))==str(n-tracker.won)
                       and settings.get('battle_type_index')==0)
                raise SupportLost(clear)
            # 仅已开启种火处理的本批次，且实测结算与 BBC 剩余次数一致才检查。
            if (manage_full and owned and active and k=='unknown' and now>=check_full_at
                    and _overflow_clear(tracker,settings,mismatch) and overflow._buttons(a)):
                check_full_at=now+10
                if overflow.detect(a):
                    time.sleep(1.2)
                    _,second,_=dev.snap()
                    if not overflow.detect(second):continue
                    status=bridge.state()
                    if not status['device_running'] or not _overflow_clear(tracker,status.get('battle_settings') or {},mismatch):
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
                require(_overflow_clear(tracker,settings,mismatch),
                        '检测到从者满仓，但无法核实实际结算次数，请手动核对进度。')
                require(not bridge.state()['device_running'] and not cancelled(),'BBC 状态已变化或已请求暂停。')
                require(overflow.detect(dev.snap()[1]),'满仓提示已变化，请核实 BBC 停止位置与实际进度。')
                require(not bridge.state()['device_running'] and not cancelled(),'BBC 状态已变化或已请求暂停。')
                log(f'已核实从者满仓，BBC 已停止，本批结算 {tracker.won}/{n} 局。')
                if tracker.won==n:return tracker
                raise overflow.Full(tracker.won)
            if detector and k in ('battle','repeat','loot','friend'):
                detector.hits=0
                cap_seen=settled_victory=False
            if k=='victory' and d['proof']:
                if detector and (tracker.fighting or settled_victory):
                    cap_seen=detector.see(a) or cap_seen
                if score_base and tracker.fighting:obs.see(a)
            if (armed or active) and tracker.accept(d,now):
                settled_victory=k=='victory'
                if score_base or detector:
                    # 数字在动画结束后出现。BBC 仍负责操作，只对这段画面加快采样。
                    until=time.monotonic()+1.6
                    if k=='victory':
                        while time.monotonic()<until and not cancelled():
                            if cap_seen or (score_base and all(obs.result() or [False])):break
                            try:
                                _,image,_=dev.peek()
                                if rv.detect_frame(image)['kind']!='victory':break
                                if detector:cap_seen=detector.see(image)
                                if score_base:obs.see(image)
                            except RuntimeError:break
                    rows=obs.result() if score_base else None
                    if rows and order:rows=[rows[i] for i in order]
                    tracker.account(rows,commit)
                    if score_base:obs=Observations(score_base)
                else:commit(tracker.won,d['evidence'])
                last=now
                next_deadline=now+480
                overdue=False
                if tracker.won==n:completed_at=now
            if cap_seen and settled_victory and tracker.won:
                if not tracker.capped and active and tracker.won<n:
                    log('本段目标已满绊，等待 BBC 自行停止，期间仍按实际结算记账。')
                tracker.capped=True
            need=tracker.limit-tracker.won
            assist=False
            if (k=='unknown' and tracker.fighting and str(settings.get('run_times'))==str(need-1)
                    and getattr(a,'shape',())==(720,1280,3)):
                import navigation
                assist=navigation.assist_page(a)
            if armed and handoff.sample(tracker,settings,d,now,assist):
                commit(tracker.won,tracker.last_result)
                if score_base:obs=Observations(score_base)
                last=now
                next_deadline=now+480
                overdue=False
                if tracker.won==n:completed_at=now
            if str(settings.get('run_times'))==str(n-tracker.won):
                mismatch=None
            if active:
                left=settings.get('run_times')
                require(settings.get('battle_type_index')==0 and str(left).isdigit() and 0<=int(left)<=n,
                        'BBC 模式或剩余次数发生异常变化。')
                if int(left)<n-tracker.won:
                    if mismatch is None:
                        mismatch=now
                        log('BBC 计数先于结算更新，继续观察战后画面并自动对账。')
                else:mismatch=None
                if completed_at is not None and now-completed_at>=45 and not waiting_finish:
                    log('BBC 仍在执行收尾，等待其自行停止。')
                    waiting_finish=True
            if k in ('battle','victory','loot','repeat','friend'):
                last=now
                slow=False
            if k!=prev and k in ('ap','repeat','loot','friend'):
                log('观察 BBC 画面  ·  '+d['evidence'])
            prev=k
            if not active and armed:
                if tracker.won==n:
                    if k=='friend':
                        import navigation
                        navigation.finish_friend(dev,a)
                    return tracker
                if tracker.capped and not tracker.fighting and mismatch is None and not tracker.candidate:
                    left=settings.get('run_times')
                    if settings.get('battle_type_index')==0 and str(left).isdigit() and n-tracker.won<=int(left)<=n-tracker.won+1:
                        if k=='friend':
                            import navigation
                            navigation.finish_friend(dev,a)
                        return tracker
                for p in s.get('popups',[]):
                    if '脚本停止' not in p['title'] and '免责声明' not in p['title']:
                        raise RuntimeError('BBC 已停止，弹窗需处理，'+p['title'])
                if grace is None:grace=now+10
                # BBC 在满绊的那局可能先切到御主经验页，再自行停机，剩余次数尚未减一。
                # 此处只请求游戏内复核，不凭停机、估算或剩余次数认定满绊。
                if (detector and not tracker.capped and settled_victory and tracker.won
                        and not tracker.fighting and not tracker.candidate and mismatch is None
                        and (k=='victory' and d['proof'] or k=='unknown') and now>=grace-8
                        and isinstance(dev.expected,dict) and dev.expected.get('fullFriendshipStop')==1
                        and settings.get('battle_type_index')==0
                        and str(settings.get('run_times')) in (str(need),str(need+1))):
                    import navigation
                    if d.get('bond_reward') or (k=='victory' and navigation.experience_page(a)) or navigation.bond_card_action(a):
                        tracker.needs_cap_check=True
                        log('BBC 已停在战后奖励页，未捕获全部满绊标记，转到游戏内核对目标等级。')
                        return tracker
                require(now<grace,f'BBC 已停止，只核实到 {tracker.won}/{n} 次结算。请手动核实实际进度。')
            if not armed and now-start>=12:
                note=bridge._request('get_ui_status').get('top_label','')
                raise RuntimeError('BBC 未进入运行状态，请展开 BBC 窗口检查第一标签页和阵容。'+note)
            if active and now-last>=145 and not slow:
                import navigation
                try:assist=getattr(a,'shape',())==(720,1280,3) and navigation.assist_page(a)
                except (OSError,ValueError,RuntimeError):assist=False
                where='当前在助战选择页，未识别战斗或结算' if assist else '未识别战斗或结算'
                log(f'BBC 仍在运行，{where}已达 145 秒。手帐继续观察，不停止脚本。')
                slow=True
            if active and now>=next_deadline and not overdue:
                log('BBC 仍在运行，本局超过 8 分钟未见结算。请留意 BBC 状态，手帐继续观察。')
                overdue=True
            if not (score_base and tracker.hits and tracker.fighting):time.sleep(.08)
    except BaseException:
        # 只有玩家明确要求暂停，才允许打断本次启动的 BBC。
        if owned and cancelled():
            stop_owned(log)
            dev.bbc_active=False
        elif owned:
            log('手帐无法继续核验，未向 BBC 发送停止指令。请查看 BBC 运行状态和实际结算。')
        raise
