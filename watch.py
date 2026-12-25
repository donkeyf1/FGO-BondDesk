"""按战斗、结算的先后顺序记账。BBC 运行期间仅读取画面与运行状态。"""
import time
import bridge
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
            require(self.won < self.limit,'超过计划次数，已请求停止 BBC。')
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

def _overflow_clear(tracker,settings,mismatch):
    # The counter may veto a handoff, but can never prove a victory itself.
    return (not tracker.fighting and not tracker.hits and not tracker.candidate
            and tracker.late_loot is None and mismatch is None
            and settings.get('battle_type_index')==0
            and str(settings.get('run_times'))==str(tracker.limit-tracker.won))

def launch(dev,n,log,commit,cancelled,record=None,score_base=None,keep_full=False,prior=None,
           detector=None,order=None):
    """只启动一次。未知启动结果时不重复发送。"""
    require(not cancelled(),'已取消启动。')
    owned=False
    def sending():
        nonlocal owned
        require(not cancelled(),'已取消启动。')
        owned=True
    tracker=Evidence(n,prior)
    cap_seen=False
    settled_victory=False
    if score_base:
        from bondscore import Observations
        obs=Observations(score_base)
    try:
        bridge.start_batch(n,dev.expected,sending,keep_full=keep_full)
        log(f'已向 BBC 请求连续出击 {n} 局，等待运行状态。')
        start=last=time.monotonic()
        armed=False
        prev=''
        grace=None
        mismatch=None
        completed_at=None
        overflow_retry=0
        ap_since=None
        next_deadline=start+480
        while True:
            require(not cancelled(),'已请求暂停。')
            s=bridge.state()
            active=s['device_running']
            if active and not armed:log('BBC 已接管连续出击。')
            armed=armed or active
            if not active and armed:owned=False
            for p in s.get('popups',[]):
                if '脚本停止' not in p['title'] and '免责声明' not in p['title']:
                    raise RuntimeError('BBC 弹窗需处理，'+p['title'])
            reading=bool((score_base or detector) and tracker.hits and tracker.fighting)
            raw,a,page=dev.peek() if reading and not record else dev.snap()
            d=rv.detect_frame(a)
            k=d['kind']
            if record:record(raw,d,s)
            now=time.monotonic()
            if k=='ap':
                if ap_since is None:ap_since=now
                if armed and not active and tracker.won<n:
                    raise RuntimeError(f'行动力回复时 BBC 已停止，本批已核实 {tracker.won}/{n} 局。请检查苹果库存和 BBC 补给设置。')
                require(now-ap_since<25,'BBC 在行动力回复窗口连续停留 25 秒，请核对所选苹果、库存和补给设置。')
            else:
                ap_since=None
            if k=='support_lost':
                settings=s.get('battle_settings') or {}
                clear=(not tracker.fighting and mismatch is None and tracker.won<n
                       and str(settings.get('run_times'))==str(n-tracker.won)
                       and settings.get('battle_type_index')==0)
                raise SupportLost(clear)
            # Never run inventory OCR on battles or verified results. Unknown
            # frames first pass a cheap blue-panel and button geometry filter.
            if armed and k in ('unknown','disconnect') and now>=overflow_retry and overflow._buttons(a):
                overflow_retry=now+3
                if overflow.detect(a):
                    require(_overflow_clear(tracker,s.get('battle_settings') or {},mismatch),
                            '检测到从者满仓，但无法核实实际结算次数，请手动核对进度。')
                    if active:
                        require(owned,'无法确认 BBC 运行归属，请手动核对。')
                        owned=False
                        stop_owned(log)
                    require(not bridge.state()['device_running'],'检测到从者满仓，但 BBC 未确认停止。')
                    require(not cancelled(),'已请求暂停。')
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
                if tracker.won==n:completed_at=now
            settings=s.get('battle_settings') or {}
            if cap_seen and settled_victory and tracker.won:
                # Interrupt only this owned batch, on its verified results page.
                # Do not take over navigation until BBC confirms it is idle.
                if tracker.won<n:
                    if active and owned:
                        require(settings.get('battle_type_index')==0 and
                                str(settings.get('run_times')).isdigit() and
                                n-tracker.won<=int(settings['run_times'])<=n,
                                'BBC 剩余次数与已核实结算不一致，请核对进度。')
                        stop_owned(log)
                        owned=False
                    require(not bridge.state()['device_running'],'目标已满绊，但 BBC 未确认停止。')
                    require(not cancelled(),'已请求暂停。')
                    tracker.capped=True
                    return tracker
                tracker.capped=True
            if active:
                left=settings.get('run_times')
                require(settings.get('battle_type_index')==0 and str(left).isdigit() and 0<=int(left)<=n,
                        'BBC 模式或剩余次数发生异常变化。')
                if int(left)<n-tracker.won:
                    if mismatch is None:mismatch=now
                    require(now-mismatch<3,'BBC 次数已减少，但未识别到对应结算。请核实进度。')
                else:mismatch=None
                if completed_at and now-completed_at>=45:
                    import navigation
                    # 只在本段全部结算且仍停留于明确的领奖页时接管收尾。
                    def settled(a):
                        result=rv.detect_frame(a)
                        return result['proof'] and (result['kind']=='loot' or
                            (result['kind']=='victory' and navigation.award_prompt(a)))
                    if settled(a):
                        if bridge.state()['device_running']:
                            stop_owned(log)
                        owned=False
                        require(not bridge.state()['device_running'] and settled(dev.snap()[1]),
                                '已结算但领奖页面发生变化，请核对 BBC 和战利品。')
                        log('已核实全部结算并确认 BBC 停止，后续按领奖页衔接。')
                        return tracker
                    require(now-completed_at<65,'已到本段上限，BBC 尚未停止。')
            if k in ('battle','victory','loot','repeat','friend'):last=now
            if k!=prev and k in ('ap','repeat','loot','friend'):
                log('观察 BBC 画面  ·  '+d['evidence'])
            prev=k
            if not active and armed:
                if tracker.won==n:
                    return tracker
                if grace is None:grace=now+3
                require(now<grace,f'BBC 已停止，只核实到 {tracker.won}/{n} 次结算。请手动核实实际进度。')
            if not armed and now-start>=12:
                note=bridge._request('get_ui_status').get('top_label','')
                raise RuntimeError('BBC 未进入运行状态，请展开 BBC 窗口检查第一标签页和阵容。'+note)
            require(now-last<145,'超过 145 秒未识别战斗或结算，暂停检查。')
            require(now<next_deadline,'同一局超过 8 分钟未见结算，请检查进度。')
            if not (score_base and tracker.hits and tracker.fighting):time.sleep(.08)
    except BaseException:
        if owned:stop_owned(log)
        raise
