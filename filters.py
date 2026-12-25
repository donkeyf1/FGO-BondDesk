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
    # The viewport can move independently of the title, buttons and thumb.
    rare=near(a,587,116,'rare',9)
    cls=near(a,606,272,'svclass',9)
    if not aligned(rare,cls) or near(a,1125,113,'top',5,18) is None:return None
    return cls


def at_top(a):
    return offset(a) is not None


def selected(a):
    shift=offset(a)
    check(shift is not None,'筛选分组未稳定。')
    dx,dy=shift
    result=set()
    for i,(x,y) in enumerate(CELLS):
        x+=dx
        y+=dy
        sample=a[y-17:y+17,x-72:x-42]
        light=sample.min(axis=2).mean()
        check(light>174 or (light<105 and sample[:,:,0].mean()>128), '筛选按钮状态不明确。')
        if light>174:result.add(i)
    return result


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

    def refresh(self, delay):
        time.sleep(delay)
        for _ in range(5):
            _,a,kind = self.dev.peek()
            if not kind and dialog(a):
                self.a = a
                return
            time.sleep(.14)
        raise RuntimeError('未识别筛选设定窗口，已停止。')

    def tap(self, point):
        check(dialog(self.a) and (point[1]<610 or point==(222,635)),
              '筛选菜单发生变化。')
        self.dev.run('shell','input','tap',*point)
        self.refresh(.16)

    def scroll(self, to_top):
        check(dialog(self.a), '筛选设定窗口已变化。')
        self.dev.guard()
        y1,y2 = (139,546) if to_top else (546,139)
        self.dev.run('shell','input','swipe',630,y1,630,y2,236)
        self.refresh(.76)

    def apply(self, expected, test):
        self.dev.guard()
        _,a,kind = self.dev.peek()
        check(not kind and dialog(a) and test(a), '条件或筛选决定按钮变化，未提交。')
        self.dev.run('shell','input','tap',1055,636)
        time.sleep(.68)
        page = self.dev.wait((self.kind,),4)
        check(button(page[1],self.kind) is expected, '游戏未应用预期筛选，请检查筛选状态。')
        return page


def stable(menu,expected):
    for _ in range(4):
        old=offset(menu.a)
        menu.refresh(.10)
        if not aligned(old,offset(menu.a)):continue
        try:
            if selected(menu.a)==expected:return True
        except RuntimeError:pass
    return False


def no_filter(menu):
    # Never tap an inferred class button. Reset and confirm only inside the
    # verified dialog, then independently check the list's inactive indicator.
    menu.dev.log('分组位置或选中状态不稳定，清除筛选后在完整列表核对卡面。')
    menu.dev.guard()
    menu.refresh(.1)
    menu.tap((222,635))
    menu.dev.unfiltered=True
    return menu.apply(False,lambda a: not at_top(a) or not selected(a))


def servants(dev,page,sid,use_stars=True):
    desired,desc=options(sid,use_stars)
    dev.unfiltered=False
    dev.log('从者筛选 · '+desc)
    menu=Menu(dev,page)
    if menu.active:menu.tap((222,635))
    for _ in range(6):
        if at_top(menu.a):break
        menu.scroll(True)
    applied=set()
    for i in sorted(desired):
        if not stable(menu,applied):return no_filter(menu)
        x,y=CELLS[i]
        dx,dy=offset(menu.a)
        menu.tap((x+dx,y+dy))
        applied.add(i)
    if not stable(menu,desired):return no_filter(menu)
    return menu.apply(bool(desired),lambda a: at_top(a) and selected(a)==desired)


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

