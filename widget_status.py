"""Read-only projection of an automatic run for the web UI and desktop window."""
import threading
import time
import secrets
from collections import deque
from pathlib import Path

import local_data


def _reason(text):
    for words, label in [
        (('支援角色不存在', '助战失效'), '助战失效'),
        (('截图', 'ADB', '模拟器'), '设备连接'),
        (('梦火', '上限开放'), '梦火待核对'),
        (('行动力', '苹果', '补给'), '补给待核对'),
        (('种火', '满仓'), '背包待处理'),
        (('礼装',), '礼装待核对'),
        (('从者', '编队', '编成'), '编队待核对'),
        (('BBC',), '检查 BBC'),
    ]:
        if any(word in text for word in words):
            return label
    return '查看手帐'


_REWARD_DETAILS = ('quartzTarget', 'cardsTarget', 'lanterns', 'lanternsTarget')
_UNCHANGED = object()


def _earnings(data, count):
    # The browser computes the same estimates for the earnings panel. A late
    # response may refer to a different settlement, tab, or a previous run.
    if not isinstance(data, dict) or type(data.get('completed')) is not int or data['completed'] != count:
        return None
    values = (data.get('cards'), data.get('quartz'))
    details = tuple(data[k] for k in _REWARD_DETAILS if data.get(k) is not None)
    if all(type(n) is int and 0 <= n <= 10**12 for n in values + details):
        return values
    return None


