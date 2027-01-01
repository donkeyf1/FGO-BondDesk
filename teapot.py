"""国服茶壶控制。只在 BBC 接管前或测试器明确请求时修改游戏开关。"""
import time
from dataclasses import dataclass

import cv2

import gear
from device import require


TEAM_BUTTON = (884, 679)
PANEL_DONE = (640, 564)
# 轮显包含其他出击道具，必须留出完整一轮；正常两帧一致就立即返回。
SCAN_SECONDS = 8.0


class UnreadableStock(RuntimeError):
    """轮显切帧时可能只拍到半个数字。库存明确不足时不重读。"""


def directive(step, count, *, extra, allowed):
    """使用求解器实际分配给当前批次的局数，补刷永远不继承上一段的茶壶。"""
    planned = step.get('tea', False)
    require(type(planned) is bool and type(count) is int and count > 0, '无效的茶壶分段或局数。')
    wanted = planned and not extra
    require(not wanted or allowed is True, '本段指定了茶壶，请先核对出击道具。')
    return dict(allow_items=allowed is True, tea=wanted, runs=count)


def tea_switch(a):
    """在弹窗内跟随唯一的壶图标定位同一行的开关。其他道具可以在任意列。"""
    if not gear.panel(a):
        return None
    scores = cv2.matchTemplate(a[278:497, 285:990], gear.REF['pot'], cv2.TM_CCOEFF_NORMED)
    _, score, _, (x, y) = cv2.minMaxLoc(scores)
    if score < .93:
        return None
    scores[max(0, y-12):y+13, max(0, x-19):x+20] = 0
    if scores.max() > .90:
        return None
    x += 285 + 127
    y += 278 + 28
    for state, key in ((False, 'off'), (True, 'on')):
        if gear.match(a, x-22, y-22, key, 18):
            return (x, y), state
    return None


def _icon(a):
    # 背景透过图标，纯色差会漏掉不同剧情背景。用结构定位，再剔除轮显的淡入淡出帧。
    ref = gear.REF['tea']
    h, w = ref.shape[:2]
    region = a[647:653+h, 757:763+w]
    _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(region, ref, cv2.TM_CCOEFF_NORMED))
    diff = cv2.absdiff(region[y:y+h, x:x+w], ref).mean()
    return score, diff


def _button(a):
    import navigation
    button = a[657:701, 862:906]
    if cv2.absdiff(button, navigation.REF['off']).mean() < 13:
        return False
    # 金色「开」和蓝色「关」的色相相反，不用全图背景色作判据。
    if (button[:, :, 2].astype('int16') - button[:, :, 0] > 80).mean() > .36:
        return True
    return None


def tea_state(a):
    score, diff = _icon(a)
    return _button(a) if score >= .91 and diff < 25 else None


@dataclass(frozen=True)
class Control:
    point: tuple
    enabled: bool
    dialog: bool


def locate(frame):
    a = frame[1]
    if gear.panel(a):
        found = tea_switch(a)
        return Control(*found, True) if found else None
    if gear.on_team(frame):
        state = tea_state(a)
        if state is not None:
            return Control(TEAM_BUTTON, state, False)
    return None


def stock(a, runs, empty):
    """只在计划开启或主动诊断时读取库存。关闭时不依赖 OCR。"""
    import lantern
    if gear.panel(a):
        found = tea_switch(a)
        require(found is not None, '弹窗内没有唯一的茶壶开关。')
        x, y = found[0]
        boxes = [(x-74,y-6,x-33,y+15), (x-77,y-5,x-33,y+14)]
    else:
        if empty(a):
            require(runs == 0, '本段需要茶壶，当前持有 0 个，未启动 BBC。')
            return 0
        boxes = [(808,676,853,696), (810,675,853,697)]
    reads = lantern.read(a, boxes)
    nums = {int(t) for t, confidence in reads if t.isdecimal() and len(t) <= 3 and confidence >= .87}
    if len(nums) != 1:
        raise UnreadableStock('无法核实茶壶库存，请检查游戏持有数。')
    count = nums.pop()
    require(count >= runs, f'本段需要 {runs} 个茶壶，当前持有 {count} 个，未启动 BBC。')
    return count


