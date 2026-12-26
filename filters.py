"""在已核实的国服列表中缩小搜索范围。所有返回项都还需要原有的卡面核验。"""
import json
import time
from functools import lru_cache
from pathlib import Path
import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent
with np.load(ROOT / 'filters.npz', allow_pickle=False) as z:
    REF = {k: z[k] for k in z.files}

# 顺序由游戏的职阶按钮决定，不能将 classId 当作按钮下标。
CLASSES = (1, 2, 3, 4, 5, 6, 7, 8, 9, 11, 23, 10, 25, 28, 33)
NAMES = '剑士 弓兵 枪兵 骑兵 魔术师 暗匿者 狂战士 盾兵 裁定者 复仇者 月之癌 他人格 降临者 身披角色者 兽'.split()
XS = (265, 453, 640, 828, 1015)
CELLS = [(x, y) for y in (203, 359, 440, 521) for x in XS]
STAR = {16: 5, 12: 4, 7: 3, 4: 2, 3: 1}


def check(value, reason):
    if not value:
        raise RuntimeError(reason)


@lru_cache(maxsize=1)
def index():
    data = (ROOT / 'web/catalog.js').read_text('utf-8-sig').split('=', 1)[1].lstrip()
    entries = json.JSONDecoder().raw_decode(data)[0]['servants']
    return {str(s['id']): s for s in entries}


def options(sid, use_stars=True):
    s = index().get(str(sid), {})
    cid = s.get('classId')
    # 同名、灵基变化及零星从者只用有把握的条件。特殊职阶保留星级或全表回退。
    if cid == 38:
        cid = 33
    result, desc = [], []
    if cid in CLASSES:
        i = CLASSES.index(cid)
        result.append(5+i)
        desc.append(NAMES[i])
    costs = {v.get('cost') for v in s.get('variants', {}).values()}
    star = STAR.get(next(iter(costs))) if len(costs)==1 and str(sid)!='1100100' else None
    if use_stars and star:
        result.append(5-star)
        desc.append('★'+str(star))
    return set(result), ' '.join(desc) or '全部职阶'


def region(a, x, y, name):
    h, w = REF[name].shape[:2]
    return a[y:y+h,x:x+w]


def similar(img, name, limit=12):
    tpl = REF[name]
    return (img.shape == tpl.shape and cv2.absdiff(img, tpl).mean() < limit
            and cv2.matchTemplate(img, tpl, cv2.TM_CCOEFF_NORMED)[0,0] > .89)


def button(a, kind):
    for active, name in ((True,'on'),(False,'off')):
        key = name if kind=='sv' else 'ce'+name
        if near(a,921,106,key,3,16) is not None:
            return active
    return None


def glyph(a):
    return cv2.threshold(cv2.cvtColor(a, cv2.COLOR_BGR2GRAY),163,255,cv2.THRESH_BINARY)[1]


def near(a,x,y,name,radius=3,limit=None):
    tpl=REF[name]
    h,w=tpl.shape[:2]
    cut=a[y-radius:y+h+radius,x-radius:x+w+radius]
    if cut.shape[:2]!=(h+radius*2,w+radius*2):return None
    patch=glyph(cut) if limit is None else cut
    _,score,_,(u,v)=cv2.minMaxLoc(cv2.matchTemplate(patch,tpl,cv2.TM_CCOEFF_NORMED))
    if score<(.90 if limit is None else .89):return None
    if limit is not None and cv2.absdiff(patch[v:v+h,u:u+w],tpl).mean()>=limit:return None
    return u-radius,v-radius


def aligned(*points):
    if any(p is None for p in points):return False
    return all(max(axis)-min(axis)<=2 for axis in zip(*points))


def dialog(a):
    return aligned(near(a,569,47,'header'),near(a,990,614,'decide',3,13),
                   near(a,129,614,'reset',3,13))


def offset(a):
    try:return _sv_state(a)[0]
    except RuntimeError:return None


def at_top(a):
    return offset(a) is not None


def selected(a):
    return _sv_state(a)[1]


def bond_box(a):
    m = cv2.matchTemplate(glyph(a[103:573,246:465]), REF['bond'], cv2.TM_CCOEFF_NORMED)
    _,score,_,(x,y) = cv2.minMaxLoc(m)
    if score<.91:
        return None
    x, y = x+246-36, y+103+4
    sample = region(a,x,y,'checked')
    if similar(sample,'checked',16):
        return (x+13,y+13), True
    if cv2.absdiff(sample,REF['unchecked']).mean()<13 and sample.max()<115:
        return (x+13,y+13), False
    return None


def _title(a,x,y,key,rx,ry):
    # 二值字形在非整数倍缩放后会缺笔，灰度响应仅与其它独立锚点同时使用。
    tpl=REF[key]
    h,w=tpl.shape
    patch=cv2.cvtColor(a[y-ry:y+h+ry,x-rx:x+w+rx],cv2.COLOR_BGR2GRAY)
    _,v,_,(u,j)=cv2.minMaxLoc(cv2.matchTemplate(patch,tpl,cv2.TM_CCOEFF_NORMED))
    return (u-rx,j-ry) if v>=.78 else None


