"""同位置、同尺寸的明亮字形或图标。只比较笔画及相邻描边，不比较背景颜色。"""
import cv2
import numpy as np


def _sum5(a):
    return cv2.boxFilter(a.astype(np.float32), -1, (5, 5), normalize=False,
                         borderType=cv2.BORDER_CONSTANT)


def foreground_match(roi, template):
    """输入为等大的 uint8 灰度图或 BGR 图。无可靠描边、明显遮挡或模板过小时拒绝。"""
    if (not isinstance(roi, np.ndarray) or not isinstance(template, np.ndarray)
            or roi.shape != template.shape or roi.dtype != np.uint8 or template.dtype != np.uint8
            or not roi.size or not (roi.ndim == 2 or (roi.ndim == 3 and roi.shape[2] == 3))):
        return False
    if template.ndim == 3:
        template = cv2.cvtColor(template, cv2.COLOR_BGR2GRAY)
        roi = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
    peak = int(template.max())
    if peak < 48:
        return False
    # 编制、调位的原生标题本来就在暗层下。不能把普通页的弹窗遮罩也归一化为白字。
    dim = peak < 115
    rim = template <= peak * (.73 if dim else .675)
    count = _sum5(rim)
    core = (template >= peak * .92) & (count > 0)
    total = int(core.sum())
    if total < 16:
        return False
    visible = core & (roi >= peak * .82) & (roi <= peak * 1.35)
    if visible.sum() < total * .86:
        return False
    # 只在模板指定的暗侧采样。即使底图很亮、纹理复杂，也要求笔画在原位置向外变暗。
    contrast = template * count - _sum5(template * rim)
    observed = roi * count - _sum5(roi * rim)
    hit = visible & (observed >= contrast * .4)
    if hit.sum() < total * .82:
        return False
    # 避免共享字样或局部遮罩靠其余几个字拉高整体均值。
    axis = int(template.shape[1] >= template.shape[0])
    for section, accepted in zip(np.array_split(core, 4, axis), np.array_split(hit, 4, axis)):
        size = int(section.sum())
        if size >= 8 and accepted.sum() < size * .60:
            return False
    return True
