"""只设置国服从者列表的星级和经验值筛选，不点击卡面、出售或收纳按钮。"""
from pathlib import Path
import time

import cv2
import numpy as np
import filters

with np.load(Path(__file__).with_suffix('.npz'),allow_pickle=False) as z:
    REF={k:z[k] for k in z.files}


def _require(ok,msg):
    if not ok:
        raise RuntimeError('种火筛选未通过。'+msg)


def _button(a,kind):
    # 列表需先由调用端独立确认类型。再定位有「筛选」字样的橙色或蓝色按钮。
    if kind=='store':
        state=filters.button(a,'sv')
        if state is not None:return state,973,129
    nominal=948 if kind=='sell' else 940
    x0,y0=nominal-4,106
    roi=a[y0:152,x0:nominal+70]
    hits=[]
    for flag,key in ((True,'on'),(False,'off')):
        tpl=REF[key]
        h,w=tpl.shape[:2]
        res=cv2.matchTemplate(roi,tpl,cv2.TM_CCOEFF_NORMED)
        _,score,_,(x,y)=cv2.minMaxLoc(res)
        if score<.93 or cv2.absdiff(roi[y:y+h,x:x+w],tpl).mean()>=14:
            continue
        cx,cy=x0+x+w//2,y0+y+h//2
        color=a[cy-9:cy+9,cx-41:cx-35].astype('int16')
        if ((color[:,:,2]-color[:,:,0])*(1 if flag else -1)>115).mean()<.86:continue
        hits.append((flag,cx,cy))
    return hits[0] if len(hits)==1 else None


def _thumb(a):
    # 先验标题、初始设定、筛选决定三项，避免误触列表下方的另一个「决定」。
    if not filters.dialog(a):return None
    rows=np.flatnonzero((a[89:580,1130:1142].min(2)>205).mean(1)>.83)
    if len(rows)<43 or len(rows)>74 or np.diff(rows).max()>2:return None
    return int(np.median(rows))+89


def _cell(a,x,y,key):
    # 同时校验字形与两侧底色，白色按钮为选中，蓝色未选。
    ref=REF[key]
    half=ref.shape[1]//2
    ink=(a[y-15:y+16,x-half:x+half].max(2)<55).astype('uint8')*255
    # 滚动后的字体有半像素抗锯齿差异。仅种类三项使用弹性阈值，同时校验类别标题和三项底色。
    threshold=.83 if key in ('sv','exp','fou') else .90
    score=cv2.matchTemplate(ink,ref,cv2.TM_CCOEFF_NORMED)[0,0]
    if score<threshold:
        if key not in ('sv','exp','fou') or score<.65:return None
        if cv2.matchTemplate(_smooth(ink),_smooth(ref),cv2.TM_CCOEFF_NORMED)[0,0]<.90:return None
    edges=np.hstack((a[y-15:y+16,x-72:x-46],a[y-15:y+16,x+46:x+72]))
    if (edges.min(2)>182).mean()>.86:return True
    if (edges[:,:,0].astype('int16')-edges[:,:,2]>76).mean()>.86:return False
    return None


def _stars(a):
    rare=filters.near(a,587,157,'rare',4)
    role=filters.near(a,606,313,'svclass',4)
    if not filters.aligned(rare,role):return None
    dx,dy=rare
    selected=set()
    for n,x in zip((5,4,3,2,1),filters.XS):
        state=_cell(a,x+dx,244+dy,'s'+str(n))
        if state is None:return None
        if state:selected.add(n)
    return frozenset(selected)


def _smooth(mask):
    # 列表滚动停在半像素位置时，二值笔画会有一像素差异。
    return cv2.GaussianBlur(mask,(5,5),1.0)


def _types(a):
    # 「种类」随滑动量上下移动，先找分组标题，再核对从者、经验值、芙芙三个按钮。
    roi=filters.glyph(a[96:517,595:685])
    scores=cv2.matchTemplate(roi,REF['group'],cv2.TM_CCOEFF_NORMED)
    _,v,_,(x,y)=cv2.minMaxLoc(scores)
    if .72<=v<.88:
        soft=cv2.matchTemplate(_smooth(roi),_smooth(REF['group']),cv2.TM_CCOEFF_NORMED)
        if soft[y,x]>=.93:v=soft[y,x]
    if v<.88 or abs(x-10)>3:return None
    scores[max(0,y-9):y+10,:]=-1
    if scores.max()>.85:return None
    row=96+y+86
    if row>561:return None
    states=tuple(_cell(a,c+x-10,row,k) for c,k in ((428,'sv'),(640,'exp'),(853,'fou')))
    if states not in ((False,False,False),(False,True,False)):return None
    return row,states[1]


