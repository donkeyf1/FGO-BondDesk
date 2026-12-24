"""Per-stage bond caps. Planned run numbers and actual victories are distinct."""
from functools import lru_cache
import cv2
import numpy as np
from device import require
import resultvision as rv


def validate(bundle, items):
    """Only the plan's own members can supply evidence. Never create a feed."""
    steps = {s['end']: s for s in bundle['steps']}
    require(type(items) is list and len(items) <= len(steps), '分段满绊目标无效。')
    due = {}
    for f in bundle['feeds']:
        due.setdefault(f['afterRun'], {})[f['id']] = (f.get('level') or 0) - 1
        if f.get('filledAfter'):
            due.setdefault(f['filledAfter'], {})[f['id']] = f.get('level')
    goals = {}
    for row in items:
        require(type(row) is dict and set(row) == {'end', 'targets'}, '分段目标格式无效。')
        end = row['end']
        require(type(end) is int and end in steps and end not in goals, '满绊目标的段末不匹配。')
        own = {s['id'] for s in steps[end]['slots'] if s['id']}
        entries = row['targets']
        require(type(entries) is list and 1 <= len(entries) <= 5, '目标数量异常。')
        target = {}
        for pair in entries:
            require(type(pair) is list and len(pair) == 2, '缺少满绊目标。')
            sid, level = pair
            require(type(sid) is int and str(sid) in own and sid not in target
                    and type(level) is int and 10 <= level <= 15, '满绊目标与本段自有编队不符。')
            target[sid] = level
        require(all(target.get(sid) == lv for sid, lv in due.get(end, {}).items()),
                '段末的梦火时点和满绊目标不一致。')
        goals[end] = target
    return goals


def columns(step, team):
    """Map result order back to planner order, including BBC locks and bench swaps."""
    planned = [s['id'] for s in step['slots'] if s['id']]
    actual = [str(sid) for i, sid in enumerate(team['target_ids'], 1) if i != team['support']]
    require(len(set(planned)) == len(actual) == 5 and set(planned) == set(actual),
            '无法对应实际编队与规划中的五个自有位置，未启动。')
    return [actual.index(sid) for sid in planned]


@lru_cache(maxsize=8)
def templates(root, name):
    # Match the two CN scales used by the existing battle-result detector.
    path = root / 'BBchannel/assets/battle/CH' / (name + '.png')
    im = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
    require(im is not None, 'BBC 的羁绊结算模板无法读取。')
    return tuple(cv2.resize(im, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
                 for s in (2/3, .66, .72, 1.0))


def matches(area, refs, limit=.88):
    for ref in refs:
        h, w = ref.shape[:2]
        if area.shape[0] < h or area.shape[1] < w:
            continue
        _, value, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(area, ref, cv2.TM_CCOEFF_NORMED))
        if value >= limit and cv2.absdiff(area[y:y+h, x:x+w], ref).mean() < 35:
            return True
    return False


def bond_page(frame):
    # Used only after the blue battle-result heading has been verified.
    return frame.shape == (720, 1280, 3) and matches(
        frame[139:225, 52:225], templates(rv.MAA, 'jbup'), .85)


class CapDetector:
    """Require MAX in every target column on two samples of the same victory."""
    def __init__(self, step, order, goals):
        own = [s for s in step['slots'] if s['id']]
        self.indices = [order[i] for i, s in enumerate(own) if int(s['id']) in goals]
        require(goals and len(self.indices) == len(goals), '本段满绊目标无法定位。')
        self.refs = templates(rv.MAA, 'jbMax')
        templates(rv.MAA, 'jbup')
        self.hits = 0

    def see(self, frame):
        if not bond_page(frame):
            self.hits = 0
            return False
        for i in self.indices:
            x = 85 + int(222.6*i)
            if not matches(frame[481:567, x+3:x+217], self.refs):
                self.hits = 0
                return False
        self.hits += 1
        return self.hits >= 2

