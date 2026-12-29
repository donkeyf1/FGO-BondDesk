"""梦火名单的七列选人。打开详情后由调用方核对目标卡面与开放等级。"""
import time

import cv2
import numpy as np

import filters
import lantern
from device import require


def _eligible(a):
    """从「可开放」标志推算每张卡的位置。滑动后第一行并不一定完整。"""
    marker = lantern.CONTROLS['eligible'][2]
    candidates = []
    for column in range(7):
        x = 77 + 133 * column
        scores = cv2.matchTemplate(a[210:694, x+16:x+95], marker, cv2.TM_CCOEFF_NORMED)
        for _ in range(4):
            _, score, _, (_, v) = cv2.minMaxLoc(scores)
            if score <= .70:
                break
            y = 210 + v - 52
            if 176 <= y <= 611:
                candidates.append((y, x))
            scores[max(0, v-80):v+80] = -1
    # 同行图标可能有少量像素差。相同头像总是优先点击靠上、靠左的那张。
    while candidates:
        top = min(candidates)[0]
        yield from sorted(((x, y) for y, x in candidates if y <= top + 5))
        candidates = [(y, x) for y, x in candidates if y > top + 5]


def locate(a, sid):
    require(lantern._people(a), '需要七列的牵绊等级上限开放名单。')
    chips = list(lantern.face_templates(sid))
    require(chips, '本机图库缺少目标从者。')
    mask = np.full((67, 81), 255, np.uint8)
    mask[24:48] = 0
    for x, y in _eligible(a):
        roi = a[y+15:y+102, x+6:x+107]
        for chip in chips:
            scores = cv2.matchTemplate(roi, chip, cv2.TM_CCOEFF_NORMED, mask=mask)
            if np.any(np.isfinite(scores) & (scores >= .89)):
                return x+56, y+60
    raise lantern.NotEligible('本页未找到可开放的目标从者。')


def _hit(a, sid):
    try:
        return lantern.target(a, sid)
    except lantern.NotEligible:
        return None


class _FilterDevice:
    """仅将核实的梦火列表映射为从者筛选入口，不改变常规换队的页面识别。"""
    batch_formation = False

    def __init__(self, dev):
        self.dev = dev

    def __getattr__(self, name):
        return getattr(self.dev, name)

    def peek(self):
        raw, a, kind = self.dev.peek()
        if filters.sv_dialog(a):
            return raw, a, None
        return raw, a, 'sv' if lantern._people(a) else 'other'

    def wait(self, pages, limit):
        require(pages == ('sv',), '梦火筛选仅允许返回从者名单。')
        a = lantern.wait(self.dev, lantern._people, limit, label='梦火筛选后的从者名单')
        return None, a, 'sv'


def _thumb(a):
    # 梦火列表右侧还有强化结果预览，滚动条在 x=1012 而非常规从者列表最右侧。
    rows = np.flatnonzero(a[200:695, 1007:1018].min(axis=2).mean(axis=1) > 160)
    if len(rows) < 4:
        return None
    require(len(rows) >= 10 and np.diff(rows).max() <= 3, '梦火名单滚动条不完整，无法判断是否翻到底。')
    return int(rows[0])+200, int(rows[-1])+200


def _scroll(dev, a, direction, active):
    dev.guard()
    b = dev.snap()[1]
    require(lantern._people(b) and filters.button(b, 'sv') is active and _thumb(a) == _thumb(b),
            '梦火名单或筛选状态已变化，未滑动。')
    require(not dev.cancelled(), '已暂停。')
    y, end = (278, 584) if direction < 0 else (584, 278)
    dev.run('shell', 'input', 'swipe', 578, y, 578, end, 580)
    time.sleep(.65)
    previous = None
    for _ in range(10):
        b = dev.snap()[1]
        if lantern._people(b) and filters.button(b, 'sv') is active:
            if previous is not None and _thumb(previous) == _thumb(b):
                delta = cv2.absdiff(previous[197:690, 79:990], b[197:690, 79:990])
                if (delta.max(axis=2) > 40).mean() < .08:
                    return b
            previous = b
        else:
            previous = None
        time.sleep(.13)
    raise RuntimeError('梦火翻页后名单未稳定或筛选已变化，未选人。')


