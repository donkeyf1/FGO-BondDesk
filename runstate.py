"""一次周回独享的进度、执行结果和外部接口。磁盘格式仍由 engine.save 管理。"""
from contextlib import contextmanager
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Callable, Any

import batchcfg


class Action(Enum):
    NEXT = auto()       # 继续当前流程
    SKIP = auto()       # 该步骤无需执行
    RETRY = auto()      # 从已核实的下一局重新调度
    FINISH = auto()     # 已到所选范围终点
    PAUSE = auto()      # 等待玩家操作，已保存断点


@dataclass(frozen=True)
class Result:
    action: Action
    message: str = ''

    @property
    def terminal(self):
        return self.action in (Action.PAUSE, Action.FINISH)


NEXT = Result(Action.NEXT)
SKIP = Result(Action.SKIP)
RETRY = Result(Action.RETRY)


class Interrupt(Enum):
    FULL = '满仓'
    SUPPORT = '支援失效'
    EXIT = '游戏退出'
    STALL = '超时接管'


@dataclass(frozen=True)
class Services:
    save: Callable
    after_batch: Callable
    validate: Callable
    verify_launch: Callable
    refresh_apple: Callable


def feed_message(bundle, after):
    events = [f for f in bundle['feeds'] if f['afterRun'] == after]
    names = '、'.join(f['name'] + (f"（Lv.{f['level']}）" if 'level' in f else '') for f in events)
    timing = f'第 {after} 局后' if after else '规划首局之前'
    return f'{timing}需手动使用梦火，{names}。完成后回到队伍确认页再恢复。' if events else ''


def segment(bundle, first, last):
    step = next(s for s in bundle['steps'] if s['start'] <= first <= s['end'])
    end = min(step['end'], last, first + 499)
    for f in bundle['feeds']:
        if first <= f['afterRun'] < end:
            end = f['afterRun']
    return dict(step, _fixed=bundle.get('_fixed'), _own_only=bundle.get('_own_only', True),
                _forms_ok=bundle.get('_forms_ok') is True), end


@dataclass
class Run:
    bundle: dict
    first: int
    last: int
    dev: Any
    log: Callable
    cancelled: Callable
    progress: Callable
    services: Services
    info: dict
    ack: bool = False
    lanterns: dict | None = None

    number: int = field(init=False)
    step: dict = field(init=False)
    end: int = field(init=False)
    cfg: dict = field(default_factory=dict)
    skipped: int = 0
    extra_count: int = 0
    sent: bool = False
    preparing: bool = False
    prepared_route: str = ''
    feeding: bool = False
    in_battle: bool = False
    live_battle: bool = False
    returned: bool = False
    initial_assist: bool = False
    last_team: dict | None = None
    cleaned_at: tuple | None = None
    stage_hits: dict = field(default_factory=dict)
    recoveries: dict = field(default_factory=dict)
    ce_session: dict = field(default_factory=dict)

    def __post_init__(self):
        self.number = self.first
        self.select(self.first, self.last)

    @property
    def manage(self):
        return self.bundle.get('_embers', {}).get('mode', 'stop') != 'stop'

    @property
    def meter(self):
        return self.bundle.get('_supply')

    @property
    def quest(self):
        return self.bundle['quest']

    def select(self, first, last):
        self.step, self.end = segment(self.bundle, first, last)
        self.step['_ce_session'] = self.ce_session

    def checkpoint(self, status, reason='', pending=False):
        self.services.save(self.bundle, self.number, self.last, status, reason, pending)

    def use_config(self, cfg):
        self.dev.expected = self.cfg = cfg

    def refresh(self):
        self.use_config(self.services.after_batch(self.cfg))

    @contextmanager
    def script(self):
        """脚本作用域包含选助战、出击及段末处理。临时站位由出击模块单独还原。"""
        base = self.cfg
        try:
            with batchcfg.temporary(self.dev, self.bundle, self.step, base) as cfg:
                self.use_config(cfg)
                self.step.update(batchcfg.options(self.bundle, self.step, cfg))
                yield
        finally:
            self.use_config(base)

    def summary(self):
        extra = f'其中梦火前补刷 {self.extra_count} 局。' if self.extra_count else ''
        claimed = int(bool(self.bundle.get('_claim_bond')))
        actual = self.last - self.first + 1 - self.skipped + self.extra_count - claimed
        return (('已补记 1 局。' if claimed else '') +
                f'已核实本次实刷 {actual} 局，提前达标省下 {self.skipped} 局。{extra}BBC 已停止。')
