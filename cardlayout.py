"""队伍编制的列表尺寸。共用种火页的左下角图标，实际列数按页面区分。"""
from functools import lru_cache
from pathlib import Path
import time
import cv2
import numpy as np

TARGET = {"sv": "小", "ce": "中", "reward": "中"}
LABEL = {"sv": "从者", "ce": "通常礼装", "reward": "报酬提升礼装"}
NEXT = {"大": "中", "中": "小", "小": "大"}


@lru_cache(None)
def icons():
    with np.load(Path(__file__).with_name("embers.npz"), allow_pickle=False) as data:
        return {size: data[f"grid{n}"] for n, size in enumerate(NEXT, 5)}


def size(image):
    if getattr(image, 'shape', ()) != (720, 1280, 3):
        return None
    roi = image[645:703, 1:59]
    hits = [name for name, icon in icons().items()
            if cv2.minMaxLoc(cv2.matchTemplate(roi, icon, cv2.TM_CCOEFF_NORMED))[1] >= .90]
    return hits[0] if len(hits) == 1 else None


def prepare(dev, frame):
    try:
        return _prepare(dev,frame)
    except RuntimeError as exc:
        if '尺寸' not in str(exc) or not isinstance(getattr(dev,'ds_quest',None),dict):raise
        import ds_recovery as ds
        if not ds.fallback(dev,dev.snap()[1],'卡片尺寸'):raise
        fresh=dev.snap()
        if fresh[2]!=frame[2] or not size(fresh[1]):raise
        return _prepare(dev,fresh)


def _prepare(dev, frame):
    """仅在确认是同一个列表且 BBC 空闲时切换。切换后的截图用于选卡。"""
    kind = frame[2]
    want = TARGET[kind]
    label = LABEL[kind]
    initial = current = size(frame[1])
    if current == want:
        return frame
    for step in range(2):
        dev.guard()
        _, image, page = dev.peek()
        if page != kind or not current or size(image) != current:
            raise RuntimeError(f'{label}列表或左下角尺寸图标不稳定，未点击。请手动切到{want}图后重试。')
        if dev.cancelled():
            raise RuntimeError('已请求暂停。')
        dev.run('shell', 'input', 'tap', 30, 671)
        time.sleep(.55)
        # 不在旧画面或过渡帧上连点。图标先切换，卡片可能还在重排。
        for attempt in range(8):
            frame = dev.snap()
            if frame[2] and frame[2] != kind:
                raise RuntimeError(f'{label}切换尺寸时页面已变化，停止选卡。')
            if frame[2] == kind and size(frame[1]) == NEXT[current]:
                time.sleep(.25)
                final = dev.snap()
                if final[2] == kind and size(final[1]) == NEXT[current]:
                    current = NEXT[current]
                    frame = final
                    break
            time.sleep(.18)
        else:
            raise RuntimeError(f'{label}尺寸切换未生效，请检查左下角图标并切到{want}图。')
        if current == want:
            dev.log(f'{label}尺寸已核对 · {initial}图 → {want}图')
            return frame
    raise RuntimeError(f'{label}未能切到{want}图，停止选卡。')