class RunDisplay:
    def __init__(self, root, clock=time.monotonic, factory=None, action=None):
        self.path = Path(root) / 'widget.json'
        self.clock, self.factory = clock, factory
        self.action = action
        self.control = None
        self.title = self.resume_token = self.action_note = ''
        self.resume_until = 0
        self.can_resume = False
        self.lock = threading.RLock()
        self.changed = threading.Condition(self.lock)
        self.window = None
        self.visible = self.topmost = False
        self.characters = True
        self.loot_drops = True
        self.error = ''
        self.revision = 0
        self.data_revision = 0
        self.job = self.key = self.reason = self.detail = ''
        self.current = 'idle'
        self.started = None
        self.elapsed = self.completed = self.total = self.first = self.last = 0
        self.amounts = None
        self.tea_ranges = deque()
        self.tea_target = self.tea_used = 0
        self._set_supply(None)
        self.reward_details = dict.fromkeys(_REWARD_DETAILS)
        self.rewards = []
        self.skipped = self.extra = self.session_runs = self.recovered = 0
        self.cursor = self.last_run = self.last_move = 0
        self.warning = self.module = ''
        self.report = None
        self._reset_health()

    def _reset_health(self):
        self.contacts = {}
        self.team = None
        self.switches = self.stalls = self.ai_calls = self.ai_resolved = 0

    def observe(self, *, bbc='', device='', team=None, event=''):
        """接收已有操作的回报。小窗本身不发送探测指令，也不重置卡顿计时。"""
        with self.lock:
            if self.started is None:
                return
            for key, text in [('bbc', bbc), ('device', device)]:
                if text:
                    self.contacts[key] = (text, self.clock())
            if team is not None:
                if self.team is not None and self.team != team:
                    self.switches += 1
                self.team = team
            if event == 'stall':
                self.stalls += 1
            elif event == 'ai':
                self.ai_calls += 1
            elif event == 'resolved':
                self.ai_resolved += 1

    def _contact(self, key, now):
        if key not in self.contacts:
            return '待检测'
        text, stamp = self.contacts[key]
        return text if now - stamp < 45 else '待更新'

    def restore(self):
        try:
            data = local_data.load(self.path, {})
            self.configure(data.get('visible') is True, data.get('topmost') is True,
                           characters=data.get('characters') is not False,
                           loot_drops=data.get('lootDrops') is not False, save=False)
        except (OSError, ValueError, AttributeError):
            self._failure('小窗偏好读取失败，请在应用设置中重新开启。')

    def _failure(self, message):
        with self.lock:
            self.visible = False
            self.error = message
            self.revision += 1
            self.changed.notify_all()

    def _closed(self):
        with self.lock:
            self.configure(False, self.topmost)

    def _menu(self, command, snapshot):
        # 不持有 display 锁去等待 Jobs 锁。窗口回调不在此线程连接 BBC。
        try:
            if command in ('pin', 'unpin'):
                with self.lock:
                    if self.visible:
                        self.configure(True, command == 'pin')
            elif self.action:
                self.action(command, snapshot)
        except Exception:
            with self.lock:
                self.action_note = '操作未完成，请回到手帐核对任务。'

    def request_resume(self):
        with self.lock:
            if self.can_resume and self.started is None and not self._resume():
                self.resume_token = secrets.token_hex(8)
                self.resume_until = self.clock() + 25
                self.action_note = '正在打开手帐的继续确认页…'
                self.changed.notify_all()

    def invalidate_resume(self):
        with self.lock:
            self.can_resume = False
            self.resume_token = self.action_note = ''
            self.changed.notify_all()

    def _resume(self):
        if self.resume_token and self.clock() >= self.resume_until:
            self.resume_token = ''
            self.action_note = '未找到原方案页面，请在手帐中打开「上次周回」。'
        return self.resume_token

    def claim_resume(self, token):
        with self.lock:
            if not token or token != self._resume() or not self.can_resume:
                return False
            self.resume_token = ''
            self.action_note = '请在手帐中确认剩余范围和消耗设置。'
            return True

    def configure(self, visible, topmost, save=True, *, characters=_UNCHANGED, loot_drops=_UNCHANGED):
        if (type(visible) is not bool or type(topmost) is not bool
                or any(v is not _UNCHANGED and type(v) is not bool for v in (characters,loot_drops))):
            raise ValueError('小窗选项无效。')
        with self.lock:
            self.visible, self.topmost = visible, topmost
            if characters is not _UNCHANGED:
                self.characters = characters
            if loot_drops is not _UNCHANGED:
                self.loot_drops = loot_drops
            if not visible:
                self.resume_token = self.action_note = ''
            self.error = ''
            self.revision += 1
            self.changed.notify_all()
            if save:
                try:
                    local_data.write(self.path, dict(visible=visible, topmost=topmost,
                                                     characters=self.characters, lootDrops=self.loot_drops))
                except OSError:
                    self.error = '设置仅本次生效，请检查本机存档目录。'
            try:
                if visible and self.window is None:
                    factory = self.factory
                    if factory is None:
                        from widget_window import WidgetWindow
                        factory = WidgetWindow
                    self.window = factory(self.snapshot, self._closed, self._failure,
                                          self.path.with_name('widget-position.json'), on_action=self._menu)
                if self.window:
                    self.window.configure(visible, topmost)
            except Exception:
                self._failure('小窗无法显示，请重新开启。')
            return self.state()

    def shutdown(self):
        if self.window:
            self.window.shutdown()

    def begin(self, job, key, total, history, first, last, seed, *, title='', control=None, supply=None, steps=()):
        with self.lock:
            self.title, self.control = title, control
            self.can_resume = False
            self.resume_token = self.action_note = ''
            self.job, self.key, self.total = job, key, total
            self.first, self.last = first, last
            # 只取本次启动范围。按已验证、按局号排序的编成段计数，不展开整份方案。
            self.tea_ranges = deque((max(first, s['start']), min(last, s['end'])) for s in steps
                                    if s.get('tea') and s['start'] <= last and s['end'] >= first)
            self.tea_target = sum(b-a+1 for a, b in self.tea_ranges)
            self.tea_used = 0
            self.completed = sum(b-a+1 for a, b in history.get('intervals', []))
            self.extra = sum(map(len, history.get('extras', {}).values()))
            self.completed += self.extra
            self.skipped = sum(c['end']-c['after'] for c in history.get('cuts', []))
            self.amounts = _earnings(seed, self.completed)
            self.report = None
            self._reset_health()
            self.initial_extra, self.initial_skip = self.extra, self.skipped
            self.seed = {k: seed.get(k) for k in ('cards','quartz','lanterns')} if self.amounts else None
            self._set_supply(supply)
            self.reward_details = {k: seed.get(k) if self.amounts else None for k in _REWARD_DETAILS}
            self.rewards.clear()
            self.current, self.reason, self.detail = 'running', '', ''
            self.elapsed, self.started = 0, self.clock()
            self.session_runs = self.recovered = 0
            self.cursor = first
            self.last_run = self.last_move = self.started
            self.module, self.warning = '启动核对', ''
            self.changed.notify_all()

    def _set_supply(self, stats):
        # Meter.stats 的 estimate 已含实读。使用绝对值覆盖，不能叠加同一笔补给。
        stats = stats or {}
        estimate = stats.get('estimate')
        self.apples_estimated = estimate is not None
        fruit = estimate if self.apples_estimated else stats.get('fruit')
        self.apples = dict(fruit, stones=stats.get('stones', 0)) if fruit is not None else None
        self.apples_unknown = stats.get('unknown', 0)

    def update_supply(self, stats):
        with self.lock:
            if self.started is not None:
                previous = self.apples, self.apples_estimated, self.apples_unknown
                self._set_supply(stats)
                if previous != (self.apples, self.apples_estimated, self.apples_unknown):
                    self.touch()

    def touch(self):
        with self.changed:
            self.data_revision += 1
            self.changed.notify_all()

    def phase(self, name):
        with self.lock:
            if self.started is not None:
                if self.current != name:
                    self.pulse()
                self.current = name

    def pulse(self, *, module='', warning='', recovered=False):
        """Only existing worker observations may update the live status."""
        with self.lock:
            if self.started is None:
                return
            if module:
                self.module = module
            if recovered:
                self.recovered += 1
            if not warning:
                self.last_move = self.clock()
            self.warning = warning

    def advance(self, *, number=None, extra=False):
        with self.lock:
            if self.started is not None:
                self.completed += 1
                if extra:
                    self.extra += 1
                else:
                    settled = self.cursor if number is None else number
                    # 提前收段的余量不计消耗。已结算的用壶局号从队首移除，补记也不会重计。
                    while self.tea_ranges and self.tea_ranges[0][1] < settled:
                        self.tea_ranges.popleft()
                    if self.tea_ranges and self.tea_ranges[0][0] <= settled:
                        _, end = self.tea_ranges.popleft()
                        self.tea_used += 1
                        if settled < end:
                            self.tea_ranges.appendleft((settled+1, end))
                    self.cursor = settled + 1
                self.session_runs += 1
                self.last_run = self.clock()
                self.pulse()
                self.changed.notify_all()

    def cut(self, after, end):
        with self.lock:
            if self.started is not None:
                self.skipped += end - after
                self.cursor = end + 1
                self.pulse()
                self.touch()

    def _metrics(self, now):
        if not self.job:
            return {}
        # 计划进度不含补刷。保留 completed 与页面收益回执的实际结算口径。
        progress = min(self.total, self.completed - self.extra + self.skipped)
        metrics = dict(planned=progress, skipped=self.skipped, extra=self.extra,
                       sessionRuns=self.session_runs, recovered=self.recovered,
                       bbcStatus=self._contact('bbc',now), deviceStatus=self._contact('device',now),
                       switches=self.switches, stalls=self.stalls, aiCalls=self.ai_calls, aiResolved=self.ai_resolved)
        if self.tea_target:
            metrics.update(teaUsed=self.tea_used, teaTarget=self.tea_target)
        if self.started is None:
            return metrics
        duration = max(0, int(now - self.last_run))
        average = (self.last_run-self.started)/self.session_runs if self.session_runs else None
        remaining = max(0, self.last-self.cursor+1)
        eta = None
        if average and remaining and not self.warning and not (self.control and self.control.mode):
            eta = round(average*(remaining-1) + max(0, average-duration))
            if not eta:
                eta = None
        return dict(metrics, module=self.module, warning=self.warning,
                    sinceMove=max(0,int(now-self.last_move)), roundSeconds=duration,
                    average=round(average) if average else None, eta=eta)

    def wait(self, job, completed, timeout=10, *, resume_only=False, data_revision=None):
        """Let a minimized results page recalculate rewards immediately on settlement."""
        with self.changed:
            if resume_only:
                return self.changed.wait_for(lambda: self.job != job or not self.visible
                    or not self.can_resume or bool(self._resume()), timeout)
            return self.changed.wait_for(
                lambda: self.job != job or self.completed != completed
                or self.started is None or (not self.visible if data_revision is None
                                            else self.data_revision != data_revision), timeout)

    def update_rewards(self, data):
        with self.lock:
            amounts = _earnings(data, self.completed)
            if (not self.job or amounts is None or data.get('job') != self.job
                    or data.get('key') != self.key or data.get('dataRevision',self.data_revision)!=self.data_revision):
                return False
            now = self.clock()
            self.rewards = [(end, name) for end, name in self.rewards if end > now]
            if self.amounts and self.current not in ('paused', 'error'):
                for key, old, new in zip(('cards', 'quartz'), self.amounts, amounts):
                    if new < old:
                        self.rewards = [(end,name) for end,name in self.rewards if name != key]
                    if new > old and all(name != key for _, name in self.rewards):
                        start = self.rewards[-1][0] if self.rewards else now
                        self.rewards.append((start + 8, key))
            self.amounts = amounts
            # 旧页面仍可推送收益，不清空同一任务中已经收到的目标。
            self.reward_details.update((k, data[k]) for k in _REWARD_DETAILS if k in data)
            return True

    def _ms(self, now):
        return self.elapsed if self.started is None else max(0, int(1000 * (now-self.started)))

    def finish(self, stopped, failed, text, *, can_resume=False):
        with self.lock:
            self.control = None
            self.can_resume = can_resume
            self.elapsed = self._ms(self.clock())
            self.started = None
            self.current = 'paused' if stopped else 'error' if failed else 'done'
            if stopped or failed:
                self.rewards.clear()
            self.detail = str(text or '')[:600]
            self.reason = _reason(self.detail) if self.current == 'error' else ''
            if self.job:
                self.report = dict(phase=self.current,elapsedMs=self.elapsed,runs=self.session_runs,
                                   extra=self.extra-self.initial_extra,skipped=self.skipped-self.initial_skip,
                                   switches=self.switches,recovered=self.recovered,stalls=self.stalls,
                                   aiCalls=self.ai_calls,aiResolved=self.ai_resolved,apples=self.apples,
                                   applesEstimated=self.apples_estimated,applesUnknown=self.apples_unknown,seed=self.seed)
                if self.tea_target:
                    self.report.update(teaUsed=self.tea_used, teaTarget=self.tea_target)
            self.changed.notify_all()

    def state(self):
        with self.lock:
            now = self.clock()
            return dict(visible=self.visible, topmost=self.topmost, characters=self.characters,
                        lootDrops=self.loot_drops, phase=self.current,
                        error=self.error, revision=self.revision, dataRevision=self.data_revision,
                        pausing=self.control.mode if self.control else '', canResume=self.can_resume,
                        resumeRequest=self._resume(),
                        job=self.job, key=self.key, first=self.first, last=self.last, report=self.report,
                        completed=self.completed, running=self.started is not None, elapsedMs=self._ms(now),
                        **self._metrics(now))

    def snapshot(self):
        with self.lock:
            self._resume()
            now = self.clock()
            phase = self.current
            if phase in ('running', 'done'):
                phase = next((name for end, name in self.rewards if end > now), phase)
            cards, quartz = self.amounts or (None, None)
            return dict(phase=phase, reason=self.reason, detail=self.detail, characters=self.characters,
                        lootDrops=self.loot_drops,
                        job=self.job, key=self.key, title=self.title, first=self.first, last=self.last,
                        pausing=self.control.mode if self.control else '', canResume=self.can_resume,
                        actionNote=self.action_note, running=self.started is not None, topmost=self.topmost,
                        elapsed=self._ms(now)//1000, completed=self.completed, total=self.total,
                        apples=self.apples.copy() if self.apples is not None else None,
                        applesEstimated=self.apples_estimated, applesUnknown=self.apples_unknown,
                        cards=cards, quartz=quartz, **self.reward_details, **self._metrics(now))