class _Menu:
    def __init__(self,dev,kind,valid):
        _require(kind in ('sell','store') and callable(valid),'列表类型无效。')
        self.dev=dev
        self.kind=kind
        self.valid=valid

    def listing(self,active=None):
        def inspect(a):
            if not self.valid(a) or filters.dialog(a):return None
            button=_button(a,self.kind)
            if button and (active is None or button[0] is active):return button
        return self.stable(inspect,'无法确认从者列表或筛选按钮状态。')

    def stable(self,inspect,msg):
        # 等到目标状态稳定两帧，重试只取图，不重复提交。
        self.dev.guard()
        last=None
        for _ in range(6):
            a=self.dev.peek()[1]
            if a is not None and a.shape==(720,1280,3):
                mark=inspect(a)
                if mark is not None and mark==last:return a,mark
                last=mark
            else:last=None
            time.sleep(.13)
        raise RuntimeError('种火筛选未通过。'+msg)

    def menu(self,expect=None):
        def inspect(a):
            thumb=_thumb(a)
            if thumb is not None and (expect is None or expect(a,thumb)):return thumb
        return self.stable(inspect,'筛选菜单、滚动位置或勾选项不符合预期。')

    def tap(self,x,y):
        self.dev.run('shell','input','tap',x,y)
        time.sleep(.24)

    def scroll(self,y1,y2,ms,before):
        self.dev.run('shell','input','swipe',620,y1,620,y2,ms)
        time.sleep(.76)
        return self.menu(lambda a,t: t<before if y1<y2 else t>before)

    def at_top(self,thumb):
        for _ in range(12):
            if thumb<=137 and _stars(self.dev.peek()[1]) is not None:return
            before=thumb
            # 顶部仅差少量时，点击区域可能被星级按钮接管。从栏间隙下滑，核对滑块。
            for x,y in ((620,328),(567,256),(716,310)):
                self.dev.guard()
                _require(_thumb(self.dev.peek()[1]) is not None,'筛选窗口已变化。')
                self.dev.run('shell','input','swipe',x,y,x,560,324)
                time.sleep(1.12)
                _,thumb=self.menu()
                if thumb<before or thumb<=137:break
            _require(thumb<before or thumb<=137,'筛选列表未向上滚动。')
        raise RuntimeError('种火筛选未能回到顶部。')

    def initial(self):
        _,(_,x,y)=self.listing()
        self.tap(x,y)
        self.menu()
        self.tap(222,635)
        _,thumb=self.menu()
        self.at_top(thumb)
        return self.menu(lambda a,t: t<=139 and _stars(a)==set())

    def select(self,wanted):
        a,thumb=self.initial()
        current=set()
        for n in sorted(wanted,reverse=True):
            self.tap(filters.XS[5-n],244)
            current.add(n)
            a,thumb=self.menu(lambda a,t:t<=139 and _stars(a)==current)
        self.dev.log('种火稀有度已核实，正在核对「经验值」。')
        for _ in range(2):
            a,thumb=self.scroll(541,110,241,thumb)
            if _types(a) is not None:break
        # 不同设备惯性有别。仅在靠近种类分组时小幅校正，按钮必须仍由文字定位。
        for _ in range(2):
            if _types(a) is not None or not 210<=thumb<=295:break
            delta=thumb-246
            if abs(delta)<6:delta=7
            distance=min(365,max(90,abs(delta)*9))
            y1=145 if delta>0 else 525
            a,thumb=self.scroll(y1,y1+distance if delta>0 else y1-distance,510,thumb)
        before=_types(a)
        _require(before is not None and not before[1],'未找到未选中的「种类 → 经验值」，未提交。')
        y=before[0]
        a,_=self.menu(lambda a,t:_types(a)==(y,False))
        self.tap(640,y)
        self.menu(lambda a,t:_types(a)==(y,True))
        # 星级已在滚动前核实，最后两帧均为单独选中经验值才可提交。
        return self.submit(True)

    def submit(self,active):
        self.tap(1055,636)
        time.sleep(.42)
        return self.listing(active)[0]


def apply(dev,kind,stars,valid):
    values=(stars,) if type(stars) is int else stars
    _require(isinstance(values,(tuple,list,set,frozenset)) and values
             and all(type(n) is int and n in (4,5) for n in values),'仅支持四星和五星经验值。')
    return _Menu(dev,kind,valid).select(set(values))


def reset(dev,kind,valid):
    menu=_Menu(dev,kind,valid)
    _,(_,x,y)=menu.listing()
    menu.tap(x,y)
    menu.menu()
    menu.tap(222,635)
    menu.menu()
    return menu.submit(False)
