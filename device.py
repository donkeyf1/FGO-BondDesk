"""MuMu 国服 1280×720，操作范围仅限队伍确认、队伍编制、从者与礼装选择。"""
import functools
import re
import subprocess
import time
from pathlib import Path
import cv2
import numpy as np
import frameio
import diagnostics
import cardlayout
import vision
import cevision as ce
import filters
from bridge import bbc_idle,same_config

from deskcfg import path as _path
ADB = _path("adb")
SERIAL = ''
ROOT = Path(__file__).resolve().parent
CENTERS = (134, 334, 534, 749, 949, 1149)
HOME = ('confirm','edit')

def require(condition, message):
    if not condition:
        raise RuntimeError(message)

@functools.lru_cache(None)
def anchors():
    result = {}
    path=ROOT/'controls.npz'
    with np.load(path, allow_pickle=False) as z:
        for key in z.files:
            page,x,y = key.split('_')
            result.setdefault(page,[]).append((int(x),int(y),z[key]))
    return result

def matches(a, page):
    for x,y,tpl in anchors()[page]:
        if page=='sv' and x==920 and y==105 and filters.button(a,'sv') is True:
            continue
        h,w=tpl.shape[:2]
        roi = cv2.resize(a[y:y+2*h,x:x+2*w], (w,h), interpolation=cv2.INTER_AREA)
        if cv2.absdiff(roi,tpl).mean() > 12 or cv2.matchTemplate(roi,tpl,cv2.TM_CCOEFF_NORMED)[0,0] < .89:
            return False
    return True

def classify(a):
    if ce.transfer_dialog(a):return "transfer"
    candidates = [p for p in anchors() if matches(a,p)]
    return candidates[0] if len(candidates)==1 else None

def roster(a,support=None,own_only=False):
    slots=vision._identify(a,ce.MAA)
    ids=[s['id'] for s in slots]
    actual=vision._support(a,ce.MAA)
    require(actual is not None and (support is None or support==actual),
            '未能唯一确认助战标记，或实际助战位置与 BBC 不符。')
    if own_only:
        ids[actual-1]='@support'
    unknown=[str(i+1) for i,sid in enumerate(ids) if not sid]
    require(not unknown, '无法核验第 '+ '、'.join(unknown)+' 位从者，请检查空位或遮挡。')
    require(len(set(ids[:actual-1]+ids[actual:]))==5,'自有从者身份重复，无法确认队伍。')
    return ids

@functools.lru_cache(None)
def faces(sid):
    folder=ce.MAA/'resource/base/image/servant_face'
    ans=[]
    seen=set()
    require(sid.isascii() and sid.isdigit() and len(sid)>=5, '从者 ID 错误')
    prefix='f_'+sid[:-2]
    extra=folder/'f_8002000.png'
    for f in [*folder.glob(prefix+'*.png')]+([extra] if sid=='800100' and extra.is_file() else []):
        if f!=extra and not re.fullmatch(prefix+r'\d{3}d?\.png', f.name):continue
        try:b=f.read_bytes()
        except OSError:raise frameio.TemplateError('无法读取从者卡面，请检查识别资源目录。') from None
        if b in seen:continue
        seen.add(b)
        img=frameio.template(f,'从者卡面',b)
        chip=cv2.resize(img,(118,118))[30:78,20:106]
        ans.append((chip,cv2.resize(chip,(43,24),interpolation=cv2.INTER_AREA)))
    require(ans, f'图库里缺少从者 {sid} 的卡面。')
    return ans

def locate(a,sid):
    small=cv2.resize(a[170:720,80:1210],None,fx=.5,fy=.5,interpolation=cv2.INTER_AREA)
    hits={}
    for chip,thumb in faces(sid):
        m=cv2.matchTemplate(small,thumb,cv2.TM_CCOEFF_NORMED)
        for _ in range(32):
            _,score,_,(u,v)=cv2.minMaxLoc(m)
            if score<.76:break
            m[max(0,v-24):v+25,max(0,u-42):u+43]=-1
            x=2*u+80
            y=2*v+170
            _,score,_,(dx,dy)=cv2.minMaxLoc(cv2.matchTemplate(a[y-4:y+52,x-4:x+90],chip,cv2.TM_CCOEFF_NORMED))
            x+=dx+35
            y+=dy+18
            col=round((x-156)/139.7)
            if 0<=col<8 and abs(x-(156+139.7*col))<=5 and 200<=y<=682 and score>=.87:
                if not any(abs(u-x)<6 and abs(v-y)<6 for u,v in hits):
                    hits[(x,y)]=score
    if not hits:return None
    # 同排头像锚点可能相差几个像素，先归入顶行再按横坐标取第一张。
    top=min(y for x,y in hits)
    return min(xy for xy in hits if xy[1]<=top+10)

