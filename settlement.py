"""一批战斗的结算证据与记账。只读取画面，绝不点击、启动或重放回调。"""
import time

import resultvision as rv
from device import require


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
        self.reward_stop=False
        self.partial_caps=set()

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

    def accept(self,d,now=None,*,wake_drop=False):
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
            # 解挂时可能只剩一帧。仍需已见到本局战斗、明确结果画面和本批恰好减一次。
            if kind!='victory' or self.hits>=2 or wake_drop:
                self.fighting=False
                self.won+=1
                self.last_result=d['evidence']
                if kind=='victory':self.victory_at=now
                self.hits=0
                return True
        return False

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


def overflow_clear(tracker,settings,mismatch):
    # The counter may veto a handoff, but can never prove a victory itself.
    return (not tracker.fighting and not tracker.hits and not tracker.candidate
            and tracker.late_loot is None and mismatch is None
            and settings.get('battle_type_index')==0
            and str(settings.get('run_times'))==str(tracker.limit-tracker.won))


class Settlement:
    """用连续画面确认结算。BBC 剩余次数只能辅助对账，不能独立推进局号。"""

    def __init__(self, tracker, commit, *, score_base=None, detector=None, order=None, update_scores=None):
        self.tracker = tracker
        self.commit = commit
        self.update_scores = update_scores
        self.pending_scores = None
        self.score_base = score_base
        self.detector = detector
        self.order = order
        self.cap_seen = False
        self.settled_victory = False
        self.mismatch = None
        self.handoff = Handoff()
        self._reset_scores()

    def _reset_scores(self):
        self.obs = None
        self.first_frame = None
        if self.score_base:
            from bondscore import Observations
            self.obs = Observations(self.score_base)

    @property
    def reading(self):
        return self.pending_scores is not None or bool((self.score_base or self.detector)
                    and self.tracker.hits and self.tracker.fighting)

    def _rows(self):
        rows = self.obs.result() if self.score_base else None
        if rows and self.order:
            rows = [rows[i] for i in self.order]
        return rows

    def _read(self, image, log):
        try:
            self.obs.see(image)
        except Exception as exc:
            if not getattr(self, '_score_warning', False):
                log(f'本帧羁绊读取失败（{type(exc).__name__}），缺少的读数按方案估算。')
                self._score_warning = True

    def _late(self, image, kind, now, log):
        # 使用监听循环已有的后续帧。绝不再发结算、补给或点击，也不阻塞停止。
        number, start = self.pending_scores
        if (number != self.tracker.won or self.tracker.fighting or
                kind not in ('victory','bond','unknown') or (kind=='unknown' and now-start > 45)):
            self.pending_scores = None
            self._reset_scores()
            return
        self._read(image, log)
        rows = self._rows()
        if rows == self.tracker.scores.get(number):
            return
        try:
            self.update_scores(number, rows)
        except Exception as exc:
            log(f'已保留结算，羁绊补录失败（{type(exc).__name__}），继续使用原读数或估算。')
            return
        self.tracker.scores[number] = rows

    def sample(self, dev, image, frame, now, *, armed, active, cancelled, log, wake_drop=False):
        """先确认战果，再按自有站位补读羁绊。返回本帧是否新增结算。"""
        tracker = self.tracker
        kind = frame['kind']
        if self.pending_scores is not None:
            self._late(image, kind, now, log)
        if kind in ('battle', 'repeat', 'loot', 'friend'):
            self.first_frame = None
            if self.detector:
                self.detector.hits = 0
            self.cap_seen = self.settled_victory = False
        if kind == 'victory' and frame['proof']:
            if self.detector and (tracker.fighting or self.settled_victory):
                self.cap_seen = self.detector.see(image) or self.cap_seen
            if self.score_base and tracker.fighting:
                # 旧回放接口及漏局校验需要立即读取。常规周回保留首帧，落账后再做数字识别。
                if self.update_scores and not tracker.candidate:
                    if not tracker.hits:self.first_frame = image
                else:self._read(image, log)
        accepted = (armed or active) and tracker.accept(frame, now,wake_drop=wake_drop)
        if accepted:
            self.settled_victory = kind == 'victory'
            if self.score_base or self.detector:
                tracker.account(self._rows(), self.commit)
                if self.settled_victory and self.score_base and self.update_scores:
                    self.pending_scores = (tracker.won, now)
                    if self.first_frame is not None:
                        self._read(self.first_frame, log)
                        self.first_frame = None
                    self._late(image, kind, now, log)
                else:
                    self._reset_scores()
            else:
                self.commit(tracker.won, frame['evidence'])
        if self.cap_seen and self.settled_victory and tracker.won:
            if not tracker.capped and active and tracker.won < tracker.limit:
                log('本段目标已满绊，等待 BBC 自行停止，期间仍按实际结算记账。')
            tracker.capped = True
        return accepted

    def reconcile(self, image, frame, settings, now, *, armed, active, log):
        """在奖励处理后对账，必要时补记有独立战后证据的一局。"""
        tracker = self.tracker
        left = settings.get('run_times')
        assist = False
        if (frame['kind'] == 'unknown' and tracker.fighting
                and str(left) == str(tracker.limit - tracker.won - 1)
                and getattr(image, 'shape', ()) == (720, 1280, 3)):
            import navigation
            assist = navigation.assist_page(image)
        updated = armed and self.handoff.sample(tracker, settings, frame, now, assist)
        if updated:
            self.commit(tracker.won, tracker.last_result)
            self._reset_scores()
        remaining = tracker.limit - tracker.won
        if str(left) == str(remaining):
            self.mismatch = None
        if active:
            require(settings.get('battle_type_index') == 0 and str(left).isdigit()
                    and 0 <= int(left) <= tracker.limit, 'BBC 模式或剩余次数发生异常变化。')
            if int(left) < remaining:
                if self.mismatch is None:
                    self.mismatch = now
                    log('BBC 计数先于结算更新，继续观察战后画面并自动对账。')
            else:
                self.mismatch = None
        return updated