def observe(dev, *, optional=False, first=None):
    """只读地等候连续两帧同一开关。看见了壶却读不清时，不将其当作关。"""
    deadline = time.monotonic() + SCAN_SECONDS
    last = None
    possible = False
    while True:
        require(not dev.cancelled(), '茶壶检查已取消。')
        frame = first if first is not None else dev.peek()
        first = None
        a = frame[1]
        require(gear.on_team(frame) or gear.panel(a), '茶壶检查时离开队伍确认页，未点击。')
        control = locate(frame)
        if control is not None and control == last:
            return frame, control
        last = control
        possible = possible or control is not None or gear.panel(a) or _icon(a)[0] >= .84
        if time.monotonic() >= deadline:
            if optional and not possible:
                return frame, None
            raise RuntimeError('茶壶开关未稳定显示，请核对队伍确认页或出击道具弹窗。')
        time.sleep(.14)


def _tap(dev, point, expected):
    dev.guard()
    if expected.dialog:
        current = locate(dev.peek())
    else:
        # 库存 OCR 或守卫检查可能跨过一轮道具，重新等到茶壶出现。
        _, current = observe(dev)
    require(current == expected and not dev.cancelled(), '茶壶页面或开关发生变化，未点击。')
    dev.run('shell', 'input', 'tap', *point)


def _wait_after(dev, want, *, dialog=False, closing=False):
    """每步只发一次点击。只等结果，不在过场或延迟状态下反复点击。"""
    deadline = time.monotonic() + SCAN_SECONDS
    last = None
    while True:
        require(not dev.cancelled(), '茶壶操作已取消。')
        frame = dev.snap()
        control = locate(frame)
        if closing:
            if gear.on_team(frame) and (control is None or control.enabled is want):
                if last is True:
                    return control
                last = True
            else:
                last = None
        elif control is not None and (not dialog or control.dialog) and (
                control.enabled is want or (control.dialog and not dialog)):
            if last == control:
                return control
            last = control
        else:
            last = None
        if time.monotonic() >= deadline:
            raise RuntimeError('未核实茶壶设置的返回画面，未重复点击。')
        time.sleep(.14)


def apply_control(dev, control, want):
    """在已确认的开关上执行一次幂等设置。仅关闭由本次操作打开的弹窗。"""
    require(type(want) is bool and isinstance(control, Control), '未找到可操作的茶壶开关。')
    if control.enabled is want:
        return False
    dev.log('茶壶 · ' + ('关闭 → 开启' if want else '开启 → 关闭'))
    _tap(dev, control.point, control)
    after = _wait_after(dev, want, dialog=control.dialog)
    if not control.dialog and after.dialog:
        if after.enabled is not want:
            _tap(dev, after.point, after)
            after = _wait_after(dev, want, dialog=True)
        _tap(dev, PANEL_DONE, after)
        _wait_after(dev, want, closing=True)
    return True


def set_tea(dev, want, runs, empty):
    """在本批次出击前同步。这里不选择支援、不出击、不修改 BBC 的设置。"""
    require(type(want) is bool and type(runs) is int and runs > 0, '无效的茶壶设置。')
    frame, control = observe(dev, optional=not want)
    if control is None:
        dev.log('本段不使用茶壶，完整轮显未见茶壶，保留其他道具设置。')
        return
    if want:
        try:
            count = stock(frame[1], runs, empty)
        except UnreadableStock:
            dev.log('茶壶库存数字不清，重新取一组稳定画面，不点击开关。')
            frame, control = observe(dev)
            count = stock(frame[1], runs, empty)
        dev.log(f'本批使用茶壶 {runs} 个，当前持有 {count} 个。')
    changed = apply_control(dev, control, want)
    if control.dialog:
        _tap(dev, PANEL_DONE, Control(control.point, want, True))
        _wait_after(dev, want, closing=True)
    dev.log('茶壶已' + ('切换' if changed else '核对') + ' · ' +
            ('开' if want else '关') + '，其他道具沿用游戏设置。')
