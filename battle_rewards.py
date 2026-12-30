"""领取已核实结算的奖励，判断 BBC 停机后是否可以交还主流程。"""
from enum import Enum, auto
import time

import resultvision as rv
from settlement import Settlement


class RewardResult(Enum):
    OBSERVE = auto()  # 继续检查本帧的 BBC 状态
    RESCAN = auto()   # 已交互或正在等待奖励动画，取新帧
    FINISHED = auto() # 本批已结束，交还结算状态


class BattleRewards:
    """每批独立持有翻页计时和奖励任务。没有结算提交入口。"""

    def __init__(self, settlement: Settlement, *, custom_runs=False, levels=None):
        self.settlement = settlement
        self.custom_runs = custom_runs
        self.levels = levels
        self.passive_read = False
        self.cards = None
        self.summary_clicked = False
        self.last_reward = 0
        self.last_action = None

    def _click(self, dev, image, card, *, active=None):
        import navigation
        if self.cards is None:
            self.cards = navigation.BondCardTask()
        if active is None:
            return self.cards.step(dev, image, card)
        return self.cards.step(dev, image, card, active=active)

    def step(self, dev, image, kind, *, armed, active, owned, log):
        """BBC 尚在运行时，仅触碰本批已确认的升绊或礼装页。"""
        batch = self.settlement
        tracker = batch.tracker
        self.last_action = None
        if kind == 'battle':
            self.cards = None
            self.last_reward = 0
            self.passive_read = False
        if not (batch.settled_victory and tracker.won and not tracker.fighting
                and not tracker.candidate and batch.mismatch is None
                and kind in ('unknown', 'victory')
                and getattr(image, 'shape', None) == (720, 1280, 3)):
            return RewardResult.OBSERVE
        import navigation
        card = navigation.bond_card_action(image)
        if card and card[0] == navigation.BOND_UP and (active and owned or not active and armed):
            # 识别与原来的关页操作并行。BBC 先关了页面时只校准一次，不补点、不触发早停。
            reading = None
            if self.levels and not self.passive_read:
                reading = self.levels.capture(tracker.won, image)
            clicked = self._click(dev, image, card, active=active)
            self.passive_read = not clicked
            if clicked:
                if self.levels and reading is None:
                    reading = self.levels.capture(tracker.won, image)
                self.last_action = self.last_reward = time.monotonic()
                detector = batch.detector
                options = {'reading':reading} if reading is not None else {}
                if detector and hasattr(type(detector), 'reward') and detector.reward(image, log, **options):
                    tracker.capped = batch.cap_seen = True
                if not active:
                    return RewardResult.RESCAN
            elif not active:
                time.sleep(.2)
                return RewardResult.RESCAN
        elif card and active and owned:
            if self._click(dev, image, card, active=True):
                self.last_action = time.monotonic()
        elif self.cards and not card:
            self.cards.reset_view()
        return RewardResult.OBSERVE

    def _finish(self, dev, image, frame, cancelled, log):
        """末局还可能发多份奖励。每次交互后重新截图，汇总页最多点一次。"""
        kind = frame['kind']
        if (self.settlement.settled_victory and kind in ('unknown', 'victory')
                and getattr(image, 'shape', None) == (720, 1280, 3)):
            import navigation
            card = navigation.bond_card_action(image)
            if card:
                if self._click(dev, image, card):
                    self.last_reward = time.monotonic()
                    batch = self.settlement
                    if (self.levels and card[0] == navigation.BOND_UP and batch.tracker.won
                            and batch.mismatch is None and not batch.tracker.fighting and not batch.tracker.candidate):
                        self.levels.capture(batch.tracker.won, image)
                else:
                    time.sleep(.3)
                return RewardResult.RESCAN
            if frame.get('bond_summary') and not self.summary_clicked:
                dev.guard()
                confirm = dev.snap()[1] if not cancelled() else None
                if confirm is not None and rv.bond_summary(confirm):
                    if self.settlement.pending_scores:
                        self.settlement._late(confirm,kind,time.monotonic(),log)
                    if cancelled():return RewardResult.OBSERVE
                    self.summary_clicked = True
                    log('处理末局牵绊结算，继续检查升绊和礼装奖励。')
                    dev.run('shell', 'input', 'tap', 641, 641)
                    time.sleep(.85)
                    self.last_reward = time.monotonic()
                    return RewardResult.RESCAN
            if self.last_reward and time.monotonic() - self.last_reward < 2:
                time.sleep(.25)
                return RewardResult.RESCAN
        if kind == 'friend':
            import navigation
            navigation.finish_friend(dev, image)
        return RewardResult.FINISHED

    def stopped(self, dev, image, frame, settings, popups, *, grace, now, cancelled, log):
        """仅在 BBC 已运行并转为空闲后调用。单独的奖励页不能证明完成一局。"""
        batch = self.settlement
        tracker = batch.tracker
        detector = batch.detector
        kind = frame['kind']
        if tracker.won == tracker.limit:
            return self._finish(dev, image, frame, cancelled, log)

        need = tracker.limit - tracker.won
        left = settings.get('run_times')
        counter_ok = (settings.get('battle_type_index') == 0
                      and str(left) in (str(need), str(need + 1)))
        stable = not tracker.fighting and batch.mismatch is None and not tracker.candidate
        if (detector and getattr(detector, 'track_partial', False) is True and not tracker.capped
                and tracker.won and stable and batch.settled_victory and kind == 'victory'
                and frame['proof'] and detector.confirmed and counter_ok):
            tracker.partial_caps = set(detector.confirmed)
            return RewardResult.FINISHED
        if (tracker.capped and stable and settings.get('battle_type_index') == 0
                and str(left).isdigit() and need <= int(left) <= need + 1):
            if kind == 'friend':
                import navigation
                navigation.finish_friend(dev, image)
            return RewardResult.FINISHED
        for p in popups:
            if not any(key in p['title'] for key in ('脚本停止','脚本已停止','脚本异常停止','免责声明')):
                raise RuntimeError('BBC 已停止，弹窗需处理，' + p['title'])

        # 可能先看到经验页、升绊或礼装。等待稳定后再请求复核，不能推定满绊。
        if not (now >= grace - 8 and batch.settled_victory and tracker.won
                and stable and kind in ('victory', 'unknown') and counter_ok):
            return RewardResult.OBSERVE
        if (self.custom_runs and not detector and 0 < tracker.won < tracker.limit
                and dev.expected.get('fullFriendshipStop') == 1 and not cancelled()):
            import navigation
            card = navigation.bond_card_action(image)
            if (self.last_reward or card or (kind == 'victory' and frame['proof']
                    and (frame.get('bond_reward') or frame.get('bond_summary')))):
                tracker.reward_stop = True
                page = '羁绊礼装页' if card else '牵绊结算或升级奖励页'
                log(f'BBC 已停在{page}，本批已核实 {tracker.won}/{tracker.limit} 局，保留剩余局数。')
                return RewardResult.FINISHED
        if (detector and not tracker.capped and (kind == 'victory' and frame['proof'] or kind == 'unknown')
                and isinstance(dev.expected, dict) and dev.expected.get('fullFriendshipStop') == 1):
            import navigation
            if (self.last_reward or frame.get('bond_reward')
                    or (kind == 'victory' and navigation.experience_page(image))
                    or navigation.bond_card_action(image)):
                tracker.needs_cap_check = True
                log('BBC 已停在战后奖励页，未捕获全部满绊标记，转到游戏内核对目标等级。')
                return RewardResult.FINISHED
        return RewardResult.OBSERVE
