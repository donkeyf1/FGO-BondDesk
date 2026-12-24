"""只核对规划器中玛修的圣骑士立绘。不可据此推断战斗时是否切换了模型。"""

from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

import vision


def supported(slot):
    """无形象限制，或仅指定本地有明确对应立绘的玛修圣骑士。"""
    return not slot.get("form") or (
        slot.get("id") == "800100" and slot.get("form") == "圣骑士"
    )


_ART = ("f_8001900.png", "f_8002000.png")


@lru_cache(maxsize=2)
def _gallery(root):
    folder = Path(root) / "resource/base/image/NarrowFigures"
    files = list(sorted(folder.glob("f_8001*.png"))) + [folder / _ART[1]]
    if not all((folder / name).is_file() for name in _ART) or len(files) < 5:
        raise RuntimeError("玛修的圣骑士或对照图不全，无法自动核验形象。")
    samples = [vision._sample(vision._image(p)) for p in files]
    return [p.name for p in files], samples, vision._features(samples)


def paladin_match(card, root):
    """传入队伍卡片从 (x, 224) 起始的 BGR 图，独立比较圣骑士与普通形象。"""
    names, samples, matrix = _gallery(root)
    sample = vision._sample(card)
    scores = matrix @ vision._features([sample])[0]
    best = int(np.argmax(scores))
    score = float(scores[best])
    gap = score - max(float(v) for name, v in zip(names, scores) if name not in _ART)
    mae = cv2.absdiff(sample, samples[best]).mean()
    if names[best] in _ART and score >= .91 and gap >= .12 and mae < 18:return True
    if not vision._fixed_badge(card):return False
    groups=['paladin' if name in _ART else name for name in names]
    match=vision._partial_match(card,sample,samples,vision._partial_features(samples),groups,.12)
    return bool(match and names[match[0]] in _ART)


def verify(a, slots, root):
    """先核对全部从者与礼装，再传入编制页或确认页，slots 须已按实际站位投影。"""
    for i, slot in enumerate(slots):
        if not supported(slot):
            raise RuntimeError(f"第 {i+1} 位需手动核验战斗形象。")
        if slot.get("form"):
            if not paladin_match(a[224:, vision._X[i]:], root):
                raise RuntimeError(
                    f"第 {i+1} 位未能确认玛修的圣骑士立绘。请检查关卡、形象与 COST，未启动战斗。"
                )
