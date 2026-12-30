"""MuMu 国服 1280×720，操作范围仅限队伍确认、队伍编制、从者与礼装选择。"""
import functools
import re
import subprocess
import time
from pathlib import Path
import cv2
import numpy as np
import frameio
import task_wake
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

def _same_title(roi, tpl):
    """活动主题会替换标题底色。只复核同位置的字形及轮廓，不能放宽操作按钮。"""
    from theme_match import foreground_match
    return foreground_match(roi, tpl)

def matches(a, page):
    for x,y,tpl in anchors()[page]:
        if page=='sv' and x==920 and y==105 and filters.button(a,'sv') is True:
            continue
        h,w=tpl.shape[:2]
        roi = cv2.resize(a[y:y+2*h,x:x+2*w], (w,h), interpolation=cv2.INTER_AREA)
        if (x>=930 and y==5 and page in ('confirm','edit','sv','ce','reward')
                or (page,x,y)==('arrange',1046,6) or page=='dialog' and y in (96,234)):
            if not _same_title(roi,tpl):
                return False
            continue
        # 「自动编队」可用时按钮亮度约为禁用态的两倍。左侧 12px 属于相邻控件。
        # 只给这一处增加亮态匹配，标题和开始任务仍须通过原校验。
        if page=='confirm' and (x,y,w,h)==(251,655,42,24):
            bright=cv2.convertScaleAbs(roi[:,6:-2],alpha=.5)
            target=tpl[:,6:-2]
            if (cv2.absdiff(bright,target).mean()<6 and
                    cv2.matchTemplate(bright,target,cv2.TM_CCOEFF_NORMED)[0,0]>.96):
                continue
        if cv2.absdiff(roi,tpl).mean() > 12 or cv2.matchTemplate(roi,tpl,cv2.TM_CCOEFF_NORMED)[0,0] < .89:
            return False
    return True

def classify(a):
    if ce.transfer_dialog(a):return "transfer"
    candidates = [p for p in anchors() if matches(a,p)]
    return candidates[0] if len(candidates)==1 else None

class UnclearPortrait(RuntimeError):
    """编队画面已识别，但一张或多张从者头像仍被遮挡或为空。"""


def roster(a,support=None,own_only=False):
    slots=vision._identify(a,ce.MAA)
    ids=[s['id'] for s in slots]
    actual=vision._support(a,ce.MAA)
    require(actual is not None and (support is None or support==actual),
            '未能唯一确认助战标记，或实际助战位置与 BBC 不符。')
    if own_only:
        ids[actual-1]='@support'
    unknown=[str(i+1) for i,sid in enumerate(ids) if not sid]
    if unknown:raise UnclearPortrait('无法核验第 '+ '、'.join(unknown)+' 位从者，请检查空位或遮挡。')
    require(len(set(ids[:actual-1]+ids[actual:]))==5,'自有从者身份重复，无法确认队伍。')
    return ids

