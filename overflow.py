"""Recognize a blocking CN servant inventory notice. No purchase or shop actions."""
import re
import time
import unicodedata

import cv2
import numpy as np

from device import require


class Full(RuntimeError):
    """BBC is idle; won contains only victories already reported to commit."""
    def __init__(self, won=0):
        self.won=won
        super().__init__('从者持有数已达到上限，BBC 已停止。请核对从者持有情况。')


def _text(value):
    return re.sub(r'[\s，。！、：.,!:「」【】]','',unicodedata.normalize('NFKC',value))


_SUBJECT=r'(?:从者(?:的)?(?:持有(?:数量?|量)?|数量?)|持有(?:的)?从者(?:数量?)?)'
_FULL=re.compile(_SUBJECT+r'(?:已经|已)?(?:达到|达|超过|超出|超越|超|到达)(?:(?:可)?持有(?:数量?)?)?上限'
                 r'|'+_SUBJECT+r'(?:上限)?(?:已经|已)满')
_OTHER=re.compile(r'概念礼装|指令纹章|礼物盒|礼物箱|礼品盒|灵基保管室.{0,6}(?:上限|已满)|保管室(?:中|内|的)?从者'
                  r'|即将|将会|可能|如果|若|是否|扩充|购买|消耗圣晶石')


def _notice(lines):
    # Ignore punctuation and line wraps, never infer the item from “上限” alone.
    if not lines:return False
    all_text=''.join(_text(s) for s,_ in lines)
    if _OTHER.search(all_text):return False
    text=''.join(_text(s) if score>=.87 else '|' for s,score in lines)
    return bool(_FULL.search(text))


def _capacity_layout(buttons):
    """国服的变还、强化、保管室三按钮和下方居中关闭键。底图随关卡变化。"""
    if len(buttons)!=4:return False
    row=sorted(p for p,_ in buttons if 432<=p[1]<=516)
    lower=[p for p,_ in buttons if 526<=p[1]<=600]
    return (len(row)==3 and len(lower)==1 and max(y for x,y in row)-min(y for x,y in row)<=6
            and all(abs(x-cx)<=34 for (x,_),cx in zip(row,(346,640,934)))
            and abs(lower[0][0]-640)<=30 and 62<=lower[0][1]-row[1][1]<=115)


def _buttons(a):
    # 先做便宜的按钮几何检查，再检查满仓原文。暗色半透明弹窗不依赖背景颜色。
    if not isinstance(a,np.ndarray) or a.shape!=(720,1280,3) or a.dtype!=np.uint8:return []
    mask=cv2.inRange(a[340:644,180:1100],(178,178,178),(255,255,255))
    contours=cv2.findContours(mask,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)[0]
    hits=[]
    for contour in contours:
        x,y,w,h=cv2.boundingRect(contour)
        if not (108<=w<=390 and 38<=h<=85 and 2.1<=w/h<=7.5 and y>=32):continue
        if cv2.contourArea(contour)<.76*w*h or cv2.countNonZero(mask[y:y+h,x:x+w])<.61*w*h:continue
        x+=180;y+=340
        dark=a[y+6:y+h-6,x+13:x+w-13].max(2)<110
        yy,xx=np.nonzero(dark)
        if len(xx)<120 or xx.max()-xx.min()<20 or yy.max()-yy.min()<15:continue
        if abs(13+(xx.min()+xx.max())/2-w/2)>w*.12:continue
        box=[int(x+xx.min()+6),int(y+yy.min()+1),int(x+xx.max()+21),int(y+yy.max()+12)]
        hits.append(((x+w//2,y+h//2),box))
    if not 1<=len(hits)<=6:return []
    hits.sort()
    if _capacity_layout(hits):return hits
    # 旧版弹窗可能只有一个或两个按钮。没有满仓标志性布局时，只检查居中排列的弹窗。
    if len(hits)<=3 and abs(hits[0][0][0]+hits[-1][0][0]-1280)<=55:
        if max(p[1] for p,_ in hits)-min(p[1] for p,_ in hits)<=8:return hits
    blue,green,red=cv2.split(a[146:480:9,212:1068:9])
    return hits if ((blue.astype('int16')-red>33)&(green>51)&(blue>95)).mean()>=.60 else []


def _lines(a,end):
    region=a[88:end,190:1090]
    # White body and red/gold warnings on the blue panel.
    mask=cv2.inRange(region,(198,198,198),(255,255,255))
    mask|=cv2.inRange(region,(0,0,205),(145,237,255))
    rows=np.flatnonzero((mask!=0).sum(1)>=7)
    if not len(rows):return []
    boxes=[]
    for group in np.split(rows,np.where(np.diff(rows)>2)[0]+1):
        top,bottom=int(group[0]),int(group[-1])+1
        if not 15<=bottom-top<=49:continue
        cols=np.flatnonzero((mask[top:bottom]!=0).sum(0)>=2)
        if not len(cols) or cols[-1]-cols[0]<60:continue
        boxes.append([int(cols[0])+184,top+84,int(cols[-1])+198,bottom+92])
    return boxes if 1<=len(boxes)<=14 else []


def _inspect(a):
    buttons=_buttons(a)
    if not buttons:return False,None
    lines=_lines(a,min(p[1] for p,_ in buttons)-38)
    if not lines:return False,None
    try:
        import lantern
        readings=lantern.read(a,lines+[box for _,box in buttons])
        if len(readings)!=len(lines)+len(buttons) or not _notice(readings[:len(lines)]):
            return False,None
        close=[p for (p,_),(text,score) in zip(buttons,readings[len(lines):])
               if score>=.95 and text.strip() in ('关闭','取消')]
        import diagnostics
        diagnostics.remember_full(a)
        diagnostics.detail('capacity',full=True,buttons=len(buttons),matched=len(close)==1)
        return True,close[0] if len(close)==1 else None
    except (ImportError,RuntimeError,OSError,TypeError,ValueError,AttributeError):
        return False,None


def detect(a):
    return _inspect(a)[0]


def unchanged(before,after):
    if not _buttons(after) or _buttons(before)!=_buttons(after):return False
    delta=cv2.absdiff(before[140:590,210:1070],after[140:590,210:1070])
    return bool((delta.max(2)>30).mean()<.007)


def dismiss(dev):
    """Close a previously detected inventory notice, only on a verified idle device."""
    dev.guard()
    _,a,_=dev.snap()
    full,point=_inspect(a)
    require(full and point,'无法唯一确认从者满仓提示的「关闭」或「取消」，未操作。')
    _,b,_=dev.snap()
    require(_inspect(b)==(True,point),'从者满仓提示或按钮发生变化，未操作。')
    # OCR takes time. Check the screen again immediately before tapping.
    dev.guard()
    _,current,_=dev.peek()
    x,y=point
    def same(roi):
        return (cv2.absdiff(b[roi],current[roi]).max(2)>30).mean()<.007
    require(point in (p for p,_ in _buttons(current)) and same(np.s_[92:514,200:1080])
            and same(np.s_[y-22:y+22,x-50:x+50]),'从者满仓提示已变化，未点击。')
    require(not dev.cancelled(),'已请求暂停。')
    dev.run('shell','input','tap',x,y)
    time.sleep(1.1)
    frame=dev.snap()
    require(not detect(frame[1]),'从者满仓提示仍在，请手动核对。')
    return frame
