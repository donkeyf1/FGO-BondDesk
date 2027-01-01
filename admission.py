"""戴冠战入场失败。只处理游戏明确拒绝入场的单按钮弹窗，不估算入场道具。"""
import numpy as np

import diagnostics
import questguard


class OutOfPasses(RuntimeError):
    """返回调度器保存断点。仅 BBC 停止后的批次附带已核实局数。"""
    def __init__(self, won=None, *, review=''):
        self.won = won
        self.review = review
        super().__init__('风暴罐不足，' + (review or '游戏未允许入场。'))


# 第二行只取末尾的「不足」，不读前面的道具名，也不依赖列表底色或库存。
_BOXES = ((499, 268, 783, 313), (655, 307, 746, 354), (594, 538, 687, 586))
_WORDS = ('挑战该任务所需', '不足', '关闭')


def _layout(a):
    if not isinstance(a, np.ndarray) or a.shape != (720, 1280, 3):
        return False

    def white(x, y, right, bottom):
        return (np.min(a[y:bottom, x:right], axis=2) > 170).mean()

    return (white(528, 547, 578, 577) > .86 and white(705, 547, 750, 577) > .86
            and white(335, 547, 375, 577) < .35 and white(905, 547, 945, 577) < .35
            and .10 < white(*_BOXES[0]) < .45 and .07 < white(*_BOXES[1]) < .42)


def refused(dev, a, quest):
    """只观察，不关闭游戏提示。正常「任务开始」和其他关卡不进行文字识别。"""
    if (not isinstance(quest, dict) or not questguard.grand_dialog_title(quest.get('name'))
            or getattr(dev, 'bbc_active', False) or not _layout(a) or dev.cancelled()):
        return False
    import lantern
    try:
        if tuple(text for text, _ in lantern.read(a, _BOXES)) != _WORDS:
            return False
    except RuntimeError:
        return False
    fresh = dev.snap()[1]
    if dev.cancelled() or dev.bbc_active or not _layout(fresh):
        return False
    for x, y, right, bottom in _BOXES:
        before = np.min(a[y:bottom, x:right], axis=2) > 170
        after = np.min(fresh[y:bottom, x:right], axis=2) > 170
        if (before != after).mean() > .06:
            return False
    diagnostics.incident('冠位钻研战 · 游戏提示风暴罐不足，未再尝试入场', fresh)
    return True