def _scan(dev, a, sid, active):
    require(lantern._people(a) and filters.button(a, 'sv') is active, '无法核对梦火列表或筛选状态。')
    point = _hit(a, sid)
    pages = 0
    # 先从原位置找回顶部，随后向下逐页覆盖。七列满仓也能覆盖，始终有界。
    for direction in (-1, 1):
        stuck = 0
        while point is None:
            thumb = _thumb(a)
            if not thumb:
                if active is False:
                    # 没看见滑块也可能是遮挡。只有短名单在两个方向都无法滚动时才算查完。
                    b = _scroll(dev, a, direction, active)
                    point = _hit(b, sid)
                    if point:
                        return b, point
                    delta = cv2.absdiff(a[197:690, 79:990], b[197:690, 79:990])
                    require(_thumb(b) is None and (delta.max(axis=2)>40).mean() < .08,
                            '未识别滚动条但梦火名单发生变化，未判定羁绊不足。')
                    a = b
                break
            if (direction < 0 and thumb[0] <= 209) or (direction > 0 and thumb[1] >= 686):
                break
            require(pages < 240, '梦火名单翻页次数异常，未完成查找。')
            b = _scroll(dev, a, direction, active)
            pages += 1
            after = _thumb(b)
            require(after is not None, '梦火翻页后滚动条消失，未确认列表范围。')
            step = direction * (after[0] - thumb[0])
            require(step >= -2, '梦火名单滑动方向异常，未完成查找。')
            stuck = stuck+1 if step <= 2 else 0
            require(stuck < 2, '梦火滚动条未到边界且两次未移动，请检查名单。')
            a = b
            point = _hit(a, sid)
            dev.log(f'梦火名单翻页 {pages} · 滑块 {thumb} → {after}。')
    return a, point


def _clear(dev):
    """旧筛选可能不属于本次目标。只在已核实的筛选窗口重置，并等待蓝色按钮。"""
    dev.guard()
    a = dev.snap()[1]
    if lantern._people(a):
        state = filters.button(a, 'sv')
        if state is not True:
            return a
        filters.Menu(_FilterDevice(dev), (None, a, 'sv'))
    else:
        require(filters.sv_dialog(a), '未确认梦火筛选窗口或名单。')
    for x in (222, 1055):
        dev.guard()
        require(filters.sv_dialog(dev.snap()[1]), '梦火筛选弹窗已变化，未提交。')
        dev.run('shell', 'input', 'tap', x, 635)
        time.sleep(.27)
    return lantern.wait(dev, lambda b: lantern._people(b) and filters.button(b, 'sv') is False,
                        5, label='清除梦火名单筛选')


def _find(dev, a, sid):
    point = _hit(a, sid)
    if point:
        dev.log('梦火目标已在当前页，直接选择。')
        return point
    primary = filters.options(sid)[0]
    group = filters.options(sid, False)[0]
    if primary and filters.button(a, 'sv') is not None:
        adapter = _FilterDevice(dev)
        for stars in (True, False):
            if not stars and (not group or group == primary or adapter.sv_group_only):
                break
            try:
                _, a, _ = filters.servants(adapter, (None, a, 'sv'), sid, stars)
                a, point = _scan(dev, a, sid, True)
            except RuntimeError as exc:
                require(not dev.cancelled(), '已暂停。')
                dev.log(f'梦火筛选未完成，尝试清除条件并检查名单 · {exc}')
                break
            if point:
                return point
    dev.log('梦火目标未命中，清除已有筛选并检查全部名单。')
    a = _clear(dev)
    active = filters.button(a, 'sv')
    a, point = _scan(dev, a, sid, active)
    if point:
        return point
    require(active is False, '无法核实已清除梦火筛选，未判定羁绊不足。')
    raise lantern.NotEligible('已检查梦火可开放名单，未找到可开放的目标从者。')


def select(dev, a, sid):
    point = _find(dev, a, sid)
    lantern.press(dev, lambda b: lantern._people(b) and _hit(b, sid) == point, point, seconds=5)
    return point
