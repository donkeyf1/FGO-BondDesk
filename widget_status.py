"""Read-only projection of an automatic run for the web UI and desktop window."""
import threading
import time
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


def _earnings(data, count):
    # The browser computes the same estimates for the earnings panel. A late
    # response may refer to a different settlement, tab, or a previous run.
    if not isinstance(data, dict) or data.get('completed') != count:
        return None
    values = (data.get('cards'), data.get('quartz'))
    if all(type(n) is int and 0 <= n <= 10**12 for n in values):
        return values
    return None


class RunDisplay:
    def __init__(self, root, clock=time.monotonic, factory=None):
        self.path = Path(root) / 'widget.json'
        self.clock, self.factory = clock, factory
        self.lock = threading.RLock()
        self.changed = threading.Condition(self.lock)
        self.window = None
        self.visible = self.topmost = False
        self.error = ''
        self.revision = 0
        self.job = self.key = self.reason = self.detail = ''
        self.current = 'idle'
        self.started = None
        self.elapsed = self.completed = self.total = self.first = self.last = 0
        self.amounts = None
        self.rewards = []

    def restore(self):
        try:
            data = local_data.load(self.path, {})
            self.configure(data.get('visible') is True, data.get('topmost') is True, save=False)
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

    def configure(self, visible, topmost, save=True):
        if type(visible) is not bool or type(topmost) is not bool:
            raise ValueError('小窗选项无效。')
        with self.lock:
            self.visible, self.topmost = visible, topmost
            self.error = ''
            self.revision += 1
            self.changed.notify_all()
            if save:
                try:
                    local_data.write(self.path, dict(visible=visible, topmost=topmost))
                except OSError:
                    self.error = '设置仅本次生效，请检查本机存档目录。'
            try:
                if visible and self.window is None:
                    factory = self.factory
                    if factory is None:
                        from widget_window import WidgetWindow
                        factory = WidgetWindow
                    self.window = factory(self.snapshot, self._closed, self._failure,
                                          self.path.with_name('widget-position.json'))
                if self.window:
                    self.window.configure(visible, topmost)
            except Exception:
                self._failure('小窗无法显示，请重新开启。')
            return self.state()

    def shutdown(self):
        if self.window:
            self.window.shutdown()

    def begin(self, job, key, total, history, first, last, seed):
        with self.lock:
            self.job, self.key, self.total = job, key, total
            self.first, self.last = first, last
            self.completed = sum(b-a+1 for a, b in history.get('intervals', []))
            self.completed += sum(map(len, history.get('extras', {}).values()))
            self.amounts = _earnings(seed, self.completed)
            self.rewards.clear()
            self.current, self.reason, self.detail = 'running', '', ''
            self.elapsed, self.started = 0, self.clock()
            self.changed.notify_all()

    def phase(self, name):
        with self.lock:
            if self.started is not None:
                self.current = name

    def advance(self):
        with self.lock:
            if self.started is not None:
                self.completed += 1
                self.changed.notify_all()

    def wait(self, job, completed, timeout=10):
        """Let a minimized results page recalculate rewards immediately on settlement."""
        with self.changed:
            return self.changed.wait_for(
                lambda: self.job != job or self.completed != completed
                or self.started is None or not self.visible, timeout)

    def update_rewards(self, data):
        with self.lock:
            amounts = _earnings(data, self.completed)
            if (not self.job or amounts is None or data.get('job') != self.job
                    or data.get('key') != self.key):
                return False
            now = self.clock()
            self.rewards = [(end, name) for end, name in self.rewards if end > now]
            if self.amounts and self.current not in ('paused', 'error'):
                for key, old, new in zip(('cards', 'quartz'), self.amounts, amounts):
                    if new > old and all(name != key for _, name in self.rewards):
                        start = self.rewards[-1][0] if self.rewards else now
                        self.rewards.append((start + 8, key))
            self.amounts = amounts
            return True

    def _ms(self, now):
        return self.elapsed if self.started is None else max(0, int(1000 * (now-self.started)))

    def finish(self, stopped, failed, text):
        with self.lock:
            self.elapsed = self._ms(self.clock())
            self.started = None
            self.current = 'paused' if stopped else 'error' if failed else 'done'
            if stopped or failed:
                self.rewards.clear()
            self.detail = str(text or '')[:600]
            self.reason = _reason(self.detail) if self.current == 'error' else ''
            self.changed.notify_all()

    def state(self):
        with self.lock:
            return dict(visible=self.visible, topmost=self.topmost, error=self.error, revision=self.revision,
                        job=self.job, key=self.key, first=self.first, last=self.last,
                        completed=self.completed, running=self.started is not None, elapsedMs=self._ms(self.clock()))

    def snapshot(self):
        with self.lock:
            now = self.clock()
            phase = self.current
            if phase in ('running', 'done'):
                phase = next((name for end, name in self.rewards if end > now), phase)
            cards, quartz = self.amounts or (None, None)
            return dict(phase=phase, reason=self.reason, detail=self.detail,
                        elapsed=self._ms(now)//1000, completed=self.completed, total=self.total,
                        cards=cards, quartz=quartz)