def sv_dialog(a):
    # 仅从者换队使用。礼装、种火各自的判定不变。
    return dialog(a) or aligned(_title(a,569,47,'header',5,5),
        near(a,990,614,'decide',5,19),near(a,129,614,'reset',5,19))


def _sv_thumb(a):
    # 不依赖滑块长度。不同版本筛选项增减会改变滑块高度。
    rows=np.flatnonzero((a[89:584,1130:1142].min(2)>194).mean(1)>.75)
    if not 18<=len(rows)<=130 or np.diff(rows).max()>3:return None
    return int(rows[0])+89


def _sv_headings(a):
    # 部分列表在标题下另有一行提示，按钮区整体下移约 41 像素。
    # 内容区可能刚好滚出第一行，职阶搜索向上扩大以便区分这种情况。
    def locate(x,y,key,top):
        t=REF[key]
        h,w=t.shape
        patch=cv2.cvtColor(a[top:y+h+50,x-13:x+w+13],cv2.COLOR_BGR2GRAY)
        _,score,_,(u,v)=cv2.minMaxLoc(cv2.matchTemplate(patch,t,cv2.TM_CCOEFF_NORMED))
        return ((u-13,v+top-y) if score>=.78 else None),round(score,3)
    rare,s1=locate(587,116,'rare',93)
    cls,s2=locate(606,272,'svclass',180)
    return rare,cls,s1,s2


SV_LABELS=(0,4,5,8,10,14,15,17)