@functools.lru_cache(None)
def faces(sid):
    folder=ce.MAA/'resource/base/image/servant_face'
    ans=[]
    seen=set()
    require(sid.isascii() and sid.isdigit() and len(sid)>=5, '从者 ID 错误')
    prefix='f_'+sid[:-2]
    extras={'f_8002000.png','f_8002100.png'} if sid=='800100' else set()
    for f in [*folder.glob(prefix+'*.png')]+[folder/name for name in sorted(extras) if (folder/name).is_file()]:
        if f.name not in extras and not re.fullmatch(prefix+r'\d{3}d?\.png', f.name):continue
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
        self.batch_formation=False
        self._batch_ready=None
        self._local_reader=frameio.LocalReader()
        self.capture=frameio.Capture(lambda *args:self._screen_data(ADB,SERIAL,args),cancelled)
        self._noticed=set()

    def _quick_read(self,adb,transport,args):
        if self.batch_formation and not self.cancelled():
            return self._local_reader.read(adb,transport,args)

    def _screen_data(self,adb,transport,args):
        data=self._quick_read(adb,transport,args)
        if data is not None:return data
        require(not self.cancelled(),'已停止截图。')
        return task_wake.adb(args,lambda:frameio.adb_read(adb,transport,*args))

    def run(self,*args):
        require(not self.cancelled(),'已中止。若游戏还在编制页，可手动取消。')
        if args==frameio.FOCUS:
            data=self._quick_read(ADB,SERIAL,args)
            if data is not None:return data
        op=args[:2]==('shell','input')
        if op:
            task_wake.before_input(self,args)
            require(not self.cancelled(),'已取消操作。')
            self._batch_ready=None
            started=time.monotonic()
        sent=False
        try:
            result=task_wake.adb(args,lambda:subprocess.check_output(
                    [str(ADB),'-s',SERIAL,*map(str,args)],timeout=8,
                    creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),stderr=subprocess.PIPE))
            sent=True
            return result
        except (OSError,subprocess.SubprocessError) as e:
            raise RuntimeError(f'无法访问 模拟器设备 {SERIAL}。请核对设备和 ADB。') from e
        finally:
            if op:diagnostics.operation(args,sent,time.monotonic()-started)

    def guard(self):
        cfg=bbc_idle()
        if self.expected is not None:
            require(same_config(cfg,self.expected),'BBC 设置在换队期间发生变化，已停止。')
        require(any(b'mCurrentFocus=' in l and b'com.bilibili.fatego/' in l
              for l in self.run('shell','dumpsys','window').splitlines()), '模拟器前台不是国服 FGO。')
        return cfg

    def _frame(self,peek):
        raw,a=task_wake.frame(lambda:self.capture.get(peek))
        attempts=self.capture.attempts
        mode=attempts[-1].mode
        if len(attempts)>1 and mode not in self._noticed:
            self._noticed.add(mode)
            self.log('截图已恢复。'+'，'.join(t.summary() for t in attempts))
        page=classify(a)
        if w:=task_wake.current():
            self._seen_wake=w.generation
            self._seen_view=a
        diagnostics.recognition(a,page,mode,self)
        return raw,a,page

    def snap(self):
        self._batch_ready=None
        return self._frame(False)

    def peek(self):
        self._batch_ready=None
        return self._frame(True)

    def wait(self,pages,limit=5):
        deadline=time.monotonic()+limit
        tried=0
        while True:
            frame=self.snap()
            if frame[2] in pages:
                if frame[2] in cardlayout.TARGET:
                    if not cardlayout.size(frame[1]) and time.monotonic()<deadline:
                        time.sleep(.18)
                        continue
                    frame=cardlayout.prepare(self,frame)
                if self.batch_formation and (frame[2] in HOME or frame[2] in cardlayout.TARGET or frame[2]=='dialog'):
                    self._batch_ready=(frame,time.monotonic())
                return frame
            if tried<3 and time.monotonic()>=deadline:
                import ds_recovery
                tried+=1
                if not ds_recovery.fallback(self,frame[1],'编队页面',ready=lambda fresh:fresh[2] in pages,
                                            cause='等待编队页面超时，期望 '+','.join(sorted(pages))+'，实际 '+str(frame[2])):
                    raise RuntimeError('未识别预期界面。请核对当前画面、弹窗和 COST。')
                else:
                    deadline=time.monotonic()+10
                    continue
            require(time.monotonic()<deadline,'未识别预期界面。请核对当前画面、弹窗和 COST。')
            time.sleep(.25)

    def stable_home(self,old,a,page):
        # 选从者和礼装返回的首帧都可能带消失特效。只接受同队、同礼装的连续两帧。
        returned=page=='edit' and (getattr(self,'_after_ce',None) is old
                                  or getattr(self,'_after_member',None) is old)
        self._after_ce=None
        self._after_member=None
        prior=None
        for attempt in range(4):
            diff=moving_portrait(old,a)
            if diff is None:
                if attempt:self.log('卡面已恢复，与原编制一致。')
                return a
            slot,rate=diff
            if (returned and prior is not None and rate<.15 and not moving_portrait(prior,a)
                    and all(np.array_equal(ref[435:520,x:x+188],a[435:520,x:x+188])
                            for ref in (old,prior) for x in ce._SLOTS)
                    and roster(old,self.support,False)==roster(prior,self.support,False)==roster(a,self.support,False)):
                self.log('选择特效已结束，连续两帧稳定，六个站位和礼装未变。')
                return a
            prior=a
            if attempt==3:
                raise RuntimeError(f'第 {slot} 位从者卡面持续变化（{rate:.1%}），未点击。请核对原编制后重试。')
            if attempt==0:self.log(f'第 {slot} 位卡面变化 {rate:.1%}，等待稳定并重新截图。')
            time.sleep(.22)
            require(not self.cancelled(),'已请求暂停。')
            self.guard()
            _,a,now=self.peek()
            require(page==now,'核对卡面时页面发生变化，未点击。')
        raise RuntimeError('卡面核验未完成。')

    def stable_list(self,old,a,page,*,retry=True):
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
        import ds_recovery as ds
        if retry and ds.fallback(self,a,'卡片列表',cause=f'卡片列表持续移动，未能获取稳定的 {page} 画面'):
            _,fresh,kind=self.peek()
            require(kind==page,'列表已变化，未复用之前的点击位置。')
            return self.stable_list(original,fresh,page,retry=False)
        raise RuntimeError('卡片列表仍在移动，请检查画面。')

    def _before_input(self,frame,*,reuse=False):
        """批量换队时，只在同一页面的指定操作复用一次刚返回的帧。"""
        self.guard()
        ready,self._batch_ready=self._batch_ready,None
        if (self.batch_formation and reuse and ready and ready[0] is frame
                and time.monotonic()-ready[1]<=.40):
            return frame
        return self.peek()

    def act(self,frame,where,expect,*,save=False,drag=False,delay=.83,target=None,card=None):
        _,old,page=frame
        opening=(page in HOME and where[0] in CENTERS and where[1] in (287,475)
                 and not (save or drag or target or card))
        # 仅复用礼装选择页刚出现的蓝色「决定」。转移弹窗、调位、整队保存、
        # 选卡和列表拖动仍需新帧。此坐标和编队页的开始按钮没有重叠。
        decide=(self.batch_formation and page in ('ce','reward') and where==(1129,302)
                and not (save or drag or target or card) and ce._list_page(old))
        # 三栏弹窗只复用刚返回的一帧来切栏或关闭。转移同意、保存等仍重新取帧。
        grand=(self.batch_formation and page=='dialog' and where in ((390,306),(890,306),(439,561),(839,561))
               and not (save or drag or target or card) and ce._grand_dialog(old))
        _,a,now=self._before_input(frame,reuse=opening or decide or grand)
        require(page and page==now, '页面发生了变化，已中止。')
        if now=='arrange':
            require(save and not drag and where==(1159,668),'调位页只能核验后保存。')
        if (now in HOME or now=='arrange') and not (opening and self.batch_formation and a is old):
            a=self.stable_home(old,a,now)
        x,y=where
        if opening and self.batch_formation:
            slot=CENTERS.index(x)+1
            require(self.support in range(1,7) and vision._support(a,ce.MAA)==self.support
                    and slot!=self.support and (y!=287 or slot in self.mutable),
                    '助战位置变化或该位置受保护，未操作。')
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
            if not (decide and a is old):
                a=self.stable_list(old,a,now)
            if decide:
                require(ce._list_page(a),'礼装决定按钮已变化，未操作。')
            if where!=(87,40) or drag or target or card:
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
            hit=ce.first_choice(a,name,mode)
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
        # 预期页面与原页不同，能用界面锚点确认切换，就提前开始等待。
        # 同页选卡、拖动和可能留在原页的转移弹窗必须保留动画缓冲。
        if not drag and page not in expect:
            delay=min(delay,.68 if save else .35 if page=='transfer' or target else .24)
        preview=self.batch_formation and card and page in expect and not drag
        if preview:
            # 同页预览先取一帧。卡面尚未更新或转移弹窗延迟时只补看，不重复选卡。
            delay=min(delay,.55 if mode=='transfer' else .40)
        applied=page in ('ce','reward') and (x,y)==(1129,302)
        if applied:delay=max(delay,.50)
        if self.batch_formation and target and now=='sv':delay=max(delay,.57)
        # 冠位弹窗关闭后，编辑页标题先出现，礼装和 COST 要到下一拍才刷新。
        if grand and (x,y)==(839,561) and 'edit' in expect:delay=max(delay,.42)
        time.sleep(delay)
        result=self.wait(expect)
        if preview and result[2]==page and (mode=='transfer' or
                cv2.absdiff(a[183:344,76:274],result[1][183:344,76:274]).mean()<2):
            time.sleep(.23)
            result=self.wait(expect)
        self._after_ce=result[1] if applied and result[2]=='edit' else None
        self._after_member=result[1] if target and now=='sv' and result[2]=='edit' else None
        return result

    def reorder(self,frame,ids,swaps):
        """仅在配置变更页拖动自有卡面。批量模式在调位页提交前统一检查。"""
        require(frame[2]=='confirm' and self.support in range(1,7) and swaps
                and all(type(n) is int and n in range(1,7) and n in self.mutable and n!=self.support
                        for pair in swaps for n in pair)
                and all(i!=j for i,j in swaps),'调位涉及助战或受保护的站位，未操作。')
        expected=list(ids)
        def check(f):
            require(roster(f[1],self.support,self.own_only)==expected,
                    '调位时队伍与预期不符，已停止。请核对配置和助战位置。')
        if not self.batch_formation:check(frame)
        page=self.act(frame,(222,675),('arrange',),delay=.85)
        def move(page,pairs):
            for src,dst in pairs:
                if not self.batch_formation:check(page)
                self.guard()
                _,a,now=self.peek()
                require(now=='arrange','已离开配置变更页，未拖动。')
                if self.batch_formation:
                    require(vision._support(a,ce.MAA)==self.support,'助战标记发生变化，未拖动。')
                else:
                    a=self.stable_home(page[1],a,now)
                    check((None,a,now))
                self.log(f'自动调位 · 第 {src} 位 ↔ 第 {dst} 位。')
                self.run('shell','input','swipe',CENTERS[src-1],284,CENTERS[dst-1],284,670)
                time.sleep(.9)
                if not self.batch_formation:
                    expected[src-1],expected[dst-1]=expected[dst-1],expected[src-1]
                    page=self.wait(('arrange',))
            return self.wait(('arrange',)) if self.batch_formation else page
        page=move(page,swaps)
        if self.batch_formation:
            for src,dst in swaps:
                expected[src-1],expected[dst-1]=expected[dst-1],expected[src-1]
            actual=roster(page[1],self.support,self.own_only)
            if actual!=expected:
                from formation import position_plan
                repair,missing=position_plan(actual,expected,self.mutable,self.support)
                require(repair and not missing,'调位后阵容发生变化，未保存。')
                self.log(f'调位尚有差异，补调 {len(repair)} 次。')
                page=move(page,repair)
                check(page)
        else:check(page)
        final=self.act(page,(1159,668),('confirm',),save=True,delay=1.65)
        if not self.batch_formation:check(final)
        self.log('调位后已核对六个站位，重新读取随从者移动的礼装。')
        return final,expected

    def servant(self,frame,slot,sid):
        require(frame[2] in HOME and type(slot) is int and slot in self.mutable and slot in range(1,7)
                and self.support in range(1,7) and slot!=self.support,'该位置受 BBC 配置保护。')
        if not self.batch_formation:
            ids=roster(frame[1],self.support,self.own_only)
            require(sid not in ids[:self.support-1]+ids[self.support:],'目标从者已在队内。')
            ids[slot-1]=sid
        start=time.monotonic()
        page=self.act(frame,(CENTERS[slot-1],287),('sv',),delay=.96)
        page,hit=self.find_servant(page,sid)
        nxt=self.act(page,hit,HOME,delay=1.05,target=sid)
        if self.batch_formation:
            self.log(f'第 {slot} 位已选择，稍后统一核对，耗时 {time.monotonic()-start:.1f} 秒。')
            return nxt
        require(roster(nxt[1],self.support,self.own_only)==ids,'更换后的从者与目标不符，请在编制页核对。')
        self.log(f'第 {slot} 位已换好并核实，耗时 {time.monotonic()-start:.1f} 秒。')
        return nxt

    def find_servant(self,page,sid):
        start=time.perf_counter()
        scanned=None
        scans=0
        def search(frame):
            nonlocal scanned,scans
            # 从向上翻切换到向下翻时，仍可能是刚扫过的那一帧。任何新帧均重新定位。
            if frame is scanned:return None
            scanned=frame
            scans+=1
            return locate(frame[1],sid)
        hit=search(page)
        if hit:
            self.log(f'目标从者已在当前页，位置 {hit}，查找 {time.perf_counter()-start:.2f} 秒。')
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
                    hit=search(page)
                    if hit:
                        self.log(f'筛选后找到目标，位置 {hit}，本轮滑动 {pages} 次，'
                                 f'累计扫描 {scans} 帧，查找 {time.perf_counter()-start:.2f} 秒。')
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
            self.log(f'筛选列表未找到目标，滑动 {pages} 次，末次滑块 {scroll_thumb(page[1])}，'
                     f'累计扫描 {scans} 帧，查找 {time.perf_counter()-start:.2f} 秒。')
        raise RuntimeError(f'筛选后未找到从者 {sid}，请检查是否持有、识别图库及本关编成限制。')