def scroll_thumb(a):
    import numpy as np
    rows=np.where(a[170:710,1236:1243].min(axis=2).mean(axis=1)>160)[0]
    if len(rows)<8 or rows[-1]-rows[0]>len(rows)+4:return None
    return int(rows[0]),int(rows[-1])


def moving_portrait(first,second):
    # 冠位卡框有持续流光。只比较每张卡内部，不跨过边框，也不把单个位的变化摊到整队。
    worst=(0,0.)
    for slot,x in enumerate(CENTERS,1):
        roi=np.s_[230:355,x-80:x+80]
        rate=float((cv2.absdiff(first[roi],second[roi]).max(axis=2)>40).mean())
        if rate>worst[1]:worst=(slot,rate)
    return worst if worst[1]>=.036 else None


def list_still(first,second):
    # 冠位礼装和「编队」会在静止列表中轮显，结合右侧滑块和整页头像判断。
    p,q=scroll_thumb(first),scroll_thumb(second)
    delta=(cv2.absdiff(first[210:670,100:1160],second[210:670,100:1160]).max(axis=2)>40).mean()
    if p is None or q is None:return delta<.036
    return p==q and delta<.125


class Device:
    def __init__(self,log,cancelled):
        self.log=log
        self.cancelled=cancelled
        self.support=None
        self.own_only=False
        self.mutable=()
        self.expected=None
        self.bbc_active=False
        self.capture=frameio.Capture(lambda *args:frameio.adb_read(ADB,SERIAL,*args),cancelled)
        self._noticed=set()

    def run(self,*args):
        require(not self.cancelled(),'已中止。若游戏还在编制页，可手动取消。')
        try:
            return subprocess.check_output([str(ADB),'-s',SERIAL,*map(str,args)],timeout=8,
                    creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),stderr=subprocess.PIPE)
        except (OSError,subprocess.SubprocessError) as e:
            raise RuntimeError(f'无法访问 模拟器设备 {SERIAL}。请核对设备和 ADB。') from e

    def guard(self):
        cfg=bbc_idle()
        if self.expected is not None:
            require(same_config(cfg,self.expected),'BBC 设置在换队期间发生变化，已停止。')
        require(any(b'mCurrentFocus=' in l and b'com.bilibili.fatego/' in l
              for l in self.run('shell','dumpsys','window').splitlines()), '模拟器前台不是国服 FGO。')
        return cfg

    def _frame(self,peek):
        raw,a=self.capture.get(peek)
        attempts=self.capture.attempts
        mode=attempts[-1].mode
        if len(attempts)>1 and mode not in self._noticed:
            self._noticed.add(mode)
            self.log('截图已恢复。'+'，'.join(t.summary() for t in attempts))
        page=classify(a)
        diagnostics.recognition(a,page,mode)
        return raw,a,page

    def snap(self):
        return self._frame(False)

    def peek(self):
        return self._frame(True)

    def wait(self,pages,limit=5):
        deadline=time.monotonic()+limit
        while True:
            frame=self.snap()
            if frame[2] in pages:
                if frame[2] in cardlayout.TARGET:
                    if not cardlayout.size(frame[1]) and time.monotonic()<deadline:
                        time.sleep(.18)
                        continue
                    return cardlayout.prepare(self,frame)
                return frame
            require(time.monotonic()<deadline,'未识别预期界面。请核对当前画面、弹窗和 COST。')
            time.sleep(.25)

    def stable_home(self,old,a,page):
        # 始终对照操作前已经核验的原图，绝不把新换入的卡面当作基准。
        for attempt in range(4):
            diff=moving_portrait(old,a)
            if diff is None:
                if attempt:self.log('卡面已恢复，与原编制一致。')
                return a
            slot,rate=diff
            if attempt==3:
                raise RuntimeError(f'第 {slot} 位从者卡面持续变化（{rate:.1%}），未点击。请核对原编制后重试。')
            if attempt==0:self.log(f'第 {slot} 位卡面变化 {rate:.1%}，等待稳定并重新截图。')
            time.sleep(.22)
            require(not self.cancelled(),'已请求暂停。')
            self.guard()
            _,a,now=self.peek()
            require(page==now,'核对卡面时页面发生变化，未点击。')
        raise RuntimeError('卡面核验未完成。')

    def stable_list(self,old,a,page):
        """只等同一列表停稳。预览变动、退出列表或玩家暂停时不使用旧坐标。"""
        original=old
        for attempt in range(7):
            if page=='sv':
                steady=list_still(a,old)
            else:
                require((cv2.absdiff(a[182:346,75:1040],original[182:346,75:1040]).max(2)>40).mean()<.036,
                        '礼装预览仍在移动或已改变，未点击。')
                steady=(cv2.absdiff(a[365:703,90:1210],old[365:703,90:1210]).max(2)>40).mean()<.036
            if steady:return a
            if not attempt:self.log('列表滑动尚未结束，等待画面停稳后重新定位。')
            require(not self.cancelled(),'已请求暂停。')
            time.sleep(.24)
            self.guard()
            old=a
            _,a,now=self.peek()
            require(now==page,'等待列表停稳时已切换页面，未点击。')
        raise RuntimeError('卡片列表仍在移动，请检查画面。')

    def act(self,frame,where,expect,*,save=False,drag=False,delay=.83,target=None,card=None):
        self.guard()
        _,old,page=frame
        _,a,now=self.peek()
        require(page and page==now, '页面发生了变化，已中止。')
        if now=='arrange':
            require(save and not drag and where==(1159,668),'调位页只能核验后保存。')
        if now in HOME or now=='arrange':
            a=self.stable_home(old,a,now)
        x,y=where
        if save:
            require(now in ('edit','arrange') and (x,y)==(1159,668) and not matches(a,'confirm'),
                    '无法确认编制页的「决定」，未点击。')
            require(cv2.absdiff(a[648:699,1101:1237],old[648:699,1101:1237]).mean()<3,
                    '保存按钮变化，未点击。')
        else:
            require(0<x<1279 and 0<y<719 and (not(x>1030 and y>610) or (now=='sv' and target)
                    or (now in ('ce','reward') and card)),
                    '触及出击按钮保护区域，已中止。')
        if now=='transfer':
            require(where in ((439,563),(839,563)) and not (drag or save or card)
                    and ce.transfer_dialog(old) and ce.transfer_dialog(a)
                    and all((cv2.absdiff(a[y:y+39,224:1056],old[y:y+39,224:1056]).max(2)>32).mean()<.006
                            for y in (257,387)), '礼装转移对象或弹窗发生变化，未确认。')
        if now in cardlayout.TARGET:
            a=self.stable_list(old,a,now)
            require(cardlayout.size(a)==cardlayout.size(old)==cardlayout.TARGET[now],
                    '卡片尺寸在操作前发生变化，已停止选卡。')
        if now=='sv':
            if drag:
                require(filters.button(a,'sv') is True,'筛选已关闭，停止从者列表滑动。')
            if target:
                hit=locate(a,target)
                require(hit,'列表已停稳，目标从者已移出可见范围。')
                x,y=hit
            elif not drag:
                require(where==(87,40),'未核对待选从者。')
        elif now not in HOME and now!='arrange' and now not in cardlayout.TARGET:
            roi=np.s_[185:620,230:1040]
            require((cv2.absdiff(a[roi],old[roi]).max(axis=2)>40).mean()<.036,
                    '卡面或列表仍在移动，请等画面稳定再操作。')
        if card:
            require(now in ('ce','reward') and not drag and not save,'当前不在礼装选择列表。')
            name,mode=card
            hit=ce.first_choice(cv2.imencode('.png',a)[1].tobytes(),name,mode)
            require(hit,'礼装已移出列表，或满破、占用状态发生变化。')
            x,y=hit['x'],ce.click_y(hit,mode in ('current','remove'))
            require(85<=x<=1200 and 370<=y<=704,'礼装定位超出列表，未点击。')
        if drag:
            if now in ('ce','reward'):
                require(x==598 and y in (433,588),'礼装列表滑动超出范围。')
                self.run('shell','input','swipe',x,y,x,1021-y,575)
            else:
                require(now=='sv' and x==598 and y in (624,298),'禁止在该页滑动。')
                self.run('shell','input','swipe',x,y,x,922-y,610)
        else:
            self.run('shell','input','tap',x,y)
        time.sleep(delay)
        return self.wait(expect)

    def reorder(self,frame,ids,swaps):
        """仅在配置变更页拖动自有卡面。先验完整序列，逐步核实后只保存一次。"""
        require(frame[2]=='confirm' and self.support in range(1,7) and swaps
                and all(type(n) is int and n in range(1,7) and n in self.mutable and n!=self.support
                        for pair in swaps for n in pair)
                and all(i!=j for i,j in swaps),'调位涉及助战或受保护的站位，未操作。')
        expected=list(ids)
        def check(f):
            require(roster(f[1],self.support,self.own_only)==expected,
                    '调位时队伍与预期不符，已停止。请核对配置和助战位置。')
        check(frame)
        page=self.act(frame,(222,675),('arrange',),delay=.85)
        for src,dst in swaps:
            check(page)
            self.guard()
            _,a,now=self.peek()
            require(now=='arrange','已离开配置变更页，未拖动。')
            a=self.stable_home(page[1],a,now)
            check((None,a,now))
            self.log(f'自动调位 · 第 {src} 位 ↔ 第 {dst} 位。')
            self.run('shell','input','swipe',CENTERS[src-1],284,CENTERS[dst-1],284,670)
            expected[src-1],expected[dst-1]=expected[dst-1],expected[src-1]
            time.sleep(.9)
            page=self.wait(('arrange',))
        check(page)
        final=self.act(page,(1159,668),('confirm',),save=True,delay=1.65)
        check(final)
        self.log('调位后已核对六个站位，重新读取随从者移动的礼装。')
        return final,expected

    def servant(self,frame,slot,sid):
        require(frame[2] in HOME and type(slot) is int and slot in self.mutable and slot in range(1,7)
                and self.support in range(1,7) and slot!=self.support,'该位置受 BBC 配置保护。')
        ids=roster(frame[1],self.support,self.own_only)
        require(sid not in ids[:self.support-1]+ids[self.support:],'目标从者已在队内。')
        ids[slot-1]=sid
        start=time.monotonic()
        page=self.act(frame,(CENTERS[slot-1],287),('sv',),delay=.96)
        page,hit=self.find_servant(page,sid)
        nxt=self.act(page,hit,HOME,delay=1.05,target=sid)
        require(roster(nxt[1],self.support,self.own_only)==ids,'更换后的从者与目标不符，请在编制页核对。')
        self.log(f'第 {slot} 位已换好并核实，耗时 {time.monotonic()-start:.1f} 秒。')
        return nxt

    def find_servant(self,page,sid):
        hit=locate(page[1],sid)
        if hit:
            self.log('目标从者已在当前页，直接核对卡面。')
            return page,hit
        primary=filters.options(sid,True)[0]
        group=filters.options(sid,False)[0]
        for stars in (True,False):
            if not stars:
                if not group or primary==group or getattr(self,"sv_group_only",False):break
                self.log('星级与职阶筛选下未命中，保留职阶再查一次。')
            page=filters.servants(self,page,sid,stars)
            pages=0
            for direction,y in ((-1,298),(1,624)):
                for turn in range(7):
                    require(page[2]=='sv' and filters.button(page[1],'sv') is True,
                            '从者筛选已失效，已停止翻页。请检查筛选按钮和列表布局。')
                    hit=locate(page[1],sid)
                    if hit:
                        self.log(f'筛选后找到目标，从者列表共滑动 {pages} 次。')
                        return page,hit
                    thumb=scroll_thumb(page[1])
                    if not thumb or (direction<0 and thumb[0]<=20) or (direction>0 and thumb[1]>=520):break
                    if turn==6:break
                    next_page=self.act(page,(598,y),('sv',),drag=True,delay=.78)
                    pages+=1
                    after=scroll_thumb(next_page[1])
                    if after and direction*(after[0]-thumb[0]) < -2:
                        raise RuntimeError(f'从者列表滑动方向与预期不符，滑块 {thumb} → {after}，停止翻页。')
                    page=next_page
                    if after and abs(after[0]-thumb[0])<=2:
                        self.log(f'从者列表已停止移动，滑块 {after}，停止该方向翻页。')
                        break
                if not scroll_thumb(page[1]):break
            self.log(f'筛选列表未找到目标，滑动 {pages} 次，末次滑块 {scroll_thumb(page[1])}。')
        raise RuntimeError(f'筛选后未找到从者 {sid}，请检查是否持有、识别图库及本关编成限制。')