def _sv_grid(a):
    # 标题被遮挡或文字有差异时，以星级和三行职阶按钮的文字独立定位。
    if not sv_dialog(a):return None
    gray=cv2.cvtColor(a,cv2.COLOR_BGR2GRAY)
    hits=[]
    for i in SV_LABELS:
        x,y=CELLS[i]
        tpl=REF['svLabel'+str(i)]
        h,w=tpl.shape
        left=x-w//2
        top=y-h//2
        patch=gray[top-65:top+h+46,left-13:left+w+13]
        _,score,_,(u,v)=cv2.minMaxLoc(cv2.matchTemplate(patch,tpl,cv2.TM_CCOEFF_NORMED))
        if score>=.83:hits.append((i,u-13,v-65))
    if len(hits)<6 or len({i//5 for i,x,y in hits})<4:return None
    if not aligned(*[(x,y) for i,x,y in hits]):return None
    return tuple(int(v) for v in np.median([(x,y) for i,x,y in hits],axis=0))


def _sv_state(a):
    rare,cls,s1,s2=_sv_headings(a)
    thumb=_sv_thumb(a)
    detail=f'稀有度 {rare}（{s1}），职阶 {cls}（{s2}），滑块 {thumb}'
    shift=cls if aligned(rare,cls) and -23<=cls[1]<=46 else _sv_grid(a)
    import diagnostics
    diagnostics.detail('filter',rare=s1,role=s2,thumb=thumb,matched=shift is not None,offset=shift[1] if shift else None)
    check(shift is not None and thumb is not None and 96<=thumb<=122,
          '未定位筛选顶部分组，'+detail)
    dx,dy=shift
    selected_ids=set()
    for i,(x,y) in enumerate(CELLS):
        x+=dx
        y+=dy
        # 同时看两侧，排除中央文字、边框、半透明过渡和弹窗遮挡。
        strips=(a[y-12:y+12,x-74:x-61],a[y-12:y+12,x+61:x+74])
        if all((s.min(2)>168).mean()>.82 for s in strips):
            selected_ids.add(i)
        elif not all(((s[:,:,0].astype('int16')-s[:,:,2]>70)&(s[:,:,0]>125)).mean()>.82 for s in strips):
            raise RuntimeError(f'筛选按钮 {i+1} 颜色不明确，'+detail)
    return shift,selected_ids


class Menu:
    """只在源列表和筛选弹窗双重确认后操作，右下按钮有独立的防误触核验。"""
    def __init__(self, dev, page):
        self.dev = dev
        self.kind = page[2]
        check(self.kind in ('sv','ce','reward'), '未进入从者或礼装列表。')
        dev.guard()
        _,a,kind = dev.peek()
        self.active = button(a,kind)
        check(kind==self.kind and self.active is not None and self.active==button(page[1],kind),
              '没有确认列表上的筛选按钮，已停止。')
        dev.run('shell','input','tap',973,128)
        self.refresh(.39)

    def valid(self,a):
        return sv_dialog(a) if getattr(self,'kind',None)=='sv' else dialog(a)

    def refresh(self, delay):
        time.sleep(delay)
        for _ in range(5):
            _,a,kind = self.dev.peek()
            if not kind and self.valid(a):
                self.a = a
                return
            time.sleep(.14)
        if getattr(self,'kind',None)=='sv':
            self.dev.log(f'从者筛选窗口未确认，页面 {kind or "未知"}，标题 {_title(a,569,47,"header",5,5)}，'
                         f'重置 {near(a,129,614,"reset",5,19)}，决定 {near(a,990,614,"decide",5,19)}。')
        raise RuntimeError('未识别筛选设定窗口，已停止。')

    def tap(self, point):
        check(self.valid(self.a) and (point[1]<610 or point==(222,635)),
              '筛选菜单发生变化。')
        self.dev.run('shell','input','tap',*point)
        self.refresh(.16)

    def scroll(self, to_top):
        check(self.valid(self.a), '筛选设定窗口已变化。')
        self.dev.guard()
        y1,y2 = (139,546) if to_top else (546,139)
        self.dev.run('shell','input','swipe',630,y1,630,y2,236)
        self.refresh(.76)

    def apply(self, expected, test):
        self.dev.guard()
        _,a,kind = self.dev.peek()
        check(not kind and self.valid(a) and test(a), '条件或筛选决定按钮变化，未提交。')
        self.dev.run('shell','input','tap',1055,636)
        time.sleep(.68)
        page = self.dev.wait((self.kind,),4)
        if self.kind=='sv':
            for _ in range(3):
                if button(page[1],self.kind) is expected:break
                time.sleep(.18)
                page=self.dev.wait(('sv',),2)
        check(button(page[1],self.kind) is expected, '游戏未应用预期筛选，请检查筛选状态。')
        return page


def _settle(menu,expected):
    previous=None
    reason='筛选分组仍在移动'
    for i in range(6):
        if i:menu.refresh(.15)
        try:
            shift,state=_sv_state(menu.a)
        except RuntimeError as e:
            previous=None
            reason=str(e)
            continue
        if state!=expected:
            previous=None
            reason=f'筛选选中项未生效，期望 {sorted(expected)}，实际 {sorted(state)}'
            continue
        if previous is not None and aligned(previous,shift):return shift
        previous=shift
    raise _Unstable(reason)


class _Unstable(RuntimeError):
    pass


def _top(menu):
    # 滑块接近顶部时仍可能遮住稀有度。此时只在已识别的从者筛选窗口补做一次回顶。
    last=None
    for _ in range(9):
        pos=_sv_thumb(menu.a)
        if pos is None:return
        if pos<=122:
            rare,cls,s1,s2=_sv_headings(menu.a)
            if aligned(rare,cls):return
            if _sv_grid(menu.a) is not None:
                menu.dev.log('从者筛选标题缺失，改用星级和三行职阶按钮定位。')
                return
            if (rare is None and 96<=pos and sv_dialog(menu.a)
                    and getattr(menu,'kind',None)=='sv'):
                menu.dev.log(f'滑块 {pos} 但未找到稀有度，职阶位移 {cls}，匹配分数 {s1}/{s2}，重新回顶。')
                menu.scroll(True)
            return
        if last is not None and pos>=last-2:
            raise _Unstable(f'筛选滑块未向顶部移动，位置 {pos}')
        last=pos
        menu.scroll(True)
    raise _Unstable('筛选列表未能回到顶部')


def servants(dev,page,sid,use_stars=True):
    desired,desc=options(sid,use_stars)
    check(desired,f'从者 {sid} 缺少可核验的职阶和星级资料，未翻动完整列表。')
    dev.log('从者筛选 · '+desc)
    dev.sv_group_only=False
    menu=Menu(dev,page)
    for attempt in range(2):
        if menu.active or attempt:
            dev.guard()
            menu.refresh(.12)
            menu.tap((222,635))
        try:
            _top(menu)
            applied=set()
            shift=_settle(menu,applied)
            # 先缩至目标职阶，再增加星级。绝不在未知状态或全列表提交。
            for i in sorted(desired,key=lambda n:n<5):
                x,y=CELLS[i]
                dx,dy=shift
                menu.tap((x+dx,y+dy))
                applied.add(i)
                shift=_settle(menu,applied)
        except _Unstable as exc:
            if not attempt:
                dev.log(f'从者筛选未稳定，{exc}。重置后重试一次。')
                continue
            # 星级按键两次未响应时，须重新确认画面只选中了目标职阶。
            group,group_desc=options(sid,False)
            if group and group<desired:
                try:_settle(menu,group)
                except _Unstable:pass
                else:
                    dev.sv_group_only=True
                    dev.log('星级未生效，已复核仅选中目标职阶 · '+group_desc+'。')
                    return menu.apply(True,lambda a:_sv_state(a)[1]==group)
            raise RuntimeError(f'从者筛选复核失败，{exc}。未进入全列表。请保留筛选页并导出诊断日志。') from exc
        result=menu.apply(True,lambda a:_sv_state(a)[1]==desired)
        dev.log(f'已确认筛选生效 · {desc}，分组偏移 {shift}。')
        return result


def equips(dev,page):
    dev.log('礼装筛选 · 牵绊点数提升')
    menu = Menu(dev,page)
    if menu.active:
        menu.tap((222,635))
    for _ in range(7):
        box = bond_box(menu.a)
        if box:
            break
        menu.scroll(False)
    box = bond_box(menu.a)
    check(box and not box[1], '未找到可核实的「牵绊点数提升」，请检查礼装筛选。')
    menu.tap(box[0])
    return menu.apply(True,lambda a: bond_box(a)==(box[0],True))

