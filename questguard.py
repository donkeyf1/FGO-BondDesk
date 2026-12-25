"""仅核对国服关卡卡片的「上次执行」标记，不读取关卡名、难度或 AP。"""
import cv2
import numpy as np
from device import require


def origin(point):
    x,y=point[0]-254,point[1]-43
    require(0<=x<=770 and 58<=y<=594,'关卡卡片显示不完整，请手动回到本关的队伍确认页。')
    return x,y

def sample(frame,point):
    # 即使画面接近黑屏，归一化相关系数也可能很高，另核对标记的白底亮度。
    if point is None:return None
    x,y=origin(point)
    marker=frame[y:y+23,x:x+61]
    light=float(np.percentile(cv2.cvtColor(marker,cv2.COLOR_BGR2GRAY),85))
    return (point,light) if light>=190 else None


def same_marker(a,b):
    return bool(a and b and abs(a[1]-b[1])<=12 and
                all(abs(x-y)<=2 for x,y in zip(a[0],b[0])))


class QuestRoute:
    def __init__(self,log):
        self.log=log

    def check(self,frame,point,refresh):
        # 每次回关只跟随当前唯一标记。刷新会重新检查 BBC、页面与标记唯一性。
        previous=sample(frame,point)
        for attempt in range(8):
            frame,point=refresh()
            current=sample(frame,point)
            if same_marker(previous,current):
                self.log('已识别唯一且稳定的「上次执行」标记，自动继续。')
                return frame,point
            if attempt==0:self.log('正在等待「上次执行」标记稳定。')
            previous=current
        raise RuntimeError('「上次执行」标记未稳定或已消失，未选择关卡。请检查关卡列表。')
